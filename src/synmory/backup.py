"""Online backup, verification, and restore for a Synmory data root.

Phase 1.1 (CM-32). Backups use SQLite's online backup API, so the source
store stays available while the snapshot is taken; the result is a
consistent point-in-time copy even with active WAL traffic.

A backup directory is a complete data root (same layout as
``config.LAYOUT``), so a restored root is self-contained: database,
config, schemas, migrations, and diagnostics.

Every backup carries ``manifest.json`` with:

* file-level SHA-256 digests (bit-rot / truncation detection),
* record/event/relation counts and the event-chain head hash,
* schema and SQLite versions,
* a manifest-level content hash so the manifest itself cannot be edited
  silently.

``verify`` recomputes every digest and re-runs the storage recovery
checks (integrity, event chain) on the backup database. ``restore``
refuses to touch an existing non-empty target root unless explicitly
told to, verifies the backup before copying, writes a restore receipt
into the target's diagnostics, and re-verifies the restored store.

Backups are never written inside the data root (that would recurse),
and restore never writes inside the backup directory.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import content_hash, now_iso
from .config import ensure_layout
from .core import MemoryCore
from .errors import DataDirError, StorageError
from .ids import uuid7_str
from .schema import SCHEMA_VERSION

MANIFEST_NAME = "manifest.json"
MANIFEST_SCHEMA = "synmory.backup.v1"
DB_REL = "database/synmory.db"
CONFIG_REL = "config/synmory.json"
RECEIPT_REL = "diagnostics/restore-receipt.json"
LEDGER_REL = "deletion-ledger.json"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _timestamp_dir() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def open_wal_database(
    db_path: Path, *, busy_timeout_ms: int = 10_000
) -> sqlite3.Connection:
    """Open a (possibly WAL-mode) SQLite database with recovery.

    Read-only URI opens (``?mode=ro``) are unsafe for WAL-mode stores whose
    wal-index (``-shm``) is stale after an abrupt shutdown: the open can
    then report a phantom empty database instead of the committed data
    (observed 2026-12-03 on a 24 h soak store after a host reboot — the
    ``-shm`` had not been flushed to disk for hours while the WAL grew).
    A normal open performs the standard WAL recovery first, so the
    connection sees every committed row, and fails loudly if the file
    cannot be opened at all.
    """
    return sqlite3.connect(str(db_path), timeout=busy_timeout_ms / 1000.0)


def _open_source(data_dir: Path) -> sqlite3.Connection:
    db_path = data_dir / "database" / "synmory.db"
    if not db_path.exists():
        raise StorageError(f"no Synmory database at {db_path}")
    return open_wal_database(db_path)


def _root_status(root: Path) -> dict[str, Any]:
    """Recovery + stats report for a data root, without creating anything."""
    core = MemoryCore.open(root, create=False)
    try:
        return core.status()
    finally:
        core.close()


def create_backup(data_dir: Path, backup_root: Path) -> dict[str, Any]:
    """Snapshot ``data_dir`` into ``backup_root/data-<utcstamp>/``.

    The backup is verified before it is reported as created; a failing
    backup raises instead of leaving an untrusted artifact behind.
    """
    data_dir = Path(data_dir).resolve()
    backup_root = Path(backup_root).resolve()
    if backup_root.is_relative_to(data_dir) or data_dir.is_relative_to(backup_root):
        raise DataDirError(
            "backup directory must not be inside the data root (or vice "
            "versa); backups must live outside the store they protect"
        )
    backup_dir = backup_root / f"data-{_timestamp_dir()}"
    if backup_dir.exists():
        raise StorageError(f"backup target already exists: {backup_dir}")
    ensure_layout(backup_dir)

    source = _open_source(data_dir)
    dest_db = backup_dir / DB_REL
    dest_conn = sqlite3.connect(str(dest_db))
    try:
        source.backup(dest_conn)
        pages = dest_conn.execute("PRAGMA page_count").fetchone()[0]
        page_size = dest_conn.execute("PRAGMA page_size").fetchone()[0]
    finally:
        dest_conn.close()
        source.close()

    # Copy the auxiliary root files the layout expects to hold.
    for rel in (CONFIG_REL,):
        src = data_dir / rel
        if src.exists():
            dest = backup_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
    schemas_src = data_dir / "schemas"
    if schemas_src.exists() and any(schemas_src.iterdir()):
        shutil.copytree(schemas_src, backup_dir / "schemas", dirs_exist_ok=True)
    migrations_src = data_dir / "migrations"
    if migrations_src.exists() and any(migrations_src.iterdir()):
        shutil.copytree(
            migrations_src, backup_dir / "migrations", dirs_exist_ok=True
        )

    # Phase 3 (P3-5, CM-24): the deletion ledger is captured from the live
    # source's current state — it includes deletions committed after the
    # snapshot, which restore replay reconciles against the backup database.
    source_core = MemoryCore.open(data_dir, create=False)
    try:
        ledger_rows = source_core.store.deletion_rows()
    finally:
        source_core.close()
    ledger_doc = {
        "rows": ledger_rows,
        "latest_ts": max((str(r["ts"]) for r in ledger_rows), default=None),
    }
    (backup_dir / LEDGER_REL).write_text(
        json.dumps(ledger_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    # Counts and recovery reflect the backup database itself (a consistent
    # point-in-time), so the manifest describes exactly the snapshot shipped.
    status = _root_status(backup_dir)
    files: list[dict[str, Any]] = []
    for path in sorted(backup_dir.rglob("*")):
        if path.is_file() and MANIFEST_NAME != path.name:
            rel = path.relative_to(backup_dir).as_posix()
            files.append(
                {"path": rel, "bytes": path.stat().st_size, "sha256": _sha256_file(path)}
            )

    recovery = status.get("recovery", {})
    stats = status.get("stats", {})
    manifest_body = {
        "backup_id": uuid7_str(),
        "created_at": now_iso(),
        "source_data_dir": str(data_dir),
        "schema_version": SCHEMA_VERSION,
        "sqlite_version": sqlite3.sqlite_version,
        "counts": {
            "records": stats.get("records"),
            "events": stats.get("events"),
            "relations": stats.get("relations"),
            "fts_rows": recovery.get("fts_rows"),
        },
        "deletion_ledger": {
            "rows": len(ledger_rows),
            "latest_ts": ledger_doc["latest_ts"],
        },
        "event_chain": recovery.get("event_chain"),
        "integrity_check": recovery.get("integrity_check"),
        "journal_mode": stats.get("journal_mode"),
        "files": files,
    }
    manifest = dict(manifest_body)
    manifest["content_hash"] = content_hash(manifest_body)
    (backup_dir / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    verification = verify_backup(backup_dir)
    if not verification["ok"]:
        raise StorageError(
            f"backup verification failed for {backup_dir}: "
            + json.dumps(verification["checks"], sort_keys=True)
        )

    # Register this backup in the source store's meta so the live store can
    # disclose which backups predate a deletion (CM-24 receipt + pending
    # erasures). Written only after verification so untrusted artifacts are
    # never registered.
    source_core = MemoryCore.open(data_dir, create=False)
    try:
        source_core.store.set_meta(
            f"backup:{manifest['backup_id']}",
            json.dumps(
                {
                    "backup_id": manifest["backup_id"],
                    "dir": str(backup_dir),
                    "taken": manifest["created_at"],
                    "records": manifest["counts"]["records"],
                },
                sort_keys=True,
            ),
        )
    finally:
        source_core.close()

    return {
        "backup_dir": str(backup_dir),
        "backup_id": manifest["backup_id"],
        "counts": manifest["counts"],
        "deletion_ledger": manifest["deletion_ledger"],
        "files": len(files),
        "pages": pages,
        "page_size": page_size,
        "verified": True,
    }


def verify_backup(backup_dir: Path) -> dict[str, Any]:
    """Recompute digests and re-run storage recovery checks on a backup."""
    backup_dir = Path(backup_dir)
    manifest_path = backup_dir / MANIFEST_NAME
    checks: dict[str, Any] = {}
    checks["manifest_present"] = manifest_path.exists()
    if not checks["manifest_present"]:
        return {"ok": False, "checks": checks, "backup_dir": str(backup_dir)}

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        checks["manifest_readable"] = False
        checks["manifest_error"] = str(exc)
        return {"ok": False, "checks": checks, "backup_dir": str(backup_dir)}
    checks["manifest_readable"] = True

    body = {key: value for key, value in manifest.items() if key != "content_hash"}
    expected_hash = manifest.get("content_hash")
    actual_hash = content_hash(body)
    checks["manifest_content_hash"] = bool(expected_hash) and expected_hash == actual_hash

    missing = []
    mismatch = []
    for entry in manifest.get("files", []):
        path = backup_dir / entry["path"]
        if not path.exists():
            missing.append(entry["path"])
            continue
        if path.stat().st_size != entry["bytes"] or _sha256_file(path) != entry["sha256"]:
            mismatch.append(entry["path"])
    checks["files_missing"] = missing
    checks["files_mismatched"] = mismatch

    expected = {entry["path"]: entry for entry in manifest.get("files", [])}
    on_disk = {
        path.relative_to(backup_dir).as_posix()
        for path in backup_dir.rglob("*")
        if path.is_file() and path.name != MANIFEST_NAME
    }
    extra = sorted(set(on_disk) - set(expected))
    checks["files_unexpected"] = extra

    db_path = backup_dir / DB_REL
    checks["database_present"] = db_path.exists()
    if checks["database_present"]:
        try:
            status = _root_status(backup_dir)
            recovery = status.get("recovery", {})
            stats = status.get("stats", {})
            checks["integrity_check"] = recovery.get("integrity_check")
            checks["event_chain_ok"] = bool(recovery.get("event_chain", {}).get("ok"))
            checks["recovery_ok"] = bool(recovery.get("ok"))
            checks["counts_match"] = (
                stats.get("records") == manifest.get("counts", {}).get("records")
                and stats.get("events") == manifest.get("counts", {}).get("events")
                and stats.get("relations") == manifest.get("counts", {}).get("relations")
            )
        except Exception as exc:  # storage-level failure is a failed check, not a crash
            checks["recovery_error"] = str(exc)
            checks["recovery_ok"] = False

    ok = (
        checks.get("manifest_content_hash") is True
        and not missing
        and not mismatch
        and not extra
        and checks.get("database_present") is True
        and checks.get("integrity_check") == "ok"
        and checks.get("event_chain_ok") is True
        and checks.get("recovery_ok") is True
        and checks.get("counts_match") is True
    )
    return {"ok": bool(ok), "checks": checks, "backup_dir": str(backup_dir)}


def restore_backup(
    backup_dir: Path, target_root: Path, *, overwrite: bool = False
) -> dict[str, Any]:
    """Materialize a verified backup into a fresh data root.

    The backup is verified first; a failing backup is never restored. A
    non-empty existing target is an error unless ``overwrite`` is set, so a
    live installation can never be silently replaced.
    """
    backup_dir = Path(backup_dir).resolve()
    target_root = Path(target_root).resolve()
    if target_root.is_relative_to(backup_dir) or backup_dir.is_relative_to(target_root):
        raise DataDirError(
            "restore target must not be inside the backup directory (or vice versa)"
        )
    if target_root.exists() and any(target_root.iterdir()) and not overwrite:
        raise StorageError(
            f"restore target {target_root} exists and is not empty; pass "
            "--overwrite to replace it explicitly"
        )

    verification = verify_backup(backup_dir)
    if not verification["ok"]:
        raise StorageError(
            "backup verification failed; refusing to restore: "
            + json.dumps(verification["checks"], sort_keys=True, default=str)
        )

    ensure_layout(target_root)
    db_src = backup_dir / DB_REL
    db_dst = target_root / DB_REL
    shutil.copy2(db_src, db_dst)
    config_src = backup_dir / CONFIG_REL
    if config_src.exists():
        shutil.copy2(config_src, target_root / CONFIG_REL)
    schemas_src = backup_dir / "schemas"
    if schemas_src.exists() and any(schemas_src.iterdir()):
        shutil.copytree(schemas_src, target_root / "schemas", dirs_exist_ok=True)
    migrations_src = backup_dir / "migrations"
    if migrations_src.exists() and any(migrations_src.iterdir()):
        shutil.copytree(
            migrations_src, target_root / "migrations", dirs_exist_ok=True
        )

    manifest = json.loads(
        (backup_dir / MANIFEST_NAME).read_text(encoding="utf-8")
    )

    # Phase 3 (P3-5, CM-24): deletion replay. Apply the ledger shipped with
    # the backup so a record deleted after (or during) the snapshot is never
    # resurrected by the restore. Roots already tombstoned in the snapshot are
    # skipped; the replay writes no ledger rows (PRIMARY KEY already holds) and
    # appends no events, keeping the restored chain identical to the snapshot.
    ledger_path = backup_dir / LEDGER_REL
    deletions_replayed: int | None = 0
    rows_replayed = 0
    if ledger_path.exists():
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        target_core = MemoryCore.open(target_root, create=False)
        try:
            for row in ledger.get("rows", []):
                root_id = str(row["root_id"])
                if not target_core.store.root_has_live(root_id):
                    continue  # already tombstoned in the snapshot
                ts = str(row["ts"])
                actor_id = str(row["actor_id"])
                level = int(row["erasure_level"])
                result = target_core.store.tombstone_root(
                    root_id,
                    ts=ts,
                    actor_id=actor_id,
                    erasure_level=level,
                    deletion_id=str(row["deletion_id"]),
                    event_id=str(row["event_id"]),
                    reason="restore replay",
                    skip_ledger=True,
                    skip_neighbors=True,
                )
                if level >= 1:
                    for live_id in result["tombstoned"]:
                        target_core.store.erase_content(
                            live_id, ts=ts, actor_id=actor_id
                        )
                    if level >= 2:
                        target_core.store.erase_revisions(
                            result["tombstoned"], ts=ts, actor_id=actor_id
                        )
                deletions_replayed += 1
                rows_replayed += len(result["tombstoned"])
        finally:
            target_core.close()
    else:
        deletions_replayed = None  # backup predates the ledger feature

    receipt = {
        "restore_id": uuid7_str(),
        "restored_at": now_iso(),
        "backup_id": manifest.get("backup_id"),
        "backup_dir": str(backup_dir),
        "backup_created_at": manifest.get("created_at"),
        "counts": manifest.get("counts"),
        "deletions_replayed": deletions_replayed,
        "rows_replayed": rows_replayed,
    }
    (target_root / RECEIPT_REL).write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    status = _root_status(target_root)
    recovery = status.get("recovery", {})
    stats = status.get("stats", {})
    counts = manifest.get("counts", {})
    expected_records = counts.get("records") - rows_replayed
    ok = (
        bool(recovery.get("ok"))
        and recovery.get("integrity_check") == "ok"
        and bool(recovery.get("event_chain", {}).get("ok"))
        and stats.get("records") == expected_records
        and stats.get("events") == counts.get("events")
        and stats.get("relations") == counts.get("relations")
    )
    receipt["verified"] = ok
    (target_root / RECEIPT_REL).write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if not ok:
        raise StorageError(
            "restored store failed verification; the target root was written "
            "but must be treated as untrusted"
        )
    return {
        "target_root": str(target_root),
        "restore_id": receipt["restore_id"],
        "backup_id": receipt["backup_id"],
        "counts": receipt["counts"],
        "deletions_replayed": deletions_replayed,
        "rows_replayed": rows_replayed,
        "verified": True,
    }
