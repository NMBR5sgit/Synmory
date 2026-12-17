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
# Frameworks install-agent reports on by default. Hermes joins because its
# hook config has a verified merge target (see apply_hooks); kiro/copilot/
# devin join so their descriptor carries the ready-made hook fragment even
# though the installer cannot place it itself.
APPLY_FRAMEWORKS = (
    *SKILL_FRAMEWORKS,
    "hermes",
    "kiro",
    "copilot",
    "windsurf",  # Devin Desktop; loads the devin hook fragment
)

# --- automatic memory hooks (Phase 4b) -------------------------------------
#
# Every hook fragment ships inside the package (package data), so the
# installer never needs the repo checkout. The fragments are the single
# source of truth for what gets wired; tests guard them against drift with
# the repo copies under hooks/ and the plugin packages.

_HOOK_FRAGMENT_FILES = {
    "claude": "claude-hooks.json",
    "codex": "codex-hooks.json",
    "cursor": "cursor-hooks.json",
    "gemini": "gemini-hooks.json",
    "kiro": "kiro-hooks.json",
    "copilot": "copilot-hooks.json",
    "devin": "devin-hooks.json",
}
HERMES_FRAGMENT_FILE = "hermes-config.fragment.yaml"

# Verified hook-config destinations, relative to the home directory.
_HOOK_CONFIG_PATHS = {
    "claude": (".claude", "settings.json"),  # hooks live under the "hooks" key
    "codex": (".codex", "hooks.json"),
    "cursor": (".cursor", "hooks.json"),
}

# Hosts whose hooks ship inside their own plugin/extension package: nothing
# for the installer to wire.
_BUNDLED_HOOK_HOSTS = ("gemini",)

# The OpenCode plugin directory shipped as package data (under data_home()).
OPENCODE_PLUGIN_RELPATH = ("synmory", "opencode-plugin")
_OPENCODE_PLUGIN_FILES = ("index.ts", "package.json", "README.md")


def bundled_skill() -> bytes:
    """The Synmory SKILL.md shipped inside the package (package data)."""
    return (
        resources.files("synmory")
        .joinpath("skills", SKILL_NAME, "SKILL.md")
        .read_bytes()
    )


def _bundled_bytes(*parts: str) -> bytes:
    return resources.files("synmory").joinpath(*parts).read_bytes()


def bundled_hook_fragment(host: str) -> dict[str, Any] | None:
    """Parsed JSON hook fragment for ``host``, or ``None`` when it has none."""
    name = _HOOK_FRAGMENT_FILES.get(host)
    if name is None:
        return None
    return json.loads(_bundled_bytes("hooks", name).decode("utf-8"))


def hermes_fragment_text() -> str:
    """The Hermes YAML fragment shipped inside the package."""
    return _bundled_bytes("hooks", HERMES_FRAGMENT_FILE).decode("utf-8")


def data_home() -> Path:
    """Per-user data directory: ``$XDG_DATA_HOME``, else ``~/.local/share``."""
    xdg = os.environ.get("XDG_DATA_HOME")
    return Path(xdg) if xdg else Path.home() / ".local" / "share"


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
    # Microseconds: one apply can back up the same file twice (e.g. the MCP
    # entry and the plugin registration in opencode.json); a second-granular
    # stamp would let the second backup clobber the first.
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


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


def _entry_commands(entry: Any) -> list[str]:
    """Every ``command`` string inside one hook entry (either nesting shape)."""
    out: list[str] = []
    if isinstance(entry, dict):
        command = entry.get("command")
        if isinstance(command, str):
            out.append(command)
        inner = entry.get("hooks")
        if isinstance(inner, list):
            for sub in inner:
                out.extend(_entry_commands(sub))
    return out


def _is_synmory_entry(entry: Any) -> bool:
    return any("synmory hook" in command for command in _entry_commands(entry))


