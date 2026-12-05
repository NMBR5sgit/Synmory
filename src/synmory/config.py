"""Data-directory resolution and validation.

One canonical key: ``SYNMORY_DATA_DIR``. There is deliberately no default and
no fallback: a missing configuration must fail loudly rather than create a
second, hidden store (spec 4.1, 4.2).
"""

from __future__ import annotations

import ctypes
import os
import shutil
import sys
import uuid
from pathlib import Path

from .errors import DataDirError

LAYOUT = (
    "config",
    "database",
    "schemas",
    "migrations",
    "events",
    "blobs",
    "indexes",
    "indexes/lexical",
    "indexes/vector",
    "indexes/graph",
    "agents",
    "sync",
    "sync/manifests",
    "sync/checkpoints",
    "jobs",
    "audit",
    "backups",
    "exports",
    "diagnostics",
)

# Windows GetDriveTypeW values.
_DRIVE_REMOVABLE = 2
_DRIVE_FIXED = 3
_DRIVE_REMOTE = 4
_DRIVE_CDROM = 5
_DRIVE_RAMDISK = 6


def resolve_data_dir(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Resolve the data root. Never falls back to another location."""
    raw = explicit if explicit is not None else os.environ.get("SYNMORY_DATA_DIR")
    if raw is None or str(raw).strip() == "":
        raise DataDirError(
            "SYNMORY_DATA_DIR is not configured. Set it to the user-selected "
            "persistent data directory; Synmory has no default store."
        )
    path = Path(str(raw)).expanduser()
    if not path.is_absolute():
        raise DataDirError(f"SYNMORY_DATA_DIR must be an absolute path, got: {path}")
    return path


def _windows_drive_type(path: Path) -> int | None:
    if sys.platform != "win32":
        return None
    drive = path.drive
    if not drive:
        return None
    try:
        return int(ctypes.windll.kernel32.GetDriveTypeW(f"{drive}\\"))
    except Exception:  # pragma: no cover - defensive, platform specific
        return None


def classify_storage(path: Path) -> str:
    kind = _windows_drive_type(path)
    return {
        _DRIVE_REMOVABLE: "removable",
        _DRIVE_FIXED: "fixed",
        _DRIVE_REMOTE: "network",
        _DRIVE_CDROM: "optical",
        _DRIVE_RAMDISK: "ramdisk",
    }.get(kind, "unknown")


def validate_data_dir(path: Path, *, create: bool = True) -> Path:
    """Validate (and optionally create) a usable local data root."""
    if not path.exists():
        if not create:
            raise DataDirError(f"data directory does not exist: {path}")
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise DataDirError(f"cannot create data directory {path}: {exc}") from exc
    if not path.is_dir():
        raise DataDirError(f"data path is not a directory: {path}")

    storage = classify_storage(path)
    if storage == "network":
        raise DataDirError(
            f"refusing network filesystem for the canonical store: {path}. "
            "SQLite WAL requires a filesystem local to the service host."
        )
    if storage == "optical":
        raise DataDirError(f"refusing read-only optical media: {path}")

    probe = path / f".synmory-write-probe-{uuid.uuid4().hex}"
    try:
        probe.write_text("ok", encoding="ascii")
        if probe.read_text(encoding="ascii") != "ok":
            raise OSError("read-back mismatch")
        probe.unlink()
    except OSError as exc:
        raise DataDirError(f"data directory is not writable: {path}: {exc}") from exc

    try:
        free = shutil.disk_usage(path).free
    except OSError as exc:
        raise DataDirError(f"cannot read free space for {path}: {exc}") from exc
    if free < 64 * 1024 * 1024:
        raise DataDirError(f"insufficient free space at {path}: {free} bytes")

    return path


def ensure_layout(root: Path) -> Path:
    """Create the documented logical storage groups under the data root."""
    validate_data_dir(root, create=True)
    for rel in LAYOUT:
        (root / rel).mkdir(parents=True, exist_ok=True)
    return root


def data_dir_info(root: Path) -> dict[str, object]:
    usage = shutil.disk_usage(root)
    return {
        "data_dir": str(root),
        "storage_class": classify_storage(root),
        "free_bytes": usage.free,
        "total_bytes": usage.total,
    }
