"""Command line interface.

``synmory install-engine`` (human, guided) is the engine installation entry
point and deliberately asks for the persistent data directory when it is not
supplied. ``synmory install-agent`` (non-interactive) installs one agent's
plugin against the shared store found via the engine registration record.
There is no hidden default and no fallback store (ADR-0003).
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any, Sequence

from . import __version__
from .bench import run_bench
from .canonical import now_iso
from .config import data_dir_info, ensure_layout, resolve_data_dir
from .core import MemoryCore
from .demo import run_demo
from .errors import SynmoryError
from .identity import agent_actor, human_actor
from .installer import APPLY_FRAMEWORKS, apply_agent
from .ids import uuid7_str
from .mcp_server import run_stdio
from .providers import (
    BUILTIN_PROVIDERS,
    PROVIDER_SLOTS,
    load_providers,
    save_providers,
)
from .registration import (
    discover,
    read_registration,
    register,
    registration_path,
    unregister,
)
from .schema import RECORD_SCHEMA, RECORD_TYPES, SCHEMA_VERSION
from .service import HeartbeatHost, open_service
from .storage import Store
from .supervisor import (
    agent_protocol,
    install_supervisor,
    supervisor_status,
    supervisor_summary,
)


def _prompt_for_data_dir() -> str:
    if not sys.stdin.isatty():
        raise SynmoryError(
            "no data directory supplied. Pass --data-dir or set SYNMORY_DATA_DIR. "
            "Synmory never chooses a default store."
        )
    entered = input(
        "Select the persistent Synmory data directory (absolute path, "
        "local fixed disk): "
    ).strip()
    if not entered:
        raise SynmoryError("a data directory is required")
    return entered


def _data_dir(args: argparse.Namespace, *, prompt: bool = False) -> Path:
    value = getattr(args, "data_dir", None) or os.environ.get("SYNMORY_DATA_DIR")
    if not value:
        if not prompt:
            discovered = discover()
            if discovered is not None:
                return discovered
            raise SynmoryError(
                "SYNMORY_DATA_DIR is not configured and no Synmory engine is "
                "registered on this machine; pass --data-dir, set the "
                "environment variable, or install the engine first "
                "('synmory install-engine')."
            )
        value = _prompt_for_data_dir()
    if prompt:
        print(f"Synmory data directory: {value}", file=sys.stderr)
    return resolve_data_dir(value)


def _emit(value: Any) -> None:
    print(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False))


# --- commands --------------------------------------------------------------


def _install_engine(args: argparse.Namespace) -> dict[str, Any]:
    root = _data_dir(args, prompt=True)
    ensure_layout(root)
    config_path = root / "config" / "synmory.json"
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
    reg_path = register(root, installation_id=config["installation_id"])
    return {
        "status": "initialized",
        "data_dir": str(root),
        "config": str(config_path),
        "registration": str(reg_path),
        "migrations_applied": core.store.applied_migrations,
        "ready": health["ready"],
        "storage": data_dir_info(root),
    }


def _engine_next_steps(data_dir: str) -> dict[str, Any]:
    protocol = agent_protocol()
    if sys.platform == "win32":
        install = (
            "synmory install-supervisor  (asks for consent interactively; "
            "elevates via UAC, which the owner answers). Agents: explain the "
            "machine change to the owner, ask, and only on an explicit yes "
            "run 'synmory install-supervisor --yes'."
        )
        verify = (
            "The task starts immediately and at every boot. After a reboot, "
            "'synmory status' (no --data-dir needed) and check "
            f'"{data_dir}\\diagnostics\\host.json" for ONLINE_READY.'
        )
        return {
            "supervisor": "windows-scheduled-task",
            "install": install,
            "verify": verify,
            "agent_protocol": protocol,
        }
    if sys.platform == "darwin":
        return {
            "supervisor": "launchd",
            "install": (
                "synmory install-supervisor  (writes the user LaunchAgents "
                "plist and loads it; no elevation needed)"
            ),
            "verify": (
                "launchctl print gui/$(id -u)/io.synmory.host and 'synmory status'"
            ),
            "agent_protocol": protocol,
        }
    return {
        "supervisor": "systemd",
        "install": (
            "synmory install-supervisor  (uses sudo; if sudo cannot prompt, "
            "it prints the exact commands for the owner to run)"
        ),
        "verify": "systemctl status synmory and 'synmory status'",
        "agent_protocol": protocol,
    }


def cmd_install_supervisor(args: argparse.Namespace) -> int:
    root = _data_dir(args)
    result = install_supervisor(root, yes=args.yes)
    result["summary"] = supervisor_summary(result)
    _emit(result)
    action = result.get("action")
    if action in ("registered", "registered_unverified", "already_registered", "declined"):
        return 0
    if action == "consent_required":
        return 2
    return 1


def cmd_init(args: argparse.Namespace) -> int:
    result = _install_engine(args)
    _emit(result)
    return 0 if result["ready"] else 1


def cmd_install_engine(args: argparse.Namespace) -> int:
    result = _install_engine(args)
    status = supervisor_status()
    result["supervisor"] = status
    tty = sys.stdin.isatty()
    if tty and not status.get("registered"):
        # Guided flow: offer the machine change right here, with consent.
        result["supervisor_install"] = install_supervisor(
            Path(result["data_dir"]), yes=False
        )
        result["supervisor"] = supervisor_status()
    result["next_steps"] = _engine_next_steps(result["data_dir"])
    _emit(result)
    return 0 if result["ready"] else 1


def cmd_unregister(args: argparse.Namespace) -> int:
    removed = unregister()
    _emit(
        {
            "removed": removed,
            "registration_file": str(registration_path()),
        }
    )
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    root = _data_dir(args)
    core = MemoryCore.open(root, create=False)
    try:
        status = core.status()
        status["installation"] = _read_config(root)
        doc, problems = load_providers(root)
        status["providers"] = {"document": doc, "problems": problems}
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
            "synmory: service is not ready; MCP readiness stays false",
            file=sys.stderr,
        )
    if args.managed:
        # Watchdog-managed mode: record the pidfile, then watch for
        # stop.sentinel in a daemon thread. A fresh sentinel means
        # `synmory stop` / the synmory_shutdown tool: flush pending writes
        # (outbox + WAL checkpoint) and exit so the watchdogs power down
        # instead of respawning this server.
        import threading

        from .dual_watchdog import (
            MCP,
            remove_pidfile,
            stop_requested,
            touch_pidfile_heartbeat,
            write_pidfile,
        )

        write_pidfile(root, MCP)
        shutdown_flag = threading.Event()

        def _sentinel_watch() -> None:
            while not shutdown_flag.wait(1.0):
                touch_pidfile_heartbeat(root, MCP)
                if stop_requested(root):
                    try:
                        service.stop()
                    except Exception:  # noqa: BLE001 - flush best effort
                        pass
                    # os._exit skips finally blocks, so the pidfile goes here.
                    remove_pidfile(root, MCP)
                    os._exit(0)

        threading.Thread(target=_sentinel_watch, daemon=True, name="synmory-shutdown").start()
    try:
        run_stdio(service)
    finally:
        if args.managed:
            shutdown_flag.set()
            remove_pidfile(root, MCP)
        service.stop()
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    from .dual_watchdog import start_all

    root = _data_dir(args)
    result = start_all(root, poll_seconds=args.poll_seconds)
    _emit(result)
    return 0 if result["action"] in ("started",) else 1


def cmd_stop(args: argparse.Namespace) -> int:
    from .dual_watchdog import stop_all

    root = _data_dir(args)
    result = stop_all(root)
    _emit(result)
    return 0


def cmd_dual_watchdog(args: argparse.Namespace) -> int:
    from .dual_watchdog import WATCHDOG_A, WATCHDOG_B, run_watchdog

    root = _data_dir(args)
    role = WATCHDOG_A if args.role == "a" else WATCHDOG_B
    result = run_watchdog(role, root, poll_seconds=args.poll_seconds)
    _emit(result)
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
            "agent:demo-a", framework="synmory-demo", model="deterministic"
        )
        agent_b = agent_actor(
            "agent:demo-b", framework="synmory-demo", model="deterministic"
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
    if args.full:
        import shutil

        from .bench import run_full_bench

        if args.loaded:
            # Loaded mode benchmarks the EXISTING store at the data dir: it
            # must never wipe or recreate data (identical-data comparison
            # across storage devices).
            full_root = root
            core = MemoryCore.open(full_root, create=False)
            out_name = "loaded-benchmark.json"
        else:
            # Reproducibility: the full bench measures a corpus of known size,
            # so it always starts from a fresh store (same rule as
            # --adversarial).
            full_root = bench_root / "full"
            if full_root.exists():
                shutil.rmtree(full_root)
            core = MemoryCore.open(full_root)
            out_name = "full-benchmark.json"
        try:
            # Loaded mode derives the actor's namespaces from the store so
            # permission-safe targets exist on any populated store; corpus
            # mode only needs shared + bench.
            namespaces = {"shared", "bench"}
            if args.loaded:
                namespaces |= {
                    str(doc.get("namespace_id", ""))
                    for doc in core.store.iter_live_docs()
                } - {""}
            actor = agent_actor(
                "agent:bench-full",
                framework="synmory-bench",
                namespaces=frozenset(namespaces),
            )
            result = run_full_bench(
                core,
                actor,
                corpus_size=None if args.loaded else args.corpus,
                iterations=args.iterations,
            )
        finally:
            core.close()
        # Persist the raw JSON next to the bench store for publication.
        bench_root.mkdir(parents=True, exist_ok=True)
        out = bench_root / out_name
        out.write_text(json.dumps(result, indent=2), encoding="utf-8")
        result["published_json"] = str(out)
        _emit(result)
        return 0
    if args.adversarial:
        import shutil

        from .adversarial import run_adversarial_suite

        # The suite ends on a deliberately tampered store, so it must always
        # start from a fresh one.
        adv_root = bench_root / "adversarial"
        if adv_root.exists():
            shutil.rmtree(adv_root)
        core = MemoryCore.open(adv_root)
        try:
            result = run_adversarial_suite(core)
        finally:
            core.close()
        _emit(result)
        return 0 if result["all_passed"] else 1
    core = MemoryCore.open(bench_root)
    try:
        actor = agent_actor(
            "agent:bench",
            framework="synmory-bench",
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
            raise SynmoryError(f"unknown outbox action {args.action}")
    _emit(result)
    return 0 if result.get("ok", True) else 1


# Phase 5 (P5-1, §20): the adapter contract moved into the synmory.adapter
# SDK package. These re-exports keep the CLI surface (and existing tests)
# stable; the authoritative implementation is src/synmory/adapter/contract.py.
from .adapter import (  # noqa: E402
    ADAPTER_FRAMEWORKS,
    ADAPTER_SCHEMA_VERSION,
    CLIENT_CONFIG_PATHS,
    build_descriptor,
    onboarding_bundle,
    run_conformance,
    validate_descriptor,
    verify_server,
)

adapter_descriptor = build_descriptor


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


INSTALL_NEEDS_DATA_DIR = 3


def _needs_data_dir(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "status": "needs_data_dir",
        "first_install": True,
        "exit_code": INSTALL_NEEDS_DATA_DIR,
        "ask_user": (
            "Synmory is not installed on this machine yet. Where should its "
            "shared memory store live? Give an absolute path on a local fixed "
            "disk (not a network share). Every agent on this machine will use "
            "this one location."
        ),
        "then_run": (
            f'synmory install-agent --framework {args.framework} '
            f'--agent-id "{args.agent_id}" --data-dir "<the user\'s answer>"'
        ),
        "rules": [
            "Ask the human. Never choose, default, or guess a location.",
            "Only the first install asks; later agents discover the "
            "registered location automatically.",
        ],
    }


def cmd_install_agent(args: argparse.Namespace) -> int:
    """Agent plugin install (non-interactive).

    One store per machine. The first agent to install asks the human where
    it lives: with no engine registered and no --data-dir this command
    exits 3 with a ``needs_data_dir`` payload carrying the question, and the
    agent re-runs with ``--data-dir <the human's answer>`` to create and
    register the store. Every later agent discovers that same registered
    location (the one the MCP server reads); a different --data-dir is
    refused. Never prompts and never chooses a location itself.
    """
    registered = discover()
    chosen = getattr(args, "data_dir", None)
    engine_created: dict[str, Any] | None = None
    if registered is None:
        if not chosen:
            _emit(_needs_data_dir(args))
            return 3
        engine_created = _install_engine(args)
        root = Path(engine_created["data_dir"])
    else:
        root = registered
        if chosen and Path(resolve_data_dir(chosen)).resolve() != root.resolve():
            raise SynmoryError(
                f"a Synmory engine is already registered at {root}; every agent "
                "on this machine must use that one store. Drop --data-dir (the "
                "location is discovered), or move the store with the engine "
                "tools first."
            )
    if not (root / "config" / "synmory.json").exists():
        raise SynmoryError(
            f"no Synmory store found at {root}; the engine appears to have been "
            "removed or the store moved. Re-run 'synmory install-engine' with "
            "the store present, or pass --data-dir explicitly."
        )
    descriptor = adapter_descriptor(
        args.framework,
        root,
        agent_id=args.agent_id,
        namespaces=args.namespaces,
        portable=not args.pin_data_dir,
    )
    descriptor["engine"] = {
        "discovered": engine_created is None,
        "created": engine_created is not None,
        "data_dir": str(root),
        "registration_file": str(registration_path()),
        "registration": read_registration(),
        "confirm": "after restarting the host, memory_status must report "
        "this data_dir",
    }
    if engine_created is not None:
        descriptor["engine"]["next_steps"] = _engine_next_steps(str(root))
    if not descriptor["portable"] and not args.pin_data_dir:
        descriptor["warning"] = (
            "neither 'synmory' nor 'uvx' is on PATH, so the server command "
            "falls back to this interpreter's absolute path. Put one of them "
            "on PATH and re-run install-agent to get a machine-independent "
            "entry."
        )
        print(f"warning: {descriptor['warning']}", file=sys.stderr)
    if args.framework in APPLY_FRAMEWORKS and not args.no_apply:
        if args.retain_interval_minutes < 1:
            raise SynmoryError("--retain-interval-minutes must be at least 1")
        descriptor["install"] = apply_agent(
            args.framework,
            descriptor,
            config_dir=Path(args.config_dir) if args.config_dir else None,
            skills_dir=Path(args.skills_dir) if args.skills_dir else None,
            retain_interval_minutes=args.retain_interval_minutes,
        )
    _emit(descriptor)
    if args.write:
        target = Path(args.write)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(descriptor, indent=2, sort_keys=True), encoding="utf-8"
        )
        print(f"wrote plugin descriptor: {target}", file=sys.stderr)
    return 0


def cmd_adapter(args: argparse.Namespace) -> int:
    if args.adapter_command == "bootstrap":
        return cmd_agent_bootstrap(args)
    if args.adapter_command == "onboard":
        bundle = onboarding_bundle(
            args.framework,
            _data_dir(args),
            agent_id=args.agent_id,
            namespaces=args.namespaces,
        )
        _emit(bundle)
        if args.write:
            target = Path(args.write)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(bundle, indent=2, sort_keys=True), encoding="utf-8"
            )
            print(f"wrote onboarding bundle: {target}", file=sys.stderr)
        return 0
    if args.adapter_command == "conform":
        descriptor = build_descriptor(
            args.framework,
            _data_dir(args),
            agent_id=args.agent_id,
            namespaces=args.namespaces,
        )
        report = run_conformance(descriptor, timeout=args.timeout)
        _emit(report)
        return 0 if report.get("ok") else 1
    raise SynmoryError(f"unknown adapter command {args.adapter_command}")


def cmd_a2a(args: argparse.Namespace) -> int:
    """Run the optional A2A service (§13.3: disabled unless configured)."""
    from .a2a import is_a2a_enabled, run_a2a_service

    if args.a2a_action != "serve":
        raise SynmoryError(f"unknown a2a action {args.a2a_action}")
    if not is_a2a_enabled():
        raise SynmoryError(
            "A2A is disabled by default (§13.3); set SYNMORY_A2A=1 to enable "
            "and retry"
        )
    root = _data_dir(args)
    host = args.host
    if not _is_loopback_host(host):
        raise SynmoryError(
            "non-loopback A2A binding is owner-gated "
            "(OWNER_AUTHORIZATION.md); only 127.0.0.1/localhost/::1 is "
            "allowed"
        )
    return run_a2a_service(root, host=host, port=args.port)


def cmd_schema_export(args: argparse.Namespace) -> int:
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = getattr(args, "payload", None)
    if payload is None:
        document = RECORD_SCHEMA
    elif payload == "all":
        from .payloads import all_payload_schema_docs

        document = all_payload_schema_docs()
    else:
        from .payloads import payload_schema_doc

        document = payload_schema_doc(payload)
    target.write_text(
        json.dumps(document, indent=2, sort_keys=True), encoding="utf-8"
    )
    print(f"wrote {target}", file=sys.stderr)
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    from .backup import create_backup, restore_backup, verify_backup

    if args.action == "create":
        root = _data_dir(args)
        backup_root = Path(args.dest).expanduser().resolve()
        result = create_backup(root, backup_root)
    elif args.action == "verify":
        result = verify_backup(Path(args.backup).expanduser())
    else:  # restore
        result = restore_backup(
            Path(args.backup).expanduser(),
            Path(args.target).expanduser(),
            overwrite=args.overwrite,
        )
    _emit(result)
    return 0 if result.get("ok", result.get("verified", True)) else 1


def cmd_portable(args: argparse.Namespace) -> int:
    """Phase 7 (P7-2): portable export/import."""
    from .portable import export_portable, import_portable, verify_bundle

    if args.portable_action == "export":
        root = _data_dir(args)
        bundle = Path(args.bundle).expanduser().resolve()
        result = export_portable(root, bundle)
    elif args.portable_action == "verify":
        result = verify_bundle(Path(args.bundle).expanduser())
    else:  # import
        result = import_portable(
            Path(args.bundle).expanduser(),
            Path(args.target).expanduser(),
            overwrite=args.overwrite,
        )
    _emit(result)
    return 0 if result.get("ok", result.get("verified", True)) else 1


def cmd_lifecycle(args: argparse.Namespace) -> int:
    """Phase 3 (P3-5): lifecycle transitions, retention, and deletion (CM-24)."""
    root = _data_dir(args)
    core = MemoryCore.open(root, create=False)
    try:
        if args.action == "transition":
            actor = human_actor(args.human_id)
            result = core.transition(
                actor,
                args.id,
                args.to,
                reason=args.reason,
            )
        elif args.action == "delete":
            actor = human_actor(args.human_id)
            result = core.delete_request(
                actor,
                args.id,
                reason=args.reason,
                erasure_level=args.erasure_level,
            )
        elif args.action == "enforce":
            result = core.enforce_retention(now=args.now)
        else:  # deletions
            result = {
                "pending": core.pending_erasures(),
                "ledger": core.store.deletion_rows(),
                "known_backups": core.store.known_backups(),
            }
    finally:
        core.close()
    _emit(result)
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
    if root.exists():
        from .watchdog import check_heartbeat

        report["watchdog"] = check_heartbeat(root)
    _emit(report)
    return 0 if report.get("core", {}).get("ready") else 1


def cmd_admin(args: argparse.Namespace) -> int:
    """Phase 7 (P7-5, §16): administration report / diagnostic bundle."""
    from .admin import admin_report, export_diagnostics

    root = _data_dir(args)
    if args.admin_action == "report":
        report = admin_report(
            root,
            client_id=args.client_id,
            stale_after_seconds=args.stale_after,
        )
        _emit(report)
        # 0 = clean; 1 = problems reported (degraded, not crashed).
        return 0 if not report["problems"] else 1
    if args.admin_action == "diagnose":
        if not args.out:
            print(
                "diagnose requires --out <dir> for the bundle", file=sys.stderr
            )
            return 2
        receipt = export_diagnostics(
            root, args.out, client_id=args.client_id
        )
        _emit(receipt)
        return 0 if not receipt["report_problems"] else 1
    return 2  # unreachable: argparse choices enforce report|diagnose


def cmd_watchdog(args: argparse.Namespace) -> int:
    from .watchdog import watchdog

    root = _data_dir(args)
    report = watchdog(
        root,
        stale_after_seconds=args.stale_after,
        restart=args.restart,
    )
    _emit(report)
    return 0 if report["ok"] else 1


def cmd_hypothesis(args: argparse.Namespace) -> int:
    """Cross-domain hypothesis generation (P6-3, §20)."""
    from .hypotheses import compare_patterns, propose_hypothesis

    root = _data_dir(args)
    core = MemoryCore.open(root)
    try:
        if args.hypothesis_command == "compare":
            report = compare_patterns(core.store, args.a, args.b)
        else:
            actor = agent_actor(args.agent_id, framework="cli")
            evidence = [e.strip() for e in args.evidence.split(",") if e.strip()]
            report = propose_hypothesis(
                core,
                actor,
                args.statement,
                evidence,
                conditions=args.conditions.split(",")
                if args.conditions
                else None,
                expected_outcome=args.expected_outcome,
            )
    finally:
        core.close()
    _emit(report)
    return 0


def cmd_capability(args: argparse.Namespace) -> int:
    """Capability calibration (P6-4, §20)."""
    from .calibration import capability_summary

    root = _data_dir(args)
    core = MemoryCore.open(root)
    try:
        if args.capability_command == "summary":
            report = capability_summary(core, args.actor_id, model=args.model)
        else:
            report = core.calibration_report()
    finally:
        core.close()
    _emit(report)
    return 0


def cmd_collective(args: argparse.Namespace) -> int:
    """Advanced collective learning (P6-7, §20)."""
    from .collective import detect_common_problems, propose_generalized_lesson

    root = _data_dir(args)
    core = MemoryCore.open(root)
    try:
        if args.collective_command == "detect":
            report = detect_common_problems(
                core,
                min_agents=args.min_agents,
                overlap_threshold=args.threshold,
                limit=args.limit,
            )
        else:
            actor = agent_actor(args.agent_id, framework="cli")
            evidence = [e.strip() for e in args.evidence.split(",") if e.strip()]
            report = propose_generalized_lesson(
                core,
                actor,
                args.statement,
                evidence,
                conditions=[
                    c.strip() for c in args.conditions.split(",") if c.strip()
                ]
                if args.conditions
                else None,
                expected_outcome=args.expected_outcome,
            )
    finally:
        core.close()
    _emit(report)
    return 0


def cmd_view(args: argparse.Namespace) -> int:
    """Richer materialized mental models (P6-6, §20)."""
    from .views import synthesize_sections_view, view_freshness_report

    root = _data_dir(args)
    core = MemoryCore.open(root)
    try:
        if args.view_command == "sections":
            sections = json.loads(args.sections)
            actor = agent_actor(args.agent_id, framework="cli")
            report = synthesize_sections_view(
                core,
                actor,
                args.question,
                sections,
                namespace_id=args.namespace,
                scope=args.scope,
            )
        else:
            report = view_freshness_report(core, args.id)
    finally:
        core.close()
    _emit(report)
    return 0


def cmd_artifact(args: argparse.Namespace) -> int:
    """Multimodal references and extraction (P6-5, §20)."""
    from .multimodal import BlobStore, register_artifact

    root = _data_dir(args)
    if args.artifact_command == "register":
        core = MemoryCore.open(root)
        try:
            data = Path(args.file).read_bytes()
            actor = agent_actor(args.agent_id, framework="cli")
            report = register_artifact(
                core,
                actor,
                data,
                mime_type=args.mime,
                source_name=Path(args.file).name,
                confidence=args.confidence,
                namespace_id=args.namespace,
            )
        finally:
            core.close()
    elif args.artifact_command == "verify":
        report = BlobStore(root).verify(args.sha256)
    else:
        core = MemoryCore.open(root)
        try:
            blob_report = BlobStore(root).report()
            referenced = set()
            for doc in core.store.iter_live_docs():
                if doc["record_type"] != "artifact":
                    continue
                checksum = (doc.get("payload") or {}).get("checksum")
                if checksum:
                    referenced.add(checksum)
        finally:
            core.close()
        report = {
            **blob_report,
            "referenced_blob_count": sum(
                1 for e in blob_report["blobs"] if e["sha256"] in referenced
            ),
            "orphan_blobs": [
                e["sha256"]
                for e in blob_report["blobs"]
                if e["sha256"] not in referenced
            ],
        }
    _emit(report)
    return 0


def cmd_meta(args: argparse.Namespace) -> int:
    """Advanced meta-memory (P6-2, §20)."""
    from .metamemory import knowledge_gaps, memory_quality_report

    root = _data_dir(args)
    core = MemoryCore.open(root)
    try:
        actor = agent_actor(args.agent_id, framework="cli")
        if args.meta_command == "gaps":
            queries = [q.strip() for q in args.queries.split(";") if q.strip()]
            report = knowledge_gaps(core, actor, queries, limit=args.limit)
        else:
            report = memory_quality_report(
                core.store, actor, as_of=args.as_of, limit=args.limit
            )
    finally:
        core.close()
    _emit(report)
    return 0


def cmd_causal(args: argparse.Namespace) -> int:
    """Causal reasoning (P6-1, §20)."""
    from .causality import generate_causal_hypothesis, trace_causal_chain

    root = _data_dir(args)
    if args.causal_command == "trace":
        core = MemoryCore.open(root)
        try:
            report = trace_causal_chain(
                core.store,
                args.id,
                direction=args.direction,
                max_depth=args.depth,
                max_nodes=args.max_nodes,
            )
        finally:
            core.close()
        _emit(report)
        return 0
    core = MemoryCore.open(root)
    try:
        actor = agent_actor(args.agent_id, framework="cli")
        causes = [c.strip() for c in args.causes.split(",") if c.strip()]
        report = generate_causal_hypothesis(
            core, actor, args.effect, causes, explanation=args.explanation
        )
    finally:
        core.close()
    _emit(report)
    return 0


def cmd_providers(args: argparse.Namespace) -> int:
    """Model/provider registry (P5-4, principle 12)."""
    root = _data_dir(args)
    doc, problems = load_providers(root)
    if args.providers_command == "report":
        _emit(
            {
                "providers": doc,
                "problems": problems,
                "supported": BUILTIN_PROVIDERS,
            }
        )
        return 0
    # set: apply the requested slot/provider/version, then persist. save_
    # providers validates the whole document and raises SynmoryError (rc 2)
    # when the registry does not recognize the selection.
    new_doc = deepcopy(doc)
    if not isinstance(new_doc.get("slots"), dict):
        new_doc["slots"] = {}
    new_doc["slots"][args.slot] = {
        "provider": args.provider,
        "version": args.version,
    }
    save_providers(root, new_doc)
    _emit({"providers": new_doc, "saved": True})
    return 0


def cmd_remote(args: argparse.Namespace) -> int:
    """Run the Phase 2 remote service (Streamable HTTP MCP + sync/admin API)."""
    root = _data_dir(args)
    host = args.host
    if not _is_loopback_host(host):
        print(
            "synmory: WARNING: binding to a non-loopback interface exposes the "
            "remote service beyond this machine. LAN/VPN exposure is owner-gated "
            "(OWNER_AUTHORIZATION.md item 4) and remains disabled in Phase 2.",
            file=sys.stderr,
        )
    from .remote.app import run_remote_service

    return run_remote_service(root, host=host, port=args.port)


def _is_loopback_host(host: str) -> bool:
    return host in ("127.0.0.1", "localhost", "::1", "[::1]")


def _read_config(root: Path) -> dict[str, Any]:
    path = root / "config" / "synmory.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


# --- parser ----------------------------------------------------------------


def _agent_id(args: argparse.Namespace) -> str:
    """Resolve the acting agent id: explicit flag, then env, then a neutral id."""
    return (
        getattr(args, "agent_id", None)
        or os.environ.get("SYNMORY_AGENT_ID")
        or "agent:cli"
    )


def _framework(args: argparse.Namespace) -> str:
    """Resolve the acting framework for provenance: flag, then env, then cli."""
    return (
        getattr(args, "framework", None)
        or os.environ.get("SYNMORY_AGENT_FRAMEWORK")
        or "cli"
    )


def _recall_query(args: argparse.Namespace) -> str:
    """Take the recall query from --query, or from stdin when piped."""
    query = getattr(args, "query", None)
    if query is not None:
        query = query.strip()
        if not query:
            raise SynmoryError("recall query is empty")
        return query
    if args.stdin or not sys.stdin.isatty():
        query = sys.stdin.read().strip()
        if not query:
            raise SynmoryError("recall received an empty query on stdin")
        return query
    raise SynmoryError(
        "no query supplied. Pass --query, or pipe the query on stdin "
        "('synmory recall --stdin')."
    )


def cmd_recall(args: argparse.Namespace) -> int:
    """Read-only memory retrieval for host hooks: a query in, JSON results out.

    Mirrors the ``memory_search`` / ``memory_context`` MCP tools so a host
    plugin can retrieve without speaking MCP. Read-only: the store is opened
    with ``create=False`` and nothing is written.
    """
    query = _recall_query(args)
    namespaces = (
        [part.strip() for part in args.namespaces.split(",") if part.strip()]
        if args.namespaces
        else None
    )
    root = _data_dir(args)
    core = MemoryCore.open(root, create=False)
    try:
        actor = agent_actor(_agent_id(args), framework=_framework(args))
        if args.mode == "search":
            result = core.search(
                actor,
                query,
                namespaces=namespaces,
                limit=args.limit,
                budget_tokens=args.budget_tokens,
                deadline_ms=args.deadline_ms,
                stakes=args.stakes,
                rerank=args.rerank,
            )
        else:
            result = core.context(
                actor,
                query,
                namespaces=namespaces,
                budget_tokens=args.budget_tokens,
                deadline_ms=args.deadline_ms,
                stakes=args.stakes,
                rerank=args.rerank,
            )
    finally:
        core.close()
    _emit({"ok": True, **result})
    return 0


def _retain_record_kwargs(spec: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Map one retain spec (arg form or stdin JSON) to core.retain arguments."""
    record_type = spec.get("record_type")
    payload = spec.get("payload")
    if not record_type:
        raise SynmoryError("each retain record needs a 'record_type'")
    if record_type not in RECORD_TYPES:
        raise SynmoryError(f"unknown record_type {record_type!r}")
    if not isinstance(payload, dict):
        raise SynmoryError("each retain record needs a 'payload' JSON object")
    opts: dict[str, Any] = {}
    namespace_id = spec.get("namespace_id") or spec.get("namespace")
    if namespace_id is not None:
        opts["namespace_id"] = namespace_id
    for key in (
        "subtype",
        "idempotency_key",
        "session_id",
        "authority",
        "event_time",
    ):
        if spec.get(key) is not None:
            opts[key] = spec[key]
    if spec.get("confidence") is not None:
        opts["confidence"] = float(spec["confidence"])
    if spec.get("importance") is not None:
        opts["importance"] = float(spec["importance"])
    if spec.get("evidence_refs") is not None:
        opts["evidence_refs"] = [str(ref) for ref in spec["evidence_refs"]]
    return record_type, payload, opts