def merge_hooks_json(
    path: Path, hooks: dict[str, Any], *, defaults: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Merge Synmory hook entries into a JSON hook config at ``path``.

    Entries per event are replaced wholesale (Synmory-owned ones are
    recognised by their ``synmory hook`` command), so a re-install refreshes
    the fragments without duplicating them. Every unrelated key and hook is
    preserved; the file is backed up before a change and written atomically.
    """
    report: dict[str, Any] = {"path": str(path)}
    if path.exists():
        original = path.read_bytes()
        try:
            doc = json.loads(original.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            report.update(action="manual", reason=f"{path.name} does not parse: {exc}")
            return report
        if not isinstance(doc, dict):
            report.update(action="manual", reason=f"{path.name} is not a JSON object")
            return report
    else:
        original = None
        doc = {}
    for key, value in (defaults or {}).items():
        doc.setdefault(key, value)
    table = doc.get("hooks")
    if table is None:
        table = doc["hooks"] = {}
    if not isinstance(table, dict):
        report.update(action="manual", reason=f"{path.name} hooks is not an object")
        return report
    for event, entries in hooks.items():
        current = table.get(event)
        current = current if isinstance(current, list) else []
        kept = [entry for entry in current if not _is_synmory_entry(entry)]
        table[event] = kept + [dict(entry) for entry in entries]
    rendered = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if original is not None:
        if json.loads(original.decode("utf-8-sig")) == doc:
            report["action"] = "unchanged"
            return report
        backup = path.with_name(f"{path.name}.synmory-backup-{_stamp()}")
        backup.write_bytes(original)
        report["backup"] = str(backup)
        report["action"] = "updated"
    else:
        report["action"] = "created"
    _atomic_write(path, rendered)
    return report


def hermes_config_path() -> Path:
    """Hermes' user config: ``~/.hermes/config.yaml`` (Windows: %LOCALAPPDATA%)."""
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "hermes" / "config.yaml"
    return Path.home() / ".hermes" / "config.yaml"


def _hermes_entry_lines() -> list[str]:
    """The fragment's ``pre_llm_call`` entry lines at canonical indent."""
    lines: list[str] = []
    inside = False
    for line in hermes_fragment_text().splitlines():
        stripped = line.strip()
        if not inside:
            if stripped == "pre_llm_call:":
                inside = True
            continue
        if not stripped:
            continue
        if line.startswith("    "):  # 4-space indent: part of the entry
            lines.append(line)
        else:
            break
    if not lines:
        raise ValueError("hermes fragment carries no pre_llm_call entry")
    return lines


def append_hermes_pre_llm_call(path: Path | None = None) -> dict[str, Any]:
    """Append the Synmory ``pre_llm_call`` entry to Hermes' config.yaml.

    Text-preserving by design (comments and ordering survive): the entry is
    inserted at the end of an existing ``pre_llm_call`` list, after a fresh
    ``pre_llm_call:`` under an existing ``hooks:``, or as a whole new block.
    An existing Synmory entry makes the call a no-op.
    """
    target = Path(path) if path else hermes_config_path()
    report: dict[str, Any] = {"path": str(target)}
    text = target.read_text(encoding="utf-8") if target.exists() else ""
    if "synmory hook --host hermes" in text:
        report["action"] = "unchanged"
        return report
    entry = _hermes_entry_lines()

    def indent_of(line: str) -> int:
        return len(line) - len(line.lstrip(" "))

    lines = text.splitlines()
    hooks_idx = next(
        (i for i, line in enumerate(lines) if line.rstrip() == "hooks:"), None
    )
    if hooks_idx is None:
        # No hooks block at all: append one.
        block = ["hooks:", "  pre_llm_call:"] + entry
        new_text = text.rstrip("\n")
        new_text = (new_text + "\n\n" if new_text else "") + "\n".join(block) + "\n"
    else:
        pre_idx = None
        pre_indent = 0
        for j in range(hooks_idx + 1, len(lines)):
            line = lines[j]
            if not line.strip():
                continue
            ind = indent_of(line)
            if ind == 0:
                break  # the hooks block ended
            stripped = line.strip()
            if stripped == "pre_llm_call:" or stripped.startswith("pre_llm_call:"):
                if stripped != "pre_llm_call:":
                    report.update(
                        action="manual",
                        reason="pre_llm_call is not a plain list; merge by hand",
                    )
                    return report
                pre_idx = j
                pre_indent = ind
                break
        if pre_idx is None:
            # hooks: exists without pre_llm_call: add the key right after it.
            insert_at = hooks_idx + 1
            new_lines = lines[:insert_at] + ["  pre_llm_call:"] + entry + lines[insert_at:]
        else:
            # End of the pre_llm_call block: last line deeper than the key.
            insert_at = pre_idx + 1
            for j in range(pre_idx + 1, len(lines)):
                line = lines[j]
                if line.strip() and indent_of(line) <= pre_indent:
                    break
                if line.strip():
                    insert_at = j + 1
            # Re-indent the fragment entry to the target's nesting.
            base = pre_indent + 2
            reindented = [" " * base + line[4:] if line.startswith("    ") else line
                           for line in entry]
            new_lines = lines[:insert_at] + reindented + lines[insert_at:]
        new_text = "\n".join(new_lines)
        if text.endswith("\n"):
            new_text += "\n"
    if target.exists():
        if new_text == text:
            report["action"] = "unchanged"
            return report
        backup = target.with_name(f"{target.name}.synmory-backup-{_stamp()}")
        backup.write_bytes(text.encode("utf-8"))
        report["backup"] = str(backup)
        report["action"] = "updated"
    else:
        report["action"] = "created"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".synmory-tmp")
    tmp.write_text(new_text, encoding="utf-8")
    os.replace(tmp, target)
    return report


