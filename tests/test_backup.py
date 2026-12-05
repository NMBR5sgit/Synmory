"""Phase 1.1 backup + restore tests (CM-32).

Covers: create/verify/restore round trip, manifest and database tamper
detection, restore safety (non-empty target, nested paths), backups with
active WAL traffic, and usability of a restored store.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from synmory.backup import (
    create_backup,
    open_wal_database,
    restore_backup,
    verify_backup,
)
from synmory.errors import DataDirError, StorageError

from conftest import procedure_payload


def _retain(core, actor, note: str):
    return core.retain(
        actor,
        "procedure",
        procedure_payload(title=f"procedure {note}"),
        namespace_id="shared",
        importance=0.8,
    )


def _ensure_config(root: Path) -> Path:
    """Mirror `synmory init` by writing a config file into the scratch root."""
    config = root / "config" / "synmory.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    if not config.exists():
        config.write_text(
            json.dumps({"data_dir": str(root), "installation_id": "test-install"}),
            encoding="utf-8",
        )
    return config


def test_backup_verify_restore_roundtrip(tmp_path: Path, core, agent_a):
    rid = _retain(core, agent_a, "one")["id"]
    backup_root = tmp_path / "backups"
    result = create_backup(core.root, backup_root)
    assert result["verified"] is True
    assert result["counts"]["records"] == 1

    verification = verify_backup(Path(result["backup_dir"]))
    assert verification["ok"] is True
    assert verification["checks"]["manifest_content_hash"] is True
    assert verification["checks"]["event_chain_ok"] is True

    target = tmp_path / "restored"
    restored = restore_backup(Path(result["backup_dir"]), target)
    assert restored["verified"] is True
    assert restored["counts"]["records"] == 1

    # The restored store serves the original record and its event history.
    from synmory.core import MemoryCore

    with MemoryCore.open(target, create=False) as reopened:
        record = reopened.get(agent_a, rid)
        assert record["record"]["id"] == rid
        assert record["record"]["payload"]["title"] == "procedure one"
        history = reopened.history(agent_a, rid)
        assert history["count"] >= 1


def test_backup_counts_match_live_store(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "a")
    _retain(core, agent_a, "b")
    _retain(core, agent_a, "c")
    result = create_backup(core.root, tmp_path / "backups")
    assert result["counts"] == {"records": 3, "events": 3, "relations": 0, "fts_rows": 3}


def test_backup_with_active_wal_traffic(tmp_path: Path, core, agent_a):
    """A live writer (open WAL store) must not corrupt the snapshot."""
    for note in ("pre-1", "pre-2"):
        _retain(core, agent_a, note)
    result = create_backup(core.root, tmp_path / "backups")
    assert result["counts"]["records"] == 2
    # writes after the snapshot are not included
    _retain(core, agent_a, "post")
    verification = verify_backup(Path(result["backup_dir"]))
    assert verification["ok"] is True
    assert verification["checks"]["counts_match"] is True


def test_verify_detects_file_tamper(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    _ensure_config(core.root)
    result = create_backup(core.root, tmp_path / "backups")
    manifest_path = Path(result["backup_dir"]) / "manifest.json"
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    target = next(entry for entry in doc["files"] if entry["path"] == "config/synmory.json")
    path = Path(result["backup_dir"]) / target["path"]
    text = path.read_text(encoding="utf-8") + "\n"
    path.write_text(text, encoding="utf-8")
    verification = verify_backup(Path(result["backup_dir"]))
    assert verification["ok"] is False
    assert target["path"] in verification["checks"]["files_mismatched"]


def test_verify_detects_manifest_tamper(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    result = create_backup(core.root, tmp_path / "backups")
    manifest_path = Path(result["backup_dir"]) / "manifest.json"
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc["counts"]["records"] = 999
    manifest_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    verification = verify_backup(Path(result["backup_dir"]))
    assert verification["ok"] is False
    assert verification["checks"]["manifest_content_hash"] is False


def test_verify_detects_database_tamper(tmp_path: Path, core, agent_a):
    import sqlite3

    _retain(core, agent_a, "one")
    _retain(core, agent_a, "two")
    result = create_backup(core.root, tmp_path / "backups")
    db = Path(result["backup_dir"]) / "database" / "synmory.db"
    conn = sqlite3.connect(str(db))
    try:
        conn.execute("DELETE FROM records WHERE id IN (SELECT id FROM records LIMIT 1)")
        conn.execute("DELETE FROM events")
        conn.commit()
    finally:
        conn.close()
    verification = verify_backup(Path(result["backup_dir"]))
    assert verification["ok"] is False


def test_verify_detects_missing_and_extra_files(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    _ensure_config(core.root)
    result = create_backup(core.root, tmp_path / "backups")
    backup_dir = Path(result["backup_dir"])
    config = backup_dir / "config" / "synmory.json"
    config.unlink()
    (backup_dir / "diagnostics" / "rogue.txt").write_text("x", encoding="ascii")
    verification = verify_backup(backup_dir)
    assert verification["ok"] is False
    assert "config/synmory.json" in verification["checks"]["files_missing"]
    assert "diagnostics/rogue.txt" in verification["checks"]["files_unexpected"]


def test_restore_refuses_non_empty_target(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    result = create_backup(core.root, tmp_path / "backups")
    target = tmp_path / "busy"
    target.mkdir(parents=True)
    (target / "something.txt").write_text("x", encoding="ascii")
    with pytest.raises(StorageError, match="not empty"):
        restore_backup(Path(result["backup_dir"]), target)
    # explicit overwrite is the only escape hatch
    restored = restore_backup(Path(result["backup_dir"]), target, overwrite=True)
    assert restored["verified"] is True


def test_restore_refuses_unverified_backup(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    result = create_backup(core.root, tmp_path / "backups")
    backup_dir = Path(result["backup_dir"])
    db = backup_dir / "database" / "synmory.db"
    db.write_bytes(b"corrupted")
    with pytest.raises(StorageError, match="verification failed"):
        restore_backup(backup_dir, tmp_path / "restored")


def test_backup_inside_data_root_is_refused(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    with pytest.raises(DataDirError, match="must not be inside"):
        create_backup(core.root, core.root / "backups")


def test_restore_inside_backup_dir_is_refused(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    result = create_backup(core.root, tmp_path / "backups")
    backup_dir = Path(result["backup_dir"])
    with pytest.raises(DataDirError, match="backup directory"):
        restore_backup(backup_dir, backup_dir / "nested")


def test_restored_store_is_usable(tmp_path: Path, core, agent_a, agent_b):
    rid = _retain(core, agent_a, "usable")["id"]
    result = create_backup(core.root, tmp_path / "backups")
    target = tmp_path / "restored"
    restore_backup(Path(result["backup_dir"]), target)
    from synmory.core import MemoryCore

    with MemoryCore.open(target, create=False) as reopened:
        _retain(reopened, agent_b, "after-restore")
        found = reopened.search(agent_b, "Safely restart", namespaces=["shared"])
        ids = [item["record"]["id"] for item in found["results"]]
        assert rid in ids
        assert reopened.status()["stats"]["records"] == 2


def test_backup_missing_database(tmp_path: Path, core):
    empty_root = tmp_path / "empty"
    empty_root.mkdir(parents=True)
    with pytest.raises(StorageError, match="no Synmory database"):
        create_backup(empty_root, tmp_path / "backups")


# --- stale wal-index after abrupt shutdown (2026-12-03 host reboot) ----------


def _checkpoint_then_crash(root: Path, tail_titles: list[str]) -> None:
    """Checkpoint, save the wal-index, write more records, then hard-kill.

    Runs in a subprocess so ``os._exit`` leaves the store exactly as a
    power cut would: every row committed (durable in main DB + WAL), but
    the on-disk wal-index (``-shm``) predates the final writes. A reader
    that trusts the stale wal-index would miss the WAL tail.
    """
    src = str(Path(__file__).resolve().parents[1] / "src")
    child = r"""
