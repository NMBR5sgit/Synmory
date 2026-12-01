"""Command line interface.

``uami init`` is the installation entry point and deliberately asks for the
persistent data directory when it is not supplied. There is no hidden default
and no fallback store (ADR-0003).
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Sequence

from . import __version__
from .bench import run_bench
from .canonical import now_iso
from .config import data_dir_info, ensure_layout, resolve_data_dir
from .core import MemoryCore
from .demo import run_demo
from .errors import UamiError
from .identity import agent_actor, human_actor
from .ids import uuid7_str
from .mcp_server import run_stdio
from .schema import RECORD_SCHEMA, SCHEMA_VERSION
from .service import HeartbeatHost, open_service
from .storage import Store


def _prompt_for_data_dir() -> str:
    if not sys.stdin.isatty():
        raise UamiError(
            "no data directory supplied. Pass --data-dir or set UAMI_DATA_DIR. "
            "UAMI never chooses a default store."
        )
    entered = input(
        "Select the persistent UAMI data directory (absolute path, "
        "local fixed disk): "
    ).strip()
    if not entered:
        raise UamiError("a data directory is required")
    return entered


def _data_dir(args: argparse.Namespace, *, prompt: bool = False) -> Path:
    value = getattr(args, "data_dir", None) or os.environ.get("UAMI_DATA_DIR")
    if not value:
        if not prompt:
            raise UamiError(
                "UAMI_DATA_DIR is not configured; pass --data-dir or set the "
                "environment variable"
            )
        value = _prompt_for_data_dir()
    if prompt:
        print(f"UAMI data directory: {value}", file=sys.stderr)
    return resolve_data_dir(value)


def _emit(value: Any) -> None:
    print(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False))


# --- commands --------------------------------------------------------------


def cmd_init(args: argparse.Namespace) -> int:
    root = _data_dir(args, prompt=True)
    ensure_layout(root)
    config_path = root / "config" / "uami.json"
    existing: dict[str, Any] = {}
    if config_path.exists():
        try:
            existing = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}
    config = {
        "data_dir": str(root),
        "schema_version": SCHEMA_VERSION,
        "installation_id": existing.get("installation_id") or uuid7_str(),
        "created_at": existing.get("created_at") or now_iso(),
        "updated_at": now_iso(),
        "prompted_for_data_dir": bool(
            existing.get("prompted_for_data_dir", not getattr(args, "data_dir", None))
        ),
    }
    config_path.write_text(json.dumps(config, indent=2, sort_keys=True), encoding="utf-8")

    core = MemoryCore.open(root)
    try:
        health = core.status()
    finally:
        core.close()
    _emit(
        {
            "status": "initialized",
            "data_dir": str(root),
            "config": str(config_path),
            "migrations_applied": core.store.applied_migrations,
            "ready": health["ready"],
            "storage": data_dir_info(root),
        }
    )
    return 0 if health["ready"] else 1


def cmd_status(args: argparse.Namespace) -> int:
    root = _data_dir(args)
    core = MemoryCore.open(root, create=False)
    try:
        status = core.status()
        status["installation"] = _read_config(root)
    finally:
        core.close()
    _emit(status)
    return 0 if status["ready"] else 1


def cmd_serve(args: argparse.Namespace) -> int:
    root = _data_dir(args)
    service = open_service(root, client_id=args.client_id)
    if not service.ready:
        print(
            json.dumps(service.health(), indent=2, sort_keys=True), file=sys.stderr
        )
        print(
            "uami: service is not ready; MCP readiness stays false",
            file=sys.stderr,
        )
    try:
        run_stdio(service)
    finally:
        service.stop()
    return 0


def cmd_host(args: argparse.Namespace) -> int:
    root = _data_dir(args)
    service = open_service(root, client_id=args.client_id)
    host = HeartbeatHost(
        service,
        interval_seconds=args.interval,
        stop_file=Path(args.stop_file) if args.stop_file else None,
    )
    try:
        payload = host.run(max_beats=1 if args.once else None)
    finally:
        service.stop()
    _emit(payload)
    return 0 if payload.get("ready") else 1


def cmd_demo(args: argparse.Namespace) -> int:
    root = _data_dir(args)
    service = open_service(root, client_id="demo-client")
    try:
        agent_a = agent_actor(
            "agent:demo-a", framework="uami-demo", model="deterministic"
        )
        agent_b = agent_actor(
            "agent:demo-b", framework="uami-demo", model="deterministic"
        )
        result = run_demo(
            service.core, agent_a=agent_a, agent_b=agent_b, outbox=service.outbox
        )
        result["service_state"] = service.state
    finally:
        service.stop()
    _emit(result)
    return 0 if result["passed"] else 1


def cmd_confirm(args: argparse.Namespace) -> int:
    root = _data_dir(args)
    core = MemoryCore.open(root, create=False)
    try:
        owner = human_actor(args.human_id, display_name="Owner")
        result = core.revise(
            owner,
            args.id,
            authority="user_confirmed",
            reason=args.reason or "owner confirmation",
            expected_revision=args.expected_revision,
        )
        _emit(result)
    finally:
        core.close()
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    root = _data_dir(args)
    bench_root = root / "bench"
    core = MemoryCore.open(bench_root)
    try:
        actor = agent_actor(
            "agent:bench",
            framework="uami-bench",
            namespaces=frozenset({"shared", "bench"}),
        )
        result = run_bench(core, actor, iterations=args.iterations)
    finally:
        core.close()
    _emit(result)
    return 0 if result["within_targets"] else 1


def cmd_outbox(args: argparse.Namespace) -> int:
    from .outbox import Outbox

    root = _data_dir(args)
    with Outbox(root / "sync" / "outbox.db", args.client_id) as outbox:
        if args.action == "validate":
            result = outbox.validate()
        elif args.action == "pending":
            result = {"pending": outbox.pending(args.limit), "stats": outbox.stats()}
        elif args.action == "enqueue":
            result = outbox.enqueue(
                args.op_type,
                payload={"note": args.note} if args.note else {},
                agent_id=args.agent_id,
            )
        else:  # pragma: no cover - argparse restricts choices
            raise UamiError(f"unknown outbox action {args.action}")
    _emit(result)
    return 0 if result.get("ok", True) else 1


ADAPTER_FRAMEWORKS = (
    "opencode",
    "hermes",
    "claude",
    "codex",
    "kiro",
    "generic",
)

CLIENT_CONFIG_PATHS = {
    "opencode": "~/.config/opencode/opencode.json",
    "hermes": "~/AppData/Local/hermes/config.yaml",
    "claude": "~/.claude.json",
    "codex": "~/.codex/config.toml",
    "kiro": "~/.kiro/settings/mcp.json",
    "generic": "client-specific",
}


def adapter_descriptor(
    framework: str, root: Path, *, agent_id: str, namespaces: str
) -> dict[str, Any]:
    """Build one descriptor plus a ready-to-apply client config hint.

    The hint is intentionally data, not an action: it lets an installer or a
    human apply the fragment for the client actually present, while this
    module never edits a client's config behind its back.
    """
    install = Path(__file__).resolve().parents[2]
    command = [
        str(Path(sys.executable)),
        "-m",
        "uami",
        "serve",
        "--data-dir",
        str(root),
    ]
    environment = {
        "UAMI_DATA_DIR": str(root),
        "UAMI_AGENT_ID": agent_id,
        "UAMI_AGENT_FRAMEWORK": framework,
        "UAMI_NAMESPACES": namespaces,
    }
    descriptor = {
        "schema": "uami.adapter.v1",
        "client": framework,
        "server": {
            "name": "uami",
            "transport": "stdio",
            "command": command,
            "cwd": str(install),
            "environment": environment,
        },
        "verification": {
            "status": "pending",
            "reason": "requires a real client restart on this machine",
        },
    }

    if framework == "opencode":
        fragment = {
            "type": "local",
            "command": command,
            "enabled": True,
            "environment": environment,
        }
        descriptor["opencode"] = {"mcp": {"uami": fragment}}
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["opencode"],
            "merge": {"mcp": {"uami": fragment}},
        }
    elif framework == "kiro":
        fragment = {
            "command": command[0],
            "args": command[1:],
            "env": environment,
            "disabled": False,
            "autoApprove": [],
        }
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["kiro"],
            "merge": {"mcpServers": {"uami": fragment}},
        }
    elif framework == "codex":
        env_toml = ", ".join(f"{key} = '{value}'" for key, value in environment.items())
        args_toml = ", ".join(f"'{arg}'" for arg in command[1:])
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["codex"],
            "toml": (
                "[mcp_servers.uami]\n"
                f"command = '{command[0]}'\n"
                f"args = [{args_toml}]\n"
                f"env = {{ {env_toml} }}\n"
                "startup_timeout_sec = 60\n"
            ),
        }
    elif framework == "claude":
        env_flags = " ".join(
            f"-e {key}={value}" for key, value in environment.items()
        )
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["claude"],
            "command": (
                f"claude mcp add uami -s user {env_flags} -- "
                + " ".join(command)
            ),
        }
    elif framework == "hermes":
        env_flags = " ".join(
            f"{key}={value}" for key, value in environment.items()
        )
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["hermes"],
            "command": (
                f"hermes mcp add uami --command \"{command[0]}\" "
                f"--connect-timeout 30 --env {env_flags} --args "
                + " ".join(command[1:])
            ),
        }
    else:
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS.get(framework, "client-specific"),
            "stdio": {
                "command": command[0],
                "args": command[1:],
                "env": environment,
            },
        }
    return descriptor


def cmd_agent_bootstrap(args: argparse.Namespace) -> int:
    root = _data_dir(args)
    descriptor = adapter_descriptor(
        args.framework,
        root,
        agent_id=args.agent_id,
        namespaces=args.namespaces,
    )
    _emit(descriptor)
    if args.write:
        target = Path(args.write)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(descriptor, indent=2, sort_keys=True), encoding="utf-8"
        )
        print(f"wrote adapter descriptor: {target}", file=sys.stderr)
    return 0


def cmd_schema_export(args: argparse.Namespace) -> int:
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(RECORD_SCHEMA, indent=2, sort_keys=True), encoding="utf-8"
    )
    print(f"wrote {target}", file=sys.stderr)
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    root = _data_dir(args)
    report: dict[str, Any] = {
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "schema_version": SCHEMA_VERSION,
        "data_dir_present": root.exists(),
    }
    if root.exists():
        core = MemoryCore.open(root, create=False)
        try:
            report["core"] = core.status()
        finally:
            core.close()
    _emit(report)
    return 0 if report.get("core", {}).get("ready") else 1


def _read_config(root: Path) -> dict[str, Any]:
    path = root / "config" / "uami.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


# --- parser ----------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="uami", description="Unified Agent Memory Infrastructure"
    )
    parser.add_argument("--version", action="version", version=f"uami {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def with_dir(name: str, help_text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--data-dir", help="persistent UAMI data directory")
        return p

    with_dir("init", "initialize a user-selected data directory")
    with_dir("status", "report storage and recovery status")
    with_dir("doctor", "diagnose the local installation")

    serve = with_dir("serve", "run the local MCP server over stdio")
    serve.add_argument("--client-id", default="local-agent")

    host = with_dir("host", "run the boot-start supervisor and heartbeat")
    host.add_argument("--client-id", default="local-agent")
    host.add_argument("--interval", type=float, default=15.0)
    host.add_argument("--once", action="store_true", help="write one heartbeat and exit")
    host.add_argument("--stop-file", help="exit when this file appears")

    with_dir("demo", "run the Phase 1.0 agent A to agent B falsification slice")

    confirm = with_dir("confirm", "owner-only confirmation of a memory record")
    confirm.add_argument("--id", required=True)
    confirm.add_argument("--human-id", default="human:owner")
    confirm.add_argument("--reason")
    confirm.add_argument("--expected-revision", type=int)

    bench = with_dir("bench", "measure provisional Phase 1 budgets")
    bench.add_argument("--iterations", type=int, default=50)

    outbox = with_dir("outbox", "inspect or exercise the durable local outbox")
    outbox.add_argument("action", choices=["validate", "pending", "enqueue"])
    outbox.add_argument("--client-id", default="local-agent")
    outbox.add_argument("--limit", type=int, default=20)
    outbox.add_argument("--op-type", default="memory_retain")
    outbox.add_argument("--note")
    outbox.add_argument("--agent-id")

    adapter = with_dir("agent-bootstrap", "emit an MCP adapter descriptor")
    adapter.add_argument(
        "--framework", choices=list(ADAPTER_FRAMEWORKS), default="generic"
    )
    adapter.add_argument("--agent-id", default="agent:local")
    adapter.add_argument("--namespaces", default="shared")
    adapter.add_argument("--write", help="write the descriptor to this path")

    schema = sub.add_parser("schema", help="schema utilities")
    schema_sub = schema.add_subparsers(dest="action", required=True)
    export = schema_sub.add_parser("export", help="write the published JSON Schema")
    export.add_argument(
        "--out",
        default=str(Path("schemas") / "record-envelope-1.0.0.json"),
    )

    return parser


_DISPATCH = {
    "init": cmd_init,
    "status": cmd_status,
    "doctor": cmd_doctor,
    "serve": cmd_serve,
    "host": cmd_host,
    "demo": cmd_demo,
    "confirm": cmd_confirm,
    "bench": cmd_bench,
    "outbox": cmd_outbox,
    "agent-bootstrap": cmd_agent_bootstrap,
    "schema": cmd_schema_export,
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = _DISPATCH.get(args.command)
    if handler is None:
        parser.error(f"unknown command {args.command}")
    try:
        return handler(args)
    except UamiError as exc:
        print(json.dumps(exc.to_dict(), indent=2), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
