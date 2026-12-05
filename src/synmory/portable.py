"""Phase 7 (P7-2, §20): portable export/import.

A portable bundle is a self-contained, relocatable copy of a Synmory data
root:

- ``database/synmory.db``  — SQLite online backup (consistent point-in-time)
- ``blobs/**``             — every content-addressed blob file
- ``config/synmory.json``  — root configuration (if present)
- ``schemas/**``, ``migrations/**`` — schema/migration state
- ``deletion-ledger.json`` — deletion ledger snapshot for replay
- ``manifest.json``        — file-level SHA-256 digests, counts, schema and
  SQLite versions, event-chain head, integrity check, the bundle's
  environment_id (tenant attribution, P7-6), and a manifest-level content
  hash so the manifest itself cannot be edited silently

Unlike Phase 1.1 backups (CM-32), the bundle carries the blobs, so an
imported root is complete for multimodal references as well.

``export_portable`` verifies the bundle before reporting success.
``import_portable`` verifies the bundle, refuses a non-empty target unless
explicitly told, replays the deletion ledger (a record deleted after the
snapshot is never resurrected), re-hashes every blob in the imported root,
and writes an import receipt.

P7-6 hardening: importing a bundle into an EXISTING root that is explicitly
bound to a different ``environment_id`` is refused — a portable import must
not silently rebind the tenant environment of an installation.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .backup import _open_source, _sha256_file
from .canonical import content_hash, now_iso
from .config import ensure_layout
from .core import MemoryCore
from .errors import DataDirError, StorageError
from .ids import uuid7_str
from .schema import SCHEMA_VERSION

MANIFEST_NAME = "manifest.json"
MANIFEST_SCHEMA = "synmory.portable-bundle.v1"
DB_REL = "database/synmory.db"
CONFIG_REL = "config/synmory.json"
LEDGER_REL = "deletion-ledger.json"
RECEIPT_REL = "diagnostics/import-receipt.json"

_BLOB_DIRS = ("blobs",)
_COPY_DIRS = ("schemas", "migrations")


def _timestamp_dir() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _root_status(root: Path) -> dict[str, Any]:
    core = MemoryCore.open(root, create=False)
    try:
        return core.status()
    finally:
        core.close()


def _copy_aux_tree(src_root: Path, dest_root: Path, rel: str) -> int:
    src = src_root / rel
    if not src.exists() or not any(src.iterdir()):
        return 0
    shutil.copytree(src, dest_root / rel, dirs_exist_ok=True)
    return sum(1 for p in (dest_root / rel).rglob("*") if p.is_file())


def _snapshot_ledger(data_dir: Path) -> dict[str, Any]:
    core = MemoryCore.open(data_dir, create=False)
    try:
        rows = core.store.deletion_rows()
    finally:
        core.close()
    return {
        "rows": rows,
        "latest_ts": max((str(r["ts"]) for r in rows), default=None),
    }


def _replay_ledger(target_root: Path, ledger: dict[str, Any]) -> tuple[int, int]:
    """Replay the shipped deletion ledger onto the imported root.

    Mirrors restore semantics: roots already tombstoned in the snapshot are
    skipped; the replay appends no ledger rows and no events, keeping the
    event chain identical to the snapshot.
    """
    core = MemoryCore.open(target_root, create=False)
    deletions_replayed = 0
    rows_replayed = 0
    try:
        for row in ledger.get("rows", []):
            root_id = str(row["root_id"])
            if not core.store.root_has_live(root_id):
                continue  # already tombstoned in the snapshot
            ts = str(row["ts"])
            actor_id = str(row["actor_id"])
            level = int(row["erasure_level"])
            result = core.store.tombstone_root(
                root_id,
                ts=ts,
                actor_id=actor_id,
                erasure_level=level,
                deletion_id=str(row["deletion_id"]),
                event_id=str(row["event_id"]),
                reason="portable import replay",
                skip_ledger=True,
                skip_neighbors=True,
            )
            if level >= 1:
                for live_id in result["tombstoned"]:
                    core.store.erase_content(live_id, ts=ts, actor_id=actor_id)
                if level >= 2:
                    core.store.erase_revisions(
                        result["tombstoned"], ts=ts, actor_id=actor_id
                    )
            deletions_replayed += 1
            rows_replayed += len(result["tombstoned"])
    finally:
        core.close()
    return deletions_replayed, rows_replayed


def verify_bundle(bundle_dir: Path) -> dict[str, Any]:
    """Recompute digests and re-run storage checks on a portable bundle."""
    bundle_dir = Path(bundle_dir)
    manifest_path = bundle_dir / MANIFEST_NAME
    checks: dict[str, Any] = {}
    checks["manifest_present"] = manifest_path.exists()
    if not checks["manifest_present"]:
        return {"ok": False, "checks": checks, "bundle_dir": str(bundle_dir)}

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        checks["manifest_readable"] = False
        checks["manifest_error"] = str(exc)
        return {"ok": False, "checks": checks, "bundle_dir": str(bundle_dir)}
    checks["manifest_readable"] = True

    body = {k: v for k, v in manifest.items() if k != "content_hash"}
    expected_hash = manifest.get("content_hash")
    actual_hash = content_hash(body)
    checks["manifest_content_hash"] = bool(expected_hash) and expected_hash == actual_hash

    missing: list[str] = []
    mismatched: list[str] = []
    for entry in manifest.get("files", []):
        path = bundle_dir / entry["path"]
        if not path.exists():
            missing.append(entry["path"])
            continue
        if path.stat().st_size != entry["bytes"] or _sha256_file(path) != entry["sha256"]:
            mismatched.append(entry["path"])
    checks["files_missing"] = missing
    checks["files_mismatched"] = mismatched

    expected = {entry["path"] for entry in manifest.get("files", [])}
    on_disk = {
        path.relative_to(bundle_dir).as_posix()
        for path in bundle_dir.rglob("*")
        if path.is_file() and path.name != MANIFEST_NAME
    }
    checks["files_unexpected"] = sorted(set(on_disk) - expected)

    db_path = bundle_dir / DB_REL
    checks["database_present"] = db_path.exists()
    if checks["database_present"]:
        try:
            status = _root_status(bundle_dir)
            recovery = status.get("recovery", {})
            stats = status.get("stats", {})
            checks["integrity_check"] = recovery.get("integrity_check")
            checks["event_chain_ok"] = bool(recovery.get("event_chain", {}).get("ok"))
            checks["recovery_ok"] = bool(recovery.get("ok"))
            counts = manifest.get("counts", {})
            checks["counts_match"] = (
                stats.get("records") == counts.get("records")
                and stats.get("events") == counts.get("events")
                and stats.get("relations") == counts.get("relations")
            )
        except Exception as exc:  # storage-level failure is a failed check
            checks["recovery_error"] = str(exc)
            checks["recovery_ok"] = False

    blob_entries = [
        e for e in manifest.get("files", []) if e["path"].startswith("blobs/")
    ]
    checks["blob_count"] = len(blob_entries)

    ok = (
        checks.get("manifest_content_hash") is True
        and not missing
        and not mismatched
        and not checks.get("files_unexpected")
        and checks.get("database_present") is True
        and checks.get("integrity_check") == "ok"
        and checks.get("event_chain_ok") is True
        and checks.get("recovery_ok") is True
        and checks.get("counts_match") is True
    )
    return {
        "ok": bool(ok),
        "checks": checks,
        "bundle_dir": str(bundle_dir),
        # P7-6: informational — the tenant environment the bundle belongs to
        # (absent on pre-P7-6 bundles; the default applies there).
        "environment_id": manifest.get("environment_id", "local"),
    }


def export_portable(data_dir: Path, bundle_dir: Path) -> dict[str, Any]:
    """Snapshot ``data_dir`` into a verified portable bundle at ``bundle_dir``."""
    data_dir = Path(data_dir).resolve()
    bundle_dir = Path(bundle_dir).resolve()
    if bundle_dir.exists():
        raise StorageError(f"bundle target already exists: {bundle_dir}")
    if bundle_dir.is_relative_to(data_dir) or data_dir.is_relative_to(bundle_dir):
        raise DataDirError(
            "bundle directory must not be inside the data root (or vice versa)"
        )
    ensure_layout(bundle_dir)

    source = _open_source(data_dir)
    dest_db = bundle_dir / DB_REL
    dest_conn = sqlite3.connect(str(dest_db))
    try:
        source.backup(dest_conn)
        pages = dest_conn.execute("PRAGMA page_count").fetchone()[0]
        page_size = dest_conn.execute("PRAGMA page_size").fetchone()[0]
    finally:
        dest_conn.close()
        source.close()

    # Blobs: every content-addressed file, verbatim.
    blobs_src = data_dir / "blobs"
    blob_count = 0
    if blobs_src.exists() and any(blobs_src.iterdir()):
        shutil.copytree(blobs_src, bundle_dir / "blobs", dirs_exist_ok=True)
        blob_count = sum(
            1 for p in (bundle_dir / "blobs").rglob("*") if p.is_file()
        )

    config_src = data_dir / CONFIG_REL
    if config_src.exists():
        shutil.copy2(config_src, bundle_dir / CONFIG_REL)
    for rel in _COPY_DIRS:
        _copy_aux_tree(data_dir, bundle_dir, rel)

    # P7-6: tenant attribution — the environment_id is the tenant boundary
    # sync binds to; record it so an import can refuse to silently rebind a
    # root that is already bound to a different environment.
    environment_id = "local"
    bundle_config = bundle_dir / CONFIG_REL
    if bundle_config.exists():
        try:
            cfg = json.loads(bundle_config.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                environment_id = str(cfg.get("environment_id", "local"))
        except (OSError, json.JSONDecodeError):
            pass

    ledger = _snapshot_ledger(data_dir)
    (bundle_dir / LEDGER_REL).write_text(
        json.dumps(ledger, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    # The manifest describes exactly the snapshot shipped, measured on the
    # bundle database (a consistent point-in-time).
    status = _root_status(bundle_dir)
    files: list[dict[str, Any]] = []
    for path in sorted(bundle_dir.rglob("*")):
        if path.is_file() and path.name != MANIFEST_NAME:
            rel = path.relative_to(bundle_dir).as_posix()
            files.append(
                {
                    "path": rel,
                    "bytes": path.stat().st_size,
                    "sha256": _sha256_file(path),
                }
            )

    recovery = status.get("recovery", {})
    stats = status.get("stats", {})
    manifest_body = {
        "schema": MANIFEST_SCHEMA,
        "bundle_id": uuid7_str(),
        "exported_at": now_iso(),
        "source_data_dir": str(data_dir),
        "schema_version": SCHEMA_VERSION,
        "sqlite_version": sqlite3.sqlite_version,
        "counts": {
            "records": stats.get("records"),
            "events": stats.get("events"),
            "relations": stats.get("relations"),
            "fts_rows": recovery.get("fts_rows"),
        },
        "blobs": {"count": blob_count},
        "deletion_ledger": {
            "rows": len(ledger["rows"]),
            "latest_ts": ledger["latest_ts"],
        },
        "event_chain": recovery.get("event_chain"),
        "integrity_check": recovery.get("integrity_check"),
        "journal_mode": stats.get("journal_mode"),
        "environment_id": environment_id,
        "files": files,
    }
    manifest = dict(manifest_body)
    manifest["content_hash"] = content_hash(manifest_body)
    (bundle_dir / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    verification = verify_bundle(bundle_dir)
    if not verification["ok"]:
        shutil.rmtree(bundle_dir)
        raise StorageError(
            f"bundle verification failed for {bundle_dir}: "
            + json.dumps(verification["checks"], sort_keys=True)
        )

    return {
        "bundle_dir": str(bundle_dir),
        "bundle_id": manifest["bundle_id"],
        "counts": manifest["counts"],
        "blobs": manifest["blobs"],
        "deletion_ledger": manifest["deletion_ledger"],
        "files": len(files),
        "pages": pages,
        "page_size": page_size,
        "verified": True,
    }


def _rehash_blobs(root: Path) -> dict[str, Any]:
    """Re-hash every blob file under ``root/blobs`` (post-import check)."""
    blob_dir = root / "blobs"
    entries: list[dict[str, Any]] = []
    if blob_dir.exists():
        for path in sorted(blob_dir.rglob("*")):
            if path.is_file():
                entries.append(
                    {
                        "path": path.relative_to(blob_dir).as_posix(),
                        "bytes": path.stat().st_size,
                        "sha256": _sha256_file(path),
                    }
                )
    return {"count": len(entries), "files": entries}


def _guard_environment_rebind(
    target_root: Path, bundle_environment_id: str
) -> None:
    """P7-6: refuse to silently rebind an existing root's tenant environment.

    A root whose config sets an explicit ``environment_id`` different from
    the bundle's would change its sync binding (and diverge from any
    outbox/registry state under ``sync/``). A root with no explicit
    environment_id has the default binding and may be rebound.
    """
    config_path = target_root / CONFIG_REL
    if not config_path.is_file():
        return
    try:
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    current = cfg.get("environment_id")
    if current is None:
        return
    if str(current) != str(bundle_environment_id):
        raise StorageError(
            f"import would rebind environment_id {str(current)!r} -> "
            f"{str(bundle_environment_id)!r}; refusing to silently change "
            "the tenant environment of an existing root (remove the target "
            "root explicitly to proceed)"
        )


def import_portable(
    bundle_dir: Path, target_root: Path, *, overwrite: bool = False
) -> dict[str, Any]:
    """Materialize a verified portable bundle into a fresh data root."""
    bundle_dir = Path(bundle_dir).resolve()
    target_root = Path(target_root).resolve()
    if target_root.is_relative_to(bundle_dir) or bundle_dir.is_relative_to(
        target_root
    ):
        raise DataDirError(
            "import target must not be inside the bundle directory (or vice "
            "versa)"
        )
    if target_root.exists() and any(target_root.iterdir()) and not overwrite:
        raise StorageError(
            f"import target {target_root} exists and is not empty; pass "
            "--overwrite to replace it explicitly"
        )

    verification = verify_bundle(bundle_dir)
    if not verification["ok"]:
        raise StorageError(
            "bundle verification failed; refusing to import: "
            + json.dumps(verification["checks"], sort_keys=True, default=str)
        )

    manifest = json.loads(
        (bundle_dir / MANIFEST_NAME).read_text(encoding="utf-8")
    )

    if overwrite and target_root.exists():
        _guard_environment_rebind(
            target_root, manifest.get("environment_id", "local")
        )
        shutil.rmtree(target_root)
    ensure_layout(target_root)

    shutil.copy2(bundle_dir / DB_REL, target_root / DB_REL)
    config_src = bundle_dir / CONFIG_REL
    if config_src.exists():
        shutil.copy2(config_src, target_root / CONFIG_REL)
    for rel in _COPY_DIRS:
        src = bundle_dir / rel
        if src.exists() and any(src.iterdir()):
            shutil.copytree(src, target_root / rel, dirs_exist_ok=True)
    blobs_src = bundle_dir / "blobs"
    if blobs_src.exists() and any(blobs_src.iterdir()):
        shutil.copytree(blobs_src, target_root / "blobs", dirs_exist_ok=True)

    ledger = {
        "rows": [],
        "latest_ts": None,
    }
    ledger_path = bundle_dir / LEDGER_REL
    deletions_replayed = 0
    rows_replayed = 0
    if ledger_path.exists():
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        deletions_replayed, rows_replayed = _replay_ledger(target_root, ledger)

    # Post-import integrity verification: db checks + full blob re-hash
    # against the manifest + record counts.
    status = _root_status(target_root)
    recovery = status.get("recovery", {})
    stats = status.get("stats", {})
    counts = manifest.get("counts", {})
    expected_records = (counts.get("records") or 0) - rows_replayed
    blobs = _rehash_blobs(target_root)
    expected_blobs = {
        e["path"].removeprefix("blobs/"): e
        for e in manifest.get("files", [])
        if e["path"].startswith("blobs/")
    }
    actual_blobs = {e["path"]: e for e in blobs["files"]}
    blob_ok = (
        set(expected_blobs) == set(actual_blobs)
        and all(
            expected_blobs[p]["sha256"] == actual_blobs[p]["sha256"]
            for p in expected_blobs
        )
    )
    ok = (
        bool(recovery.get("ok"))
        and recovery.get("integrity_check") == "ok"
        and bool(recovery.get("event_chain", {}).get("ok"))
        and stats.get("records") == expected_records
        and stats.get("events") == counts.get("events")
        and stats.get("relations") == counts.get("relations")
        and blob_ok
    )

    receipt = {
        "import_id": uuid7_str(),
        "imported_at": now_iso(),
        "bundle_id": manifest.get("bundle_id"),
        "bundle_dir": str(bundle_dir),
        "bundle_exported_at": manifest.get("exported_at"),
        "environment_id": manifest.get("environment_id", "local"),
        "counts": counts,
        "blobs": {"count": blobs["count"], "rehashed": True, "match": blob_ok},
        "deletions_replayed": deletions_replayed,
        "rows_replayed": rows_replayed,
        "verified": ok,
    }
    (target_root / RECEIPT_REL).write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if not ok:
        raise StorageError(
            "imported store failed verification; the target root was written "
            "but must be treated as untrusted"
        )
    return {
        "target_root": str(target_root),
        "import_id": receipt["import_id"],
        "bundle_id": receipt["bundle_id"],
        "environment_id": receipt["environment_id"],
        "counts": receipt["counts"],
        "blobs": receipt["blobs"],
        "deletions_replayed": deletions_replayed,
        "rows_replayed": rows_replayed,
        "verified": True,
    }