import os, shutil, sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
root = Path(sys.argv[2])
titles = sys.argv[3].split("|")
from synmory.core import MemoryCore
from synmory.identity import agent_actor

core = MemoryCore.open(root, create=False)
core.store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
db_dir = root / "database"
shutil.copy2(db_dir / "synmory.db-shm", root / "old-shm.bin")
actor = agent_actor("agent:crash", framework="pytest", model="deterministic")
for title in titles:
    core.retain(
        actor,
        "procedure",
        {
            "title": title,
            "steps": [{"action": "x"}],
            "expected_result": "ok",
            "tags": ["crash"],
        },
        namespace_id="shared",
        importance=0.8,
    )
os._exit(0)
"""
    completed = subprocess.run(
        [sys.executable, "-c", child, src, str(root), "|".join(tail_titles)],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    # Guarantee the r2 condition regardless of whether the OS flushed the
    # child's wal-index to disk: restore the saved 0-frame wal-index over
    # the grown WAL.
    db_dir = root / "database"
    shutil.copy2(root / "old-shm.bin", db_dir / "synmory.db-shm")


def test_backup_after_abrupt_shutdown_captures_wal_tail(tmp_path: Path, agent_a):
    """A power-cut store (stale -shm + grown WAL) must back up completely.

    Regression for the 2026-12-03 host reboot during the CM-41 soak:
    ``create_backup`` opened the source read-only (``?mode=ro``); a WAL
    store whose wal-index had not been flushed after an abrupt shutdown
    could then yield a phantom empty backup instead of the committed rows.
    The source must be opened with WAL recovery.
    """
    from synmory.core import MemoryCore

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    for note in ("a", "b", "c"):
        _retain(core, agent_a, note)
    core.close()

    _checkpoint_then_crash(root, ["tail-1", "tail-2"])

    # Direct proof: the recovery-capable open sees every committed row.
    db_dir = root / "database"
    conn = open_wal_database(db_dir / "synmory.db")
    try:
        rows = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    finally:
        conn.close()
    assert rows == 5

    result = create_backup(root, tmp_path / "backups")
    assert result["verified"] is True
    assert result["counts"]["records"] == 5
    verification = verify_backup(Path(result["backup_dir"]))
    assert verification["ok"] is True
    assert verification["checks"]["counts_match"] is True