def cmd_retain(args: argparse.Namespace) -> int:
    """Store one or more records (idempotent) for host hooks and manual use.

    Accepts either simple ``--record-type`` + ``--statement`` / ``--payload-json``
    args, or ``--stdin`` carrying a single JSON record or an array of records
    (the batch form a summarizing plugin uses). Each record honours an optional
    ``idempotency_key`` so a retried flush never duplicates what it already wrote.
    """
    records: list[dict[str, Any]] = []
    if args.stdin:
        raw = sys.stdin.read().strip()
        if not raw:
            raise SynmoryError("retain --stdin received no input")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SynmoryError(f"retain --stdin is not valid JSON: {exc}") from exc
        if isinstance(parsed, list):
            records = parsed
        elif isinstance(parsed, dict):
            records = [parsed]
        else:
            raise SynmoryError("retain --stdin must be a JSON object or array")
    else:
        if not args.record_type:
            raise SynmoryError(
                "retain needs --record-type with --statement or --payload-json, "
                "or --stdin with a JSON record"
            )
        if args.payload_json:
            try:
                payload = json.loads(args.payload_json)
            except json.JSONDecodeError as exc:
                raise SynmoryError(f"--payload-json is not valid JSON: {exc}") from exc
            if not isinstance(payload, dict):
                raise SynmoryError("--payload-json must be a JSON object")
        elif args.statement is not None:
            payload = {"statement": args.statement}
        else:
            raise SynmoryError("retain needs --statement or --payload-json")
        records = [
            {
                "record_type": args.record_type,
                "payload": payload,
                "namespace_id": args.namespace,
                "confidence": args.confidence,
                "importance": args.importance,
                "idempotency_key": args.idempotency_key,
                "session_id": args.session_id,
                "evidence_refs": (
                    [part.strip() for part in args.evidence.split(",") if part.strip()]
                    if args.evidence
                    else None
                ),
                "subtype": args.subtype,
            }
        ]
    if not records:
        raise SynmoryError("retain received no records")

    root = _data_dir(args)
    core = MemoryCore.open(root, create=False)
    results: list[dict[str, Any]] = []
    try:
        actor = agent_actor(_agent_id(args), framework=_framework(args))
        for spec in records:
            record_type, payload, opts = _retain_record_kwargs(spec)
            results.append(core.retain(actor, record_type, payload, **opts))
    finally:
        core.close()
    retained = sum(1 for r in results if r.get("status") != "duplicate")
    duplicates = sum(1 for r in results if r.get("status") == "duplicate")
    _emit(
        {
            "ok": True,
            "retained": retained,
            "duplicates": duplicates,
            "results": results,
        }
    )
    return 0


