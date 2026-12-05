"""Machine-level engine registration: shared data-directory discovery.

Synmory runs one engine per machine. When the engine is installed
(``synmory install-engine`` — human, guided), a small registration record is
written to a machine-level location::

    <registration dir>/engine.json

Later agents installing their plugin (``synmory install-agent`` —
non-interactive) read that record to find the shared data directory. An
agent install never re-asks a human where data lives and never creates a
second store.

The record is a pointer, not a service: no credentials, no listener, no
network access. Discovery reads a local file directly, so it works even
when the engine process is down. The record tells an installer *where* the
store is and nothing more; it confers no authority.
"""

from __future__ import annotations

import json
import os
import socket
import sys
from pathlib import Path

from .canonical import now_iso

REGISTRATION_SCHEMA = "synmory.registration.v1"


def registration_dir() -> Path:
    """Machine-level directory for the engine registration record."""
    override = os.environ.get("SYNMORY_REGISTRATION_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "synmory"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "synmory"
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "synmory"


def registration_path() -> Path:
    return registration_dir() / "engine.json"


def read_registration() -> dict | None:
    """Return the registration document, or None when absent or unreadable."""
    path = registration_path()
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def discover() -> Path | None:
    """Return the registered data directory, or None when no engine is registered."""
    doc = read_registration()
    if not doc:
        return None
    value = doc.get("data_dir")
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else None


def register(data_dir: Path, *, installation_id: str | None = None) -> Path:
    """Write (or refresh) the registration record for this machine.

    Re-registration (e.g. ``install-engine`` run again) refreshes the record
    and preserves the existing installation id when none is supplied.
    """
    path = registration_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = read_registration() or {}
    doc = {
        "schema": REGISTRATION_SCHEMA,
        "data_dir": str(data_dir),
        "installation_id": installation_id or existing.get("installation_id"),
        "registered_at": now_iso(),
        "host": socket.gethostname(),
    }
    path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def unregister() -> bool:
    """Remove the registration record. Returns True when a record existed."""
    path = registration_path()
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