def _is_synmory_plugin_entry(entry: Any) -> bool:
    """True for a ``plugins`` array entry that points at a Synmory plugin."""
    if isinstance(entry, str):
        spec = entry
    elif isinstance(entry, dict) and isinstance(entry.get("package"), str):
        spec = entry["package"]
    else:
        return False
    normalized = spec.replace("\\", "/").rstrip("/")
    if normalized.startswith("file://"):
        normalized = normalized[len("file://") :]
    tail = "/".join(normalized.split("/")[-2:])
    return tail in ("plugins/opencode", "synmory/opencode-plugin", "opencode-plugin")


def merge_opencode_plugins(
    config_dir: Path,
    package_uri: str,
    options: dict[str, Any],
    *,
    backup: bool = True,
) -> dict[str, Any]:
    """Register the Synmory OpenCode plugin in opencode.json's ``plugins``.

    A previously registered Synmory entry (repo checkout path or an older
    install) is replaced so the installed copy is the one that loads; every
    unrelated plugin entry is preserved. JSONC is never rewritten.
    """
    json_path = config_dir / "opencode.json"
    jsonc_path = config_dir / "opencode.jsonc"
    report: dict[str, Any] = {"path": str(json_path)}
    if not json_path.exists() and jsonc_path.exists():
        report.update(
            action="manual",
            reason="opencode.jsonc is not rewritten (comments would be lost); "
            "add the plugins entry by hand",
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
    plugins = doc.get("plugins")
    if plugins is None:
        plugins = doc["plugins"] = []
    if not isinstance(plugins, list):
        report.update(action="manual", reason="opencode.json plugins is not a list")
        return report
    kept = [entry for entry in plugins if not _is_synmory_plugin_entry(entry)]
    doc["plugins"] = kept + [{"package": package_uri, "options": dict(options)}]
    rendered = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if original is not None:
        if json.loads(original.decode("utf-8-sig")) == doc:
            report["action"] = "unchanged"
            return report
        if backup:
            backup_path = json_path.with_name(
                f"opencode.json.synmory-backup-{_stamp()}"
            )
            backup_path.write_bytes(original)
            report["backup"] = str(backup_path)
        report["action"] = "updated"
    else:
        report["action"] = "created"
    _atomic_write(json_path, rendered)
    return report


def install_opencode_plugin(
    config_dir: Path, retain_interval_minutes: int = 30, *, backup: bool = True
) -> dict[str, Any]:
    """Install the bundled automatic-memory plugin for OpenCode.

    The plugin files are copied to ``$XDG_DATA_HOME/synmory/opencode-plugin``
    (default ``~/.local/share/...``) — outside OpenCode's auto-discovery
    directories, so only the explicit registration below loads it — and the
    ``plugins`` array entry is refreshed with the retain interval option.
    """
    dest = data_home().joinpath(*OPENCODE_PLUGIN_RELPATH)
    report: dict[str, Any] = {"path": str(dest)}
    files: dict[str, str] = {}
    root = resources.files("synmory").joinpath("opencode_plugin")
    for name in _OPENCODE_PLUGIN_FILES:
        content = root.joinpath(name).read_bytes()
        target = dest / name
        existed = target.exists()
        if existed and target.read_bytes() == content:
            files[name] = "unchanged"
            continue
        if existed:
            backup = target.with_name(f"{name}.synmory-backup-{_stamp()}")
            backup.write_bytes(target.read_bytes())
        _atomic_write(target, content)
        files[name] = "updated" if existed else "created"
    report["files"] = files
    report["config"] = merge_opencode_plugins(
        config_dir,
        dest.as_uri(),
        {"retainIntervalMinutes": retain_interval_minutes},
        backup=backup,
    )
    return report


def apply_hooks(framework: str) -> dict[str, Any]:
    """Wire automatic-memory hooks for ``framework`` where verified.

    Returns a report; ``manual`` reports carry the ready-made fragment so
    ``install-agent --write`` hands it to the owner verbatim.
    """
    if framework in MCP_APPLY_FRAMEWORKS:
        return {
            "action": "not-applicable",
            "reason": "opencode uses the plugin (install_opencode_plugin), not hooks",
        }
    if framework in _BUNDLED_HOOK_HOSTS:
        return {
            "action": "bundled",
            "reason": "hooks ship inside the host's plugin/extension package",
        }
    if framework == "hermes":
        return append_hermes_pre_llm_call()
    # Devin Desktop is Windsurf renamed (2026-06): both load the same hooks
    # config, served by the devin fragment.
    fragment_host = "devin" if framework == "windsurf" else framework
    parts = _HOOK_CONFIG_PATHS.get(framework)
    fragment = bundled_hook_fragment(fragment_host)
    if parts is not None and fragment is not None:
        target = Path.home().joinpath(*parts)
        defaults = {
            key: value
            for key, value in fragment.items()
            if key not in ("hooks", "description")
        }
        report = merge_hooks_json(
            target, fragment.get("hooks", {}), defaults=defaults or None
        )
        report["trust"] = (
            "run the host's hooks review (e.g. /hooks in Codex) and trust the "
            "Synmory entries" if framework == "codex" else None
        )
        return report
    if fragment is not None:
        return {
            "action": "manual",
            "reason": "no verified hook-config destination for this host; place "
            "the fragment where the client loads agent hooks",
            "fragment": fragment,
        }
    return {"action": "unsupported", "reason": "no hook fragment for this host"}


def apply_agent(
    framework: str,
    descriptor: dict[str, Any],
    *,
    config_dir: Path | None = None,
    skills_dir: Path | None = None,
    retain_interval_minutes: int = 30,
) -> dict[str, Any]:
    """Apply what this installer can for ``framework`` and report it.

    OpenCode: MCP entry, skill, and the automatic-memory plugin (registered
    with the retain interval). Other skill-capable frameworks: skill plus
    their hook wiring where the destination is verified (Claude Code, Codex,
    Cursor, Hermes); everything else stays a ``client_hint`` / fragment for
    the owner or the host's own plugin to apply.
    """
    report: dict[str, Any] = {"applied": True, "framework": framework}
    if framework in MCP_APPLY_FRAMEWORKS:
        cfg = Path(config_dir) if config_dir else opencode_config_dir()
        fragment = descriptor["client_hint"]["merge"]["mcp"]["servers"][SKILL_NAME]
        report["config"] = merge_opencode_config(cfg, fragment)
        # When this very apply created opencode.json, the plugin merge must
        # not back up a file Synmory itself just wrote.
        report["plugin"] = install_opencode_plugin(
            cfg,
            retain_interval_minutes=retain_interval_minutes,
            backup=report["config"]["action"] != "created",
        )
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
    report["hooks"] = apply_hooks(framework)
    report["next"] = "restart the host, then call memory_status in a session"
    return report