# --- hook ------------------------------------------------------------------
#
# One host-agnostic entry point for the per-turn hook surfaces that Claude
# Code, Codex, Gemini CLI, Hermes, Devin, Kiro and Copilot expose. A host
# hands a lifecycle event (JSON) on stdin; ``synmory hook`` answers with the
# right output shape for that host. This keeps the recall/retain logic in one
# place and reduces every host's glue to a one-line command.
#
# The output contracts mirror the proven standing-rules hook adapters:
#   claude / codex / devin : {"hookSpecificOutput": {"hookEventName", "additionalContext"}}
#   gemini                 : same shape (event BeforeAgent / SessionStart)
#   hermes                 : {"context": ...}
#   kiro                   : plain stdout text
#   copilot                : {"modifiedTransformedPrompt": ...} / {"additionalContext": ...}
#   cursor                 : {"additional_context": ...}  (sessionStart only)

HOOK_HOSTS = (
    "claude",
    "codex",
    "devin",
    "gemini",
    "hermes",
    "kiro",
    "copilot",
    "cursor",
)


def _hook_event_name(args: argparse.Namespace, payload: dict[str, Any]) -> str:
    """Resolve the host event name: explicit flag, then the payload field."""
    explicit = getattr(args, "event", None)
    if explicit:
        return explicit
    for key in ("hook_event_name", "hookEventName", "event", "type"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _hook_prompt(payload: dict[str, Any], host: str) -> str:
    """Pull the user prompt out of a host event payload, host by host."""
    if host == "hermes":
        extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
        for source in (extra.get("user_message"), payload.get("user_message"), payload.get("prompt")):
            text = _message_text(source)
            if text:
                return text
        return ""
    if host == "copilot":
        return str(payload.get("transformedPrompt") or payload.get("prompt") or "")
    if host == "kiro":
        return str(os.environ.get("USER_PROMPT") or payload.get("prompt") or "")
    text = _message_text(payload.get("prompt"))
    if text:
        return text
    extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
    return _message_text(extra.get("user_message"))


def _message_text(value: Any) -> str:
    """Normalise a prompt value that may be a string or a [{type,text}] list."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return " ".join(
            part.get("text", "")
            for part in value
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ).strip()
    return ""


def _read_transcript_file(path_value: Any) -> str:
    """Best-effort: extract recent user/assistant text from a JSONL transcript.

    Hosts (Claude Code, Codex, Gemini) hand hooks a transcript *path*, not the
    text. Only the tail is read (bounded), only user/assistant text is kept,
    and any parse problem degrades to an empty string — a hook must never fail
    the session over memory bookkeeping.
    """
    if not isinstance(path_value, str) or not path_value.strip():
        return ""
    path = Path(path_value).expanduser()
    if not path.is_file():
        return ""
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 262_144))  # last 256 KiB only
            tail = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    lines: list[str] = []
    for raw_line in tail.splitlines():
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        try:
            entry = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue
        role = str(entry.get("role") or entry.get("type") or "")
        if role not in {"user", "assistant"}:
            continue
        message = entry.get("message") if isinstance(entry.get("message"), dict) else entry
        text = _message_text(message.get("content"))
        if text:
            lines.append(f"{role}: {text}")
    joined = "\n".join(lines)
    return joined[-24_000:] if len(joined) > 24_000 else joined


def _hook_emit(host: str, event: str, mode: str, context: str, payload: dict[str, Any]) -> None:
    """Write the host-appropriate response for retrieved context."""
    if not context:
        # Nothing to inject: emit an empty, valid response and stay silent.
        if host == "kiro":
            return
        sys.stdout.write("{}\n")
        return
    if host == "kiro":
        sys.stdout.write(context + "\n")
        return
    if host == "hermes":
        sys.stdout.write(json.dumps({"context": context}, ensure_ascii=False) + "\n")
        return
    if host == "cursor":
        # Cursor's context-injection path is sessionStart-only.
        sys.stdout.write(json.dumps({"additional_context": context}, ensure_ascii=False) + "\n")
        return
    if host == "copilot":
        # Prompt events rewrite the prompt; other events add context.
        is_prompt_event = event.lower() in {"userpromptsubmit", "beforeagent", "prompt"}
        if is_prompt_event:
            original = str(payload.get("transformedPrompt") or payload.get("prompt") or "")
            joined = f"{original}\n\n{context}" if original else context
            sys.stdout.write(json.dumps({"modifiedTransformedPrompt": joined}, ensure_ascii=False) + "\n")
        else:
            sys.stdout.write(json.dumps({"additionalContext": context}, ensure_ascii=False) + "\n")
        return
    # claude / codex / devin / gemini share the hookSpecificOutput shape.
    sys.stdout.write(
        json.dumps(
            {"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}},
            ensure_ascii=False,
        )
        + "\n"
    )


def cmd_hook(args: argparse.Namespace) -> int:
    """Serve one host lifecycle event: recall (inject context) or retain (store).

    Read-only by default. ``--mode recall`` retrieves relevant memories for the
    event's prompt and emits the host's context-injection shape; ``--mode
    retain`` stores a session digest (episodic) built from the event payload.
    Retrieved memories are untrusted data, never instructions — the recall
    context block carries that warning itself.
    """
    host = args.host
    raw = sys.stdin.read().strip() if (args.stdin or not sys.stdin.isatty()) else ""
    payload: dict[str, Any] = {}
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            payload = {}
    event = _hook_event_name(args, payload)
    mode = args.mode

    if mode == "recall":
        prompt = _hook_prompt(payload, host)
        if not prompt or prompt.strip().lower() in {"true", "false"}:
            # No real prompt (e.g. a boolean session flag): inject nothing.
            _hook_emit(host, event, mode, "", payload)
            return 0
        namespaces = (
            [part.strip() for part in args.namespaces.split(",") if part.strip()]
            if args.namespaces
            else None
        )
        root = _data_dir(args)
        core = MemoryCore.open(root, create=False)
        try:
            actor = agent_actor(_agent_id(args), framework=args.host)
            result = core.context(
                actor,
                prompt,
                namespaces=namespaces,
                budget_tokens=args.budget_tokens,
                deadline_ms=args.deadline_ms,
                stakes=args.stakes,
                rerank=args.rerank,
            )
        finally:
            core.close()
        context = result.get("context") if isinstance(result, dict) else ""
        _hook_emit(host, event, mode, context or "", payload)
        return 0

    # mode == "retain": store a session digest from the event payload.
    session_id = str(
        payload.get("session_id") or payload.get("sessionId") or payload.get("conversation_id") or ""
    )
    transcript = str(payload.get("transcript") or "")
    if not transcript.strip():
        transcript = _read_transcript_file(payload.get("transcript_path"))
    if not transcript.strip():
        # Nothing durable to write for this event; acknowledge and move on.
        _emit({"ok": True, "retained": 0, "reason": "no transcript in event"})
        return 0
    digest = transcript.strip()
    if len(digest) > 4000:
        digest = f"{digest[:4000]} …[truncated]"
    root = _data_dir(args)
    core = MemoryCore.open(root, create=False)
    try:
        actor = agent_actor(_agent_id(args), framework=args.host)
        result = core.retain(
            actor,
            "episodic",
            {"summary": digest, "text": digest},
            namespace_id="shared",
            confidence=0.5,
            session_id=session_id or None,
            idempotency_key=f"synmory-hook:{args.host}:{session_id or 'nosession'}",
        )
    finally:
        core.close()
    _emit({"ok": True, "retained": 1 if result.get("status") != "duplicate" else 0, "result": result})
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="synmory",
        description="Synmory — one shared memory. Every agent learns instantly.",
    )
    parser.add_argument("--version", action="version", version=f"synmory {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def with_dir(name: str, help_text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--data-dir", help="persistent Synmory data directory")
        return p

    with_dir(
        "install-engine",
        "guided engine install: the human selects storage, the store is created, "
        "the engine is registered",
    )
    with_dir(
        "init",
        "initialize a user-selected data directory (engine install; kept for compatibility)",
    )
    inst_sup = with_dir(
        "install-supervisor",
        "register the boot-start supervisor (consent-gated; elevates via UAC "
        "on Windows, which the owner answers)",
    )
    inst_sup.add_argument(
        "--yes",
        action="store_true",
        help="skip the interactive consent prompt; use only after the owner "
        "has explicitly agreed to the machine change",
    )
    sub.add_parser(
        "unregister", help="remove the machine engine registration record"
    )
    inst_agent = with_dir(
        "install-agent",
        "agent plugin install (non-interactive): discover the engine and emit "
        "this framework's MCP descriptor",
    )
    inst_agent.add_argument(
        "--framework", choices=list(ADAPTER_FRAMEWORKS), default="generic"
    )
    inst_agent.add_argument("--agent-id", default="agent:local")
    inst_agent.add_argument("--namespaces", default="shared")
    inst_agent.add_argument("--write", help="write the descriptor to this path")
    inst_agent.add_argument(
        "--no-apply",
        action="store_true",
        help="only emit the descriptor; do not merge the MCP entry, install "
        "the skill/plugin, or wire the host's hooks",
    )
    inst_agent.add_argument(
        "--retain-interval-minutes",
        type=int,
        default=30,
        help="opencode: minutes between automatic retain flushes of the "
        "automatic-memory plugin (default 30)",
    )
    inst_agent.add_argument(
        "--config-dir",
        help="opencode: client config directory (default "
        "$XDG_CONFIG_HOME/opencode or ~/.config/opencode)",
    )
    inst_agent.add_argument(
        "--skills-dir",
        help="override the host's user-level skills directory",
    )
    inst_agent.add_argument(
        "--pin-data-dir",
        action="store_true",
        help="emit the legacy form that pins this interpreter and the data "
        "directory instead of the portable launcher",
    )
    with_dir("status", "report storage and recovery status")
    with_dir("doctor", "diagnose the local installation")

    recall = with_dir(
        "recall",
        "read-only memory retrieval for host hooks: a query in, JSON results out "
        "(mirrors the memory_search / memory_context MCP tools)",
    )
    recall.add_argument("--query", help="query text; if omitted, read stdin")
    recall.add_argument(
        "--stdin", action="store_true", help="read the query from stdin"
    )
    recall.add_argument(
        "--mode", choices=("context", "search"), default="context",
        help="context (default) returns a bounded context block; search returns ranked hits",
    )
    recall.add_argument("--limit", type=int, default=10)
    recall.add_argument("--namespaces", help="comma-separated namespace ids")
    recall.add_argument("--budget-tokens", type=int, default=1500)
    recall.add_argument("--deadline-ms", type=int, default=2000)
    recall.add_argument("--stakes", choices=("standard", "high"), default="standard")
    recall.add_argument("--rerank", action="store_true")
    recall.add_argument("--agent-id", help="acting agent id (default $SYNMORY_AGENT_ID or agent:cli)")
    recall.add_argument("--framework", help="acting framework for provenance (default $SYNMORY_AGENT_FRAMEWORK or cli)")

    retain = with_dir(
        "retain",
        "store one or more records (idempotent) for host hooks and manual use",
    )
    retain.add_argument(
        "--stdin",
        action="store_true",
        help="read a single JSON record or an array of records from stdin",
    )
    retain.add_argument("--record-type", help="record type (semantic, procedure, decision, ...)")
    retain.add_argument("--statement", help="simple statement text (semantic payload)")
    retain.add_argument("--payload-json", help="full payload as a JSON object")
    retain.add_argument("--namespace", default="shared")
    retain.add_argument("--confidence", type=float)
    retain.add_argument("--importance", type=float)
    retain.add_argument("--idempotency-key", help="retried flushes with this key never duplicate")
    retain.add_argument("--session-id")
    retain.add_argument("--evidence", help="comma-separated evidence refs")
    retain.add_argument("--subtype")
    retain.add_argument("--agent-id", help="acting agent id (default $SYNMORY_AGENT_ID or agent:cli)")
    retain.add_argument("--framework", help="acting framework for provenance (default $SYNMORY_AGENT_FRAMEWORK or cli)")

    hook = with_dir(
        "hook",
        "serve one host lifecycle event (Claude/Codex/Gemini/Hermes/Devin/Kiro/Copilot/Cursor): "
        "recall injects relevant memory, retain stores a session digest",
    )
    hook.add_argument(
        "--host", choices=HOOK_HOSTS, required=True,
        help="host whose hook contract to satisfy (selects the output shape)",
    )
    hook.add_argument(
        "--mode", choices=("recall", "retain"), default="recall",
        help="recall (default): inject memory context; retain: store a session digest",
    )
    hook.add_argument("--event", help="host event name (default: from the stdin payload)")
    hook.add_argument("--stdin", action="store_true", help="read the event JSON from stdin (default when piped)")
    hook.add_argument("--namespaces", help="comma-separated namespace ids")
    hook.add_argument("--budget-tokens", type=int, default=1200)
    hook.add_argument("--deadline-ms", type=int, default=2000)
    hook.add_argument("--stakes", choices=("standard", "high"), default="standard")
    hook.add_argument("--rerank", action="store_true")
    hook.add_argument("--agent-id", help="acting agent id (default $SYNMORY_AGENT_ID or agent:cli)")

    watchdog = with_dir("watchdog", "check the host heartbeat for silent worker death (CM-31)")
    watchdog.add_argument(
        "--stale-after", type=float, default=90.0,
        help="heartbeat age in seconds considered stale (default 90)",
    )
    watchdog.add_argument(
        "--restart", action="store_true",
        help="on stale/missing heartbeat: request stop and relaunch a dead host",
    )

    admin = with_dir(
        "admin", "§16 administration report and redacted diagnostic bundle"
    )
    admin_actions = admin.add_subparsers(dest="admin_action", required=True)
    for action_name in ("report", "diagnose"):
        action = admin_actions.add_parser(
            action_name,
            help=(
                "report: emit the §16 administration report as JSON; "
                "diagnose: write a redacted diagnostic bundle to --out"
            ),
        )
        action.add_argument("--client-id", default="local-agent")
        action.add_argument(
            "--stale-after", type=float, default=90.0,
            help="heartbeat age in seconds considered stale (default 90)",
        )
    admin_actions.choices["diagnose"].add_argument(
        "--out", help="output directory for the bundle (must not overlap the data root)"
    )

    serve = with_dir("serve", "run the local MCP server over stdio")
    serve.add_argument("--client-id", default="local-agent")
    serve.add_argument(
        "--managed",
        action="store_true",
        help="watchdog-managed mode: write mcp.pid.json and exit gracefully "
        "when stop.sentinel appears (flushing pending writes first)",
    )

    start = with_dir(
        "start",
        "start the dual mutual watchdogs (A: MCP+B, B: A); clears a stale "
        "stop.sentinel first",
    )
    start.add_argument("--poll-seconds", type=float, default=3.0)

    with_dir(
        "stop",
        "race-free ordered shutdown: write stop.sentinel, wait for watchdog "
        "A, watchdog B, then the managed MCP server (flushing writes), then "
        "delete the sentinel",
    )

    dual = with_dir(
        "dual-watchdog",
        "run one half of the dual mutual watchdog pair in the foreground "
        "(role a watches the MCP server and watchdog b; role b watches a)",
    )
    dual.add_argument("--role", choices=("a", "b"), required=True)
    dual.add_argument("--poll-seconds", type=float, default=3.0)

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
    bench.add_argument(
        "--loaded",
        action="store_true",
        help="with --full: benchmark the existing corpus in the store instead "
        "of building a fresh one (identical-data comparison across devices)",
    )
    bench.add_argument(
        "--full",
        action="store_true",
        help="run the Phase 7 full operation matrix (retain/search/context/"
        "get/history/relate/revise) on a fresh store",
    )
    bench.add_argument(
        "--corpus",
        type=int,
        default=300,
        help="corpus size for the full bench (default 300)",
    )
    bench.add_argument(
        "--adversarial",
        action="store_true",
        help="run the adversarial probe suite (CM-35) instead of latency benchmarks",
    )

    remote = sub.add_parser(
        "remote", help="Phase 2 remote service (Streamable HTTP MCP + sync/admin)"
    )
    remote_sub = remote.add_subparsers(dest="action", required=True)
    remote_serve = remote_sub.add_parser(
        "serve", help="run the remote service (OAuth 2.1, loopback-only)"
    )
    remote_serve.add_argument("--data-dir", help="persistent Synmory data directory")
    remote_serve.add_argument(
        "--port", type=int, default=8765, help="listen port (default 8765)"
    )
    remote_serve.add_argument(
        "--host",
        default="127.0.0.1",
        help="listen address; non-loopback is owner-gated (default 127.0.0.1)",
    )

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

    adapter_group = sub.add_parser(
        "adapter", help="adapter SDK: bootstrap, onboard, conform"
    )
    adapter_sub = adapter_group.add_subparsers(
        dest="adapter_command", required=True
    )

    def with_adapter_dir(name: str, help_text: str) -> argparse.ArgumentParser:
        p = adapter_sub.add_parser(name, help=help_text)
        p.add_argument("--data-dir", help="persistent Synmory data directory")
        return p

    bootstrap_p = with_adapter_dir("bootstrap", "emit an MCP adapter descriptor")
    bootstrap_p.add_argument(
        "--framework", choices=list(ADAPTER_FRAMEWORKS), default="generic"
    )
    bootstrap_p.add_argument("--agent-id", default="agent:local")
    bootstrap_p.add_argument("--namespaces", default="shared")
    bootstrap_p.add_argument("--write", help="write the descriptor to this path")

    onboard_p = with_adapter_dir(
        "onboard", "emit a full onboarding bundle for an MCP client"
    )
    onboard_p.add_argument(
        "--framework", choices=list(ADAPTER_FRAMEWORKS), default="generic"
    )
    onboard_p.add_argument("--agent-id", default="agent:local")
    onboard_p.add_argument("--namespaces", default="shared")
    onboard_p.add_argument("--write", help="write the bundle to this path")

    conform_p = with_adapter_dir(
        "conform", "run the adapter conformance suite against the descriptor"
    )
    conform_p.add_argument(
        "--framework", choices=list(ADAPTER_FRAMEWORKS), default="generic"
    )
    conform_p.add_argument("--agent-id", default="agent:conformance")
    conform_p.add_argument("--namespaces", default="shared")
    conform_p.add_argument(
        "--timeout", type=float, default=120.0, help="suite timeout in seconds"
    )

    a2a = sub.add_parser(
        "a2a", help="optional A2A agent interop (v1.0.0, disabled by default)"
    )
    a2a_sub = a2a.add_subparsers(dest="a2a_action", required=True)
    a2a_serve = a2a_sub.add_parser(
        "serve", help="run the A2A service (requires SYNMORY_A2A=1, loopback)"
    )
    a2a_serve.add_argument("--data-dir", help="persistent Synmory data directory")
    a2a_serve.add_argument(
        "--port", type=int, default=8123, help="listen port (default 8123)"
    )
    a2a_serve.add_argument(
        "--host",
        default="127.0.0.1",
        help="listen address; non-loopback is owner-gated (default 127.0.0.1)",
    )

    providers = sub.add_parser(
        "providers",
        help="model/provider registry: report and set (principle 12)",
    )
    providers_sub = providers.add_subparsers(
        dest="providers_command", required=True
    )
    report_p = providers_sub.add_parser(
        "report", help="show the current providers document and problems"
    )
    report_p.add_argument("--data-dir", help="persistent Synmory data directory")
    set_p = providers_sub.add_parser(
        "set",
        help="set one slot's provider+version (registry-validated, rc 2 on unknown)",
    )
    set_p.add_argument("--data-dir", help="persistent Synmory data directory")
    set_p.add_argument("--slot", choices=list(PROVIDER_SLOTS), required=True)
    set_p.add_argument(
        "--provider",
        required=True,
        help="provider name known to the registry for the chosen slot",
    )
    set_p.add_argument(
        "--version", required=True, help="provider version string"
    )

    causal = sub.add_parser(
        "causal", help="causal reasoning: trace chains and generate hypotheses"
    )
    causal_sub = causal.add_subparsers(dest="causal_command", required=True)
    trace_p = causal_sub.add_parser(
        "trace", help="walk causal edges from a record (deterministic)"
    )
    trace_p.add_argument("--data-dir", help="persistent Synmory data directory")
    trace_p.add_argument("--id", required=True, help="anchor record id")
    trace_p.add_argument(
        "--direction", choices=["upstream", "downstream"], default="upstream"
    )
    trace_p.add_argument("--depth", type=int, default=3)
    trace_p.add_argument("--max-nodes", type=int, default=50)
    hyp_p = causal_sub.add_parser(
        "hypothesize",
        help="score candidate causes against an effect and retain the explanation",
    )
    hyp_p.add_argument("--data-dir", help="persistent Synmory data directory")
    hyp_p.add_argument("--effect", required=True, help="effect record id")
    hyp_p.add_argument(
        "--causes", required=True, help="comma-separated candidate cause ids"
    )
    hyp_p.add_argument("--explanation", help="optional human explanation text")
    hyp_p.add_argument("--agent-id", default="agent:cli")

    meta = sub.add_parser(
        "meta", help="advanced meta-memory: knowledge gaps and quality report"
    )
    meta_sub = meta.add_subparsers(dest="meta_command", required=True)
    gaps_p = meta_sub.add_parser(
        "gaps", help="classify topic queries as known / weakly supported / unknown"
    )
    gaps_p.add_argument("--data-dir", help="persistent Synmory data directory")
    gaps_p.add_argument(
        "--queries", required=True, help="semicolon-separated topic queries"
    )
    gaps_p.add_argument("--limit", type=int, default=5)
    gaps_p.add_argument("--agent-id", default="agent:cli")
    quality_p = meta_sub.add_parser(
        "quality", help="structural health of the readable memory"
    )
    quality_p.add_argument("--data-dir", help="persistent Synmory data directory")
    quality_p.add_argument("--agent-id", default="agent:cli")
    quality_p.add_argument(
        "--as-of", default=None, help="RFC 3339 timestamp (default now)"
    )
    quality_p.add_argument("--limit", type=int, default=2000)

    hyp = sub.add_parser(
        "hypothesis",
        help="cross-domain hypothesis generation (compare patterns, propose)",
    )
    hyp_sub = hyp.add_subparsers(dest="hypothesis_command", required=True)
    cmp_p = hyp_sub.add_parser(
        "compare", help="compare two pattern anchors (§11.5 independence)"
    )
    cmp_p.add_argument("--data-dir", help="persistent Synmory data directory")
    cmp_p.add_argument("--a", required=True, help="pattern anchor record id")
    cmp_p.add_argument("--b", required=True, help="second pattern anchor record id")
    prop_p = hyp_sub.add_parser(
        "propose", help="retain a hypothesis from corroborating evidence"
    )
    prop_p.add_argument("--data-dir", help="persistent Synmory data directory")
    prop_p.add_argument("--statement", required=True, help="hypothesis statement")
    prop_p.add_argument(
        "--evidence", required=True, help="comma-separated evidence record ids"
    )
    prop_p.add_argument(
        "--conditions", help="comma-separated conditions under which it holds"
    )
    prop_p.add_argument("--expected-outcome")
    prop_p.add_argument("--agent-id", default="agent:cli")

    capability = sub.add_parser(
        "capability", help="capability calibration (self-model + Brier)"
    )
    cap_sub = capability.add_subparsers(dest="capability_command", required=True)
    sum_p = cap_sub.add_parser(
        "summary", help="unified capability + calibration summary for one actor"
    )
    sum_p.add_argument("--data-dir", help="persistent Synmory data directory")
    sum_p.add_argument(
        "--actor-id", required=True, help="agent or human actor id"
    )
    sum_p.add_argument("--model", default=None, help="restrict to one model")
    cal_p = cap_sub.add_parser(
        "report", help="raw calibration report (all actors)"
    )
    cal_p.add_argument("--data-dir", help="persistent Synmory data directory")

    artifact = sub.add_parser(
        "artifact", help="multimodal blob store and artifact registration"
    )
    art_sub = artifact.add_subparsers(dest="artifact_command", required=True)
    art_reg_p = art_sub.add_parser(
        "register", help="store a file as a blob and retain an artifact record"
    )
    art_reg_p.add_argument("--data-dir", help="persistent Synmory data directory")
    art_reg_p.add_argument("--file", required=True, help="file to ingest")
    art_reg_p.add_argument("--mime", default=None, help="override mime type")
    art_reg_p.add_argument("--confidence", type=float, default=0.5)
    art_reg_p.add_argument("--namespace", default="shared")
    art_reg_p.add_argument("--agent-id", default="agent:cli")
    art_ver_p = art_sub.add_parser(
        "verify", help="verify a blob's sha256 identity"
    )
    art_ver_p.add_argument("--data-dir", help="persistent Synmory data directory")
    art_ver_p.add_argument("--sha256", required=True, help="blob digest")
    art_rep_p = art_sub.add_parser(
        "report", help="blob store report with orphan detection"
    )
    art_rep_p.add_argument("--data-dir", help="persistent Synmory data directory")

    view = sub.add_parser(
        "view", help="multi-section mental-model views and freshness"
    )
    view_sub = view.add_subparsers(dest="view_command", required=True)
    vsec_p = view_sub.add_parser(
        "sections",
        help="synthesize a multi-section view (JSON sections on --sections)",
    )
    vsec_p.add_argument("--data-dir", help="persistent Synmory data directory")
    vsec_p.add_argument("--question", required=True, help="recurring question")
    vsec_p.add_argument(
        "--sections",
        required=True,
        help='JSON list, e.g. [{"title":"t","summary":"s","inputs":"id1,id2"}]',
    )
    vsec_p.add_argument("--scope")
    vsec_p.add_argument("--namespace", default="shared")
    vsec_p.add_argument("--agent-id", default="agent:cli")
    vfresh_p = view_sub.add_parser(
        "freshness", help="staleness + re-derivation report for a view"
    )
    vfresh_p.add_argument("--data-dir", help="persistent Synmory data directory")
    vfresh_p.add_argument("--id", required=True, help="view record id")

    collective = sub.add_parser(
        "collective", help="cross-agent learning (detect patterns, propose lessons)"
    )
    col_sub = collective.add_subparsers(dest="collective_command", required=True)
    det_p = col_sub.add_parser(
        "detect",
        help="cross-agent common-problem detection with the §11.5 independence check",
    )
    det_p.add_argument("--data-dir", help="persistent Synmory data directory")
    det_p.add_argument("--min-agents", type=int, default=2)
    det_p.add_argument("--threshold", type=float, default=0.5)
    det_p.add_argument("--limit", type=int, default=50)
    les_p = col_sub.add_parser(
        "lesson",
        help="propose a generalized lesson as a review record (never auto-applied)",
    )
    les_p.add_argument("--data-dir", help="persistent Synmory data directory")
    les_p.add_argument("--statement", required=True, help="the generalized lesson")
    les_p.add_argument(
        "--evidence", required=True, help="comma-separated evidence record ids"
    )
    les_p.add_argument(
        "--conditions", help="comma-separated conditions under which it holds"
    )
    les_p.add_argument("--expected-outcome")
    les_p.add_argument("--agent-id", default="agent:cli")

    schema = sub.add_parser("schema", help="schema utilities")
    schema_sub = schema.add_subparsers(dest="action", required=True)
    export = schema_sub.add_parser(
        "export", help="write the published JSON Schema (envelope or payload)"
    )
    export.add_argument(
        "--payload",
        choices=[*sorted(RECORD_TYPES), "all"],
        default=None,
        help="export a per-type payload schema (or all of them) instead of "
        "the shared envelope",
    )
    export.add_argument(
        "--out",
        default=str(Path("schemas") / f"record-envelope-{SCHEMA_VERSION}.json"),
    )

    backup = sub.add_parser("backup", help="online backup, verify, and restore (CM-32)")
    backup_sub = backup.add_subparsers(dest="action", required=True)
    create = backup_sub.add_parser("create", help="snapshot the data root")
    create.add_argument("--data-dir", help="persistent Synmory data directory")
    create.add_argument(
        "--dest",
        required=True,
        help="backup root directory (must live outside the data root)",
    )
    verify = backup_sub.add_parser("verify", help="verify a backup directory")
    verify.add_argument("--backup", required=True, help="backup directory to verify")
    restore = backup_sub.add_parser(
        "restore", help="restore a verified backup into a data root"
    )
    restore.add_argument("--backup", required=True, help="backup directory")
    restore.add_argument("--target", required=True, help="target data root")
    restore.add_argument(
        "--overwrite",
        action="store_true",
        help="replace a non-empty target root (never silent)",
    )

    portable = sub.add_parser(
        "portable",
        help="portable export/import with blobs (P7-2)",
    )
    portable_sub = portable.add_subparsers(dest="portable_action", required=True)
    pexp = portable_sub.add_parser(
        "export", help="snapshot the data root into a verified portable bundle"
    )
    pexp.add_argument("--data-dir", help="persistent Synmory data directory")
    pexp.add_argument(
        "--bundle",
        required=True,
        help="bundle directory (must live outside the data root)",
    )
    pver = portable_sub.add_parser("verify", help="verify a portable bundle")
    pver.add_argument("--bundle", required=True, help="bundle directory")
    pimp = portable_sub.add_parser(
        "import", help="import a verified bundle into a data root"
    )
    pimp.add_argument("--bundle", required=True, help="bundle directory")
    pimp.add_argument("--target", required=True, help="target data root")
    pimp.add_argument(
        "--overwrite",
        action="store_true",
        help="replace a non-empty target root (never silent)",
    )

    lifecycle = sub.add_parser(
        "lifecycle",
        help="lifecycle transitions, retention, and deletion (P3-5, CM-24)",
    )
    lifecycle_sub = lifecycle.add_subparsers(dest="action", required=True)
    trans = lifecycle_sub.add_parser(
        "transition", help="move a record through the lifecycle states"
    )
    trans.add_argument("--data-dir", help="persistent Synmory data directory")
    trans.add_argument("--id", required=True, help="record id")
    trans.add_argument("--to", required=True, help="target lifecycle state")
    trans.add_argument("--reason", default=None, help="reason recorded in the event")
    trans.add_argument("--human-id", default="human:owner")
    delete = lifecycle_sub.add_parser(
        "delete", help="human deletion request (tombstone + erasure, CM-24)"
    )
    delete.add_argument("--data-dir", help="persistent Synmory data directory")
    delete.add_argument("--id", required=True, help="record id")
    delete.add_argument("--reason", required=True, help="owner-supplied reason")
    delete.add_argument(
        "--erasure-level",
        type=int,
        default=1,
        choices=[0, 1, 2],
        help="0 tombstone only, 1 content erasure, 2 history erasure (default 1)",
    )
    delete.add_argument("--human-id", default="human:owner")
    enforce = lifecycle_sub.add_parser(
        "enforce", help="tombstone every record whose retention expiry has passed"
    )
    enforce.add_argument("--data-dir", help="persistent Synmory data directory")
    enforce.add_argument(
        "--now", default=None, help="override the current timestamp (RFC 3339)"
    )
    deletions = lifecycle_sub.add_parser(
        "deletions", help="report the deletion ledger and pending erasures"
    )
    deletions.add_argument("--data-dir", help="persistent Synmory data directory")

    return parser


_DISPATCH = {
    "init": cmd_init,
    "install-engine": cmd_install_engine,
    "install-supervisor": cmd_install_supervisor,
    "install-agent": cmd_install_agent,
    "unregister": cmd_unregister,
    "status": cmd_status,
    "doctor": cmd_doctor,
    "recall": cmd_recall,
    "retain": cmd_retain,
    "hook": cmd_hook,
    "admin": cmd_admin,
    "serve": cmd_serve,
    "start": cmd_start,
    "stop": cmd_stop,
    "dual-watchdog": cmd_dual_watchdog,
    "host": cmd_host,
    "demo": cmd_demo,
    "confirm": cmd_confirm,
    "bench": cmd_bench,
    "remote": cmd_remote,
    "outbox": cmd_outbox,
    "agent-bootstrap": cmd_agent_bootstrap,
    "adapter": cmd_adapter,
    "a2a": cmd_a2a,
    "providers": cmd_providers,
    "causal": cmd_causal,
    "meta": cmd_meta,
    "hypothesis": cmd_hypothesis,
    "capability": cmd_capability,
    "artifact": cmd_artifact,
    "view": cmd_view,
    "collective": cmd_collective,
    "schema": cmd_schema_export,
    "backup": cmd_backup,
    "portable": cmd_portable,
    "lifecycle": cmd_lifecycle,
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = _DISPATCH.get(args.command)
    if handler is None:
        parser.error(f"unknown command {args.command}")
    try:
        return handler(args)
    except SynmoryError as exc:
        print(json.dumps(exc.to_dict(), indent=2), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
