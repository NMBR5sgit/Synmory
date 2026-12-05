"""Phase 5 (P5-1, §20): the Synmory adapter contract.

A versioned, self-describing contract for connecting an agent framework to
the Synmory MCP server. The descriptor is data, not an action: it carries the
exact server command plus a client-specific config fragment, so an installer
or a human applies the fragment for the client actually present. This module
never edits a client's config behind its back.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ADAPTER_SCHEMA_VERSION = "synmory.adapter.v1"

ADAPTER_FRAMEWORKS = (
    "opencode",
    "hermes",
    "claude",
    "codex",
    "kiro",
    "cursor",
    "gemini",
    "windsurf",
    "cline",
    "zed",
    "generic",
)

CLIENT_CONFIG_PATHS = {
    "opencode": "~/.config/opencode/opencode.json",
    "hermes": "~/AppData/Local/hermes/config.yaml",
    "claude": "~/.claude.json",
    "codex": "~/.codex/config.toml",
    "kiro": "~/.kiro/settings/mcp.json",
    "cursor": "~/.cursor/mcp.json",
    "gemini": "~/.gemini/settings.json",
    "windsurf": (
        "~/.config/devin/mcp_config.json (Windows: "
        r"%APPDATA%\devin\mcp_config.json; legacy: "
        "~/.codeium/windsurf/mcp_config.json)"
    ),
    "cline": "~/.cline/data/settings/cline_mcp_settings.json",
    "zed": (
        "~/.config/zed/settings.json (Windows: "
        r"%APPDATA%\Zed\settings.json)"
    ),
    "generic": "client-specific",
}

_ENV_KEYS = (
    "SYNMORY_DATA_DIR",
    "SYNMORY_AGENT_ID",
    "SYNMORY_AGENT_FRAMEWORK",
    "SYNMORY_NAMESPACES",
)


def build_descriptor(
    framework: str, root: Path, *, agent_id: str, namespaces: str
) -> dict[str, Any]:
    """Build one adapter descriptor plus a ready-to-apply client hint.

    ``framework`` selects the client config format. ``root`` is the
    persistent Synmory data directory. ``agent_id`` and ``namespaces`` are
    carried in the environment so the server starts with the right identity
    and visibility scope.
    """
    if framework not in ADAPTER_FRAMEWORKS:
        raise ValueError(f"unknown adapter framework {framework!r}")
    root = Path(root)
    if not root.is_absolute():
        raise ValueError("root must be an absolute path")
    install = Path(__file__).resolve().parents[3]
    command = [
        str(Path(sys.executable)),
        "-m",
        "synmory",
        "serve",
        "--data-dir",
        str(root),
    ]
    environment = {
        "SYNMORY_DATA_DIR": str(root),
        "SYNMORY_AGENT_ID": agent_id,
        "SYNMORY_AGENT_FRAMEWORK": framework,
        "SYNMORY_NAMESPACES": namespaces,
    }
    descriptor: dict[str, Any] = {
        "schema": ADAPTER_SCHEMA_VERSION,
        "client": framework,
        "server": {
            "name": "synmory",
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
        descriptor["opencode"] = {"mcp": {"synmory": fragment}}
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["opencode"],
            "merge": {"mcp": {"synmory": fragment}},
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
            "merge": {"mcpServers": {"synmory": fragment}},
        }
    elif framework == "cursor":
        fragment = {
            "command": command[0],
            "args": command[1:],
            "env": environment,
        }
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["cursor"],
            "merge": {"mcpServers": {"synmory": fragment}},
        }
    elif framework == "gemini":
        # Gemini CLI reads mcpServers from settings.json (or `gemini mcp
        # add -s user`). Server names must not contain underscores; the
        # built-in name "synmory" complies. timeout is in milliseconds.
        fragment = {
            "command": command[0],
            "args": command[1:],
            "env": environment,
            "cwd": str(install),
            "timeout": 60000,
        }
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["gemini"],
            "merge": {"mcpServers": {"synmory": fragment}},
        }
    elif framework == "windsurf":
        # Windsurf (Devin Desktop since 2026-06): mcpServers in
        # mcp_config.json; the same fragment works on the legacy
        # ~/.codeium/windsurf/mcp_config.json, which newer builds import.
        fragment = {
            "command": command[0],
            "args": command[1:],
            "env": environment,
        }
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["windsurf"],
            "merge": {"mcpServers": {"synmory": fragment}},
        }
    elif framework == "cline":
        # Cline: mcpServers in cline_mcp_settings.json (same shape as
        # Kiro, including the disabled/autoApprove fields).
        fragment = {
            "command": command[0],
            "args": command[1:],
            "env": environment,
            "disabled": False,
            "autoApprove": [],
        }
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["cline"],
            "merge": {"mcpServers": {"synmory": fragment}},
        }
    elif framework == "zed":
        # Zed: MCP servers are "context servers" under context_servers in
        # settings.json (NOT mcpServers).
        fragment = {
            "command": command[0],
            "args": command[1:],
            "env": environment,
        }
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["zed"],
            "merge": {"context_servers": {"synmory": fragment}},
        }
    elif framework == "codex":
        env_toml = ", ".join(
            f"{key} = '{value}'" for key, value in environment.items()
        )
        args_toml = ", ".join(f"'{arg}'" for arg in command[1:])
        descriptor["client_hint"] = {
            "config_path": CLIENT_CONFIG_PATHS["codex"],
            "toml": (
                "[mcp_servers.synmory]\n"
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
                f"claude mcp add synmory -s user {env_flags} -- "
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
                f"hermes mcp add synmory --command \"{command[0]}\" "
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


def validate_descriptor(doc: dict[str, Any]) -> list[str]:
    """Structurally validate a descriptor. Returns a list of problems
    (empty = valid). Checks the shared contract and, for TOML/JSON hints,
    that the client fragment actually parses and points at the Synmory
    server. Never mutates the document."""
    problems: list[str] = []
    if not isinstance(doc, dict):
        return ["descriptor must be a JSON object"]
    if doc.get("schema") != ADAPTER_SCHEMA_VERSION:
        problems.append(
            f"schema is {doc.get('schema')!r}, expected {ADAPTER_SCHEMA_VERSION!r}"
        )
    client = doc.get("client")
    if client not in ADAPTER_FRAMEWORKS:
        problems.append(f"client {client!r} is not a known framework")
    server = doc.get("server") or {}
    if server.get("transport") != "stdio":
        problems.append("server.transport must be 'stdio'")
    command = server.get("command") or []
    if len(command) < 5 or command[1:4] != ["-m", "synmory", "serve"]:
        problems.append(
            "server.command must be [python, -m, synmory, serve, --data-dir, <root>]"
        )
    env = server.get("environment") or {}
    for key in _ENV_KEYS:
        if key not in env:
            problems.append(f"server.environment missing {key}")
    if "SYNMORY_DATA_DIR" in env and not Path(env["SYNMORY_DATA_DIR"]).is_absolute():
        problems.append("SYNMORY_DATA_DIR must be an absolute path")
    if "SYNMORY_AGENT_ID" in env and not str(env["SYNMORY_AGENT_ID"]).strip():
        problems.append("SYNMORY_AGENT_ID must be non-empty")

    hint = doc.get("client_hint") or {}
    if not hint:
        problems.append("client_hint is missing")
    elif "toml" in hint:
        import tomllib

        try:
            parsed = tomllib.loads(hint["toml"])
        except tomllib.TOMLDecodeError as exc:
            problems.append(f"client_hint.toml does not parse: {exc}")
        else:
            servers = parsed.get("mcp_servers") or {}
            if "synmory" not in servers:
                problems.append("client_hint.toml lacks mcp_servers.synmory")
    elif "merge" in hint:
        if not isinstance(hint["merge"], dict) or not hint["merge"]:
            problems.append("client_hint.merge must be a non-empty object")
    elif "command" in hint:
        cmd = str(hint["command"])
        if "synmory" not in cmd or "serve" not in cmd:
            problems.append("client_hint.command does not reference synmory serve")
    elif "stdio" in hint:
        stdio = hint["stdio"]
        if not isinstance(stdio, dict) or not stdio.get("command"):
            problems.append("client_hint.stdio.command is missing")
    else:
        problems.append("client_hint has no recognized fragment")
    return problems
