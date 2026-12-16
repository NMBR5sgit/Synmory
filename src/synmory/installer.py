"""Explicit client installation for ``synmory install-agent``.

The adapter package only describes a client fragment; this module is the
installer that applies it, and only when the owner runs ``install-agent``.
Every change is idempotent, preserves unrelated client settings, and backs up
a file before changing it. Nothing here pins a machine path: skill
destinations are resolved from the running user's home or from the client's
own XDG variables, and the MCP entry is the portable launcher form.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any

SKILL_NAME = "synmory"

# Frameworks whose MCP entry this installer merges itself (verified V2 schema).
MCP_APPLY_FRAMEWORKS = ("opencode",)

# Per-framework user-level skills directory, relative to the home directory
# (opencode is resolved separately because it honours XDG_CONFIG_HOME).
# `~/.agents/skills` is the open-standard location read by Codex and others.
_HOME_SKILL_DIRS = {
    "claude": (".claude", "skills"),
    "gemini": (".gemini", "skills"),
    "cursor": (".cursor", "skills"),
    "codex": (".agents", "skills"),
}

SKILL_FRAMEWORKS = ("opencode", *_HOME_SKILL_DIRS)
APPLY_FRAMEWORKS = SKILL_FRAMEWORKS  # frameworks install-agent changes by default


def bundled_skill() -> bytes:
    """The Synmory SKILL.md shipped inside the package (package data)."""
    return (
        resources.files("synmory")
        .joinpath("skills", SKILL_NAME, "SKILL.md")
        .read_bytes()
    )


def opencode_config_dir() -> Path:
    """OpenCode's global config directory: ``$XDG_CONFIG_HOME/opencode``,
    defaulting to ``~/.config/opencode`` on every platform."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "opencode"


def skills_dir_for(framework: str, config_dir: Path | None = None) -> Path | None:
    """The user-level skills directory for ``framework``, or ``None`` when
    the framework has no verified skills location."""
    if framework == "opencode":
        return (Path(config_dir) if config_dir else opencode_config_dir()) / "skills"
    parts = _HOME_SKILL_DIRS.get(framework)
    return Path.home().joinpath(*parts) if parts else None


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".synmory-tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def install_skill(skills_dir: Path) -> dict[str, Any]:
    """Install SKILL.md to ``<skills_dir>/synmory/SKILL.md``. Unchanged
    content is left alone; differing content is backed up, then replaced."""
    target = skills_dir / SKILL_NAME / "SKILL.md"
    content = bundled_skill()
    report: dict[str, Any] = {"path": str(target)}
    if target.exists():
        if target.read_bytes() == content:
            report["action"] = "unchanged"
            return report
        backup = target.with_name(f"SKILL.md.synmory-backup-{_stamp()}")
        backup.write_bytes(target.read_bytes())
        report["backup"] = str(backup)
        report["action"] = "updated"
    else:
        report["action"] = "created"
    _atomic_write(target, content)
    return report


def merge_opencode_config(config_dir: Path, fragment: dict[str, Any]) -> dict[str, Any]:
    """Merge ``mcp.servers.synmory`` (OpenCode V2 shape) into opencode.json.

    Every other key is preserved. Keys the owner added to an existing
    ``synmory`` entry (``timeout``, ``codemode`` ...) are kept; the
    Synmory-owned fields are refreshed, the deprecated V1 ``enabled`` field
    is dropped, and a legacy V1 ``mcp.synmory`` entry is removed. A JSONC
    file is never rewritten, because rewriting would drop its comments.
    """
    json_path = config_dir / "opencode.json"
    jsonc_path = config_dir / "opencode.jsonc"
    report: dict[str, Any] = {"path": str(json_path)}
    if not json_path.exists() and jsonc_path.exists():
        report.update(
            path=str(jsonc_path),
            action="manual",
            reason="opencode.jsonc is not rewritten (comments would be lost); "
            "merge client_hint.merge into it by hand",
        )
        return report

    if json_path.exists():
        original = json_path.read_bytes()
        try:
            doc = json.loads(original.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            report.update(action="manual", reason=f"opencode.json does not parse: {exc}")
            return report
        if not isinstance(doc, dict):
            report.update(action="manual", reason="opencode.json is not a JSON object")
            return report
    else:
        original = None
        doc = {"$schema": "https://opencode.ai/config.json"}

    mcp = doc.get("mcp")
    if mcp is None:
        mcp = doc["mcp"] = {}
    if not isinstance(mcp, dict) or not isinstance(mcp.get("servers", {}), dict):
        report.update(action="manual", reason="opencode.json mcp/mcp.servers is not an object")
        return report
    servers = mcp.setdefault("servers", {})
    entry = servers.get(SKILL_NAME)
    entry = dict(entry) if isinstance(entry, dict) else {}
    entry.pop("enabled", None)
    # Replace Synmory-owned fields wholesale so a stale pinned
    # environment (old data dir / interpreter) cannot linger.
    entry.pop("environment", None)
    entry.pop("cwd", None)
    entry.update(fragment)
    servers[SKILL_NAME] = entry
    if SKILL_NAME in mcp:
        del mcp[SKILL_NAME]
        report["removed_legacy_entry"] = "mcp.synmory"

    rendered = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if original is not None:
        if json.loads(original.decode("utf-8-sig")) == doc:
            report["action"] = "unchanged"
            return report
        backup = json_path.with_name(f"opencode.json.synmory-backup-{_stamp()}")
        backup.write_bytes(original)
        report["backup"] = str(backup)
        report["action"] = "updated"
    else:
        report["action"] = "created"
    _atomic_write(json_path, rendered)
    return report


def apply_agent(
    framework: str,
    descriptor: dict[str, Any],
    *,
    config_dir: Path | None = None,
    skills_dir: Path | None = None,
) -> dict[str, Any]:
    """Apply what this installer can for ``framework`` and report it.

    OpenCode: MCP entry plus skill. Other skill-capable frameworks: skill
    only; their MCP entry stays the descriptor's ``client_hint`` for the
    owner or the host's own plugin to apply.
    """
    report: dict[str, Any] = {"applied": True, "framework": framework}
    if framework in MCP_APPLY_FRAMEWORKS:
        cfg = Path(config_dir) if config_dir else opencode_config_dir()
        fragment = descriptor["client_hint"]["merge"]["mcp"]["servers"][SKILL_NAME]
        report["config"] = merge_opencode_config(cfg, fragment)
    else:
        report["config"] = {
            "action": "manual",
            "reason": "apply client_hint for this host (see docs/install.md)",
        }
    target = Path(skills_dir) if skills_dir else skills_dir_for(framework, config_dir)
    if target is None:
        report["skill"] = {
            "action": "unsupported",
            "reason": "no verified user-level skills directory for this host; "
            "use --skills-dir or the host's plugin package",
        }
    else:
        report["skill"] = install_skill(target)
    report["next"] = "restart the host, then call memory_status in a session"
    return report
