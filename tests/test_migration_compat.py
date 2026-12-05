"""Phase 3 (P3-7): migration compatibility and mixed-version safety.

Spec §7.1 (schema compatibility contract): minor versions are additive and
1.0.0 records remain readable under Phase 3 code; unknown major versions are
rejected safely; ``required_features`` must be declared and a consumer that
lacks one rejects/quarantines with a structured error; schema migrations are
idempotent, restartable, and backed up first. Mixed-version clients are safe
via the local compatibility contract plus the strict sync-chain gate.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

from synmory.canonical import GENESIS_HASH, chain_hash, now_iso
from synmory.config import ensure_layout
from synmory.core import open_core
from synmory.errors import (
    SchemaError,
    StorageError,
    SyncChainError,
    UnsupportedRequiredFeature,
    UnsupportedSchemaVersion,
)
from synmory.identity import agent_actor
from synmory.ids import uuid7_str
from synmory.schema import (
    SCHEMA_VERSION,
    MemoryRecord,
    assert_schema_compatible,
    validate_record,
)
from synmory.storage import MIGRATIONS, Store
from synmory.sync import SyncEngine, SyncLedger

LEGACY_TS = "2026-12-01T00:00:00Z"
ENV = "env-p37"

_ALL_VERSIONS = [version for version, _ in MIGRATIONS]


# --- helpers to build pre-Phase-3 stores -------------------------------------


def _legacy_record(record_id: str, text: str) -> dict:
    """A 1.0.0-schema record as a Phase 1.1 client would have written it."""
    return MemoryRecord(
        id=record_id,
        record_type="semantic",
        namespace_id="shared",
        payload={"text": text},
        owner_id="agent:legacy",
        creator={
            "actor_id": "agent:legacy",
            "kind": "agent",
            "agent_id": "agent:legacy",
        },
        provenance={
            "actor_id": "agent:legacy",
            "agent_id": "agent:legacy",
            "operation_id": uuid7_str(),
        },
        epistemics={
            "claim_type": "factual",
            "confidence": 0.8,
            "authority": "agent_observed",
            "validation_state": "unvalidated",
        },
        schema_version="1.0.0",
        schema_uri="https://schemas.synmory.dev/synmory/record-envelope/1.0.0.json",
    ).to_dict()


def _build_old_store(data_root: Path, *, up_to: int = 2) -> tuple[Path, str]:
    """Create a data root whose database has migrations 1..up_to applied and
    one 1.0.0 record inserted the way the old write path did.

    Returns ``(db_path, record_id)``.
    """
    ensure_layout(data_root)
    db_path = data_root / "database" / "synmory.db"
    record_id = uuid7_str()
    doc = _legacy_record(record_id, "legacy content")
    conn = sqlite3.connect(str(db_path))
    try:
        for version, statements in MIGRATIONS:
            if version > up_to:
                break
            for statement in statements:
                conn.execute(statement)
            conn.execute(
                "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (version, LEGACY_TS),
            )
        conn.execute(
            """
            INSERT INTO records(
                id, record_type, namespace_id, owner_id, lifecycle, authority,
                confidence, revision, root_id, created_at, updated_at,
                search_text, doc, content_hash, deleted
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)
            """,
            (
                record_id,
                "semantic",
                "shared",
                "agent:legacy",
                "active",
                "agent_observed",
                0.8,
                1,
                record_id,
                LEGACY_TS,
                LEGACY_TS,
                "semantic legacy content",
                json.dumps(doc),
                doc["integrity"]["content_hash"],
            ),
        )
        conn.execute(
            "INSERT INTO records_fts(record_id, namespace_id, title, body) "
            "VALUES (?,?,?,?)",
            (record_id, "shared", "", "semantic legacy content"),
        )
        conn.commit()
    finally:
        conn.close()
    return db_path, record_id


def _chain_ops(client_id: str, payload: dict, *, schema_version: str) -> list[dict]:
    """A valid hash-chained outbox batch stamped with ``schema_version``."""
    body = {
        "op_id": uuid7_str(),
        "seq": 1,
        "environment_id": ENV,
        "client_id": client_id,
        "agent_id": "agent-a",
        "runtime_id": "runtime-1",
        "namespace_id": "shared",
        "op_type": "memory_retain",
        "target_record_id": None,
        "base_revision": None,
        "schema_version": schema_version,
        "payload": {"record_type": "semantic", "payload": payload},
        "created_at": now_iso(),
        "idempotency_key": uuid7_str(),
        "authorization_context": {},
    }
    digest = chain_hash(GENESIS_HASH, body)
    return [{**body, "prev_hash": GENESIS_HASH, "hash": digest}]


# --- upgrade path ------------------------------------------------------------


def test_upgrade_applies_pending_migrations(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    _build_old_store(data_root, up_to=2)
    core = open_core(data_root)
    try:
        assert core.store.applied_migrations == [v for v in _ALL_VERSIONS if v > 2]
        versions = core.store.conn.execute(
            "SELECT version FROM schema_migrations ORDER BY version"
        ).fetchall()
        assert [row[0] for row in versions] == _ALL_VERSIONS
        cols = {
            row[1] for row in core.store.conn.execute("PRAGMA table_info(records)")
        }
        assert {"valid_from", "valid_until", "deleted_at", "expires_at"} <= cols
        tables = {
            row[0]
            for row in core.store.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert "deletions" in tables
        assert "retrieval_feedback" in tables
        assert "consolidation_queue" in tables
    finally:
        core.close()


def test_upgrade_backs_up_before_migrating(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    db_path, _ = _build_old_store(data_root, up_to=2)
    core = open_core(data_root)
    try:
        backups_root = tmp_path / "data-backups"
        assert backups_root.is_dir()
        backup_dirs = sorted(backups_root.iterdir())
        assert len(backup_dirs) == 1
        backup_dir = backup_dirs[0]
        receipt = json.loads(
            (backup_dir / "receipt.json").read_text(encoding="utf-8")
        )
        assert receipt["pending_versions"] == [v for v in _ALL_VERSIONS if v > 2]
        assert receipt["source_db"] == str(db_path)
        # The snapshot is the pre-upgrade state: old migrations only, one row.
        snap = sqlite3.connect(str(backup_dir / "synmory.db"))
        try:
            assert snap.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall() == [(1,), (2,)]
            assert snap.execute("SELECT COUNT(*) FROM records").fetchone()[0] == 1
        finally:
            snap.close()
    finally:
        core.close()


def test_upgrade_idempotent_on_reopen(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    _build_old_store(data_root, up_to=2)
    first = open_core(data_root)
    assert first.store.applied_migrations == [v for v in _ALL_VERSIONS if v > 2]
    first.close()
    second = open_core(data_root)
    try:
        assert second.store.applied_migrations == []
    finally:
        second.close()
    # No second backup was taken.
    assert len(list((tmp_path / "data-backups").iterdir())) == 1


def test_upgrade_restartable_after_partial(tmp_path: Path) -> None:
    # Simulate a crash between migration 3 and migration 4.
    data_root = tmp_path / "data"
    _build_old_store(data_root, up_to=3)
    core = open_core(data_root)
    try:
        assert core.store.applied_migrations == [v for v in _ALL_VERSIONS if v > 3]
        receipt = json.loads(
            (
                sorted((tmp_path / "data-backups").iterdir())[0] / "receipt.json"
            ).read_text(encoding="utf-8")
        )
        assert receipt["pending_versions"] == [v for v in _ALL_VERSIONS if v > 3]
    finally:
        core.close()


def test_1_0_0_record_readable_under_phase3(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    _db, record_id = _build_old_store(data_root, up_to=2)
    core = open_core(data_root)
    agent = agent_actor("agent:p37", namespaces=frozenset({"shared"}))
    try:
        doc = core.store.get_record(record_id)
        assert doc is not None
        assert doc["schema_version"] == "1.0.0"
        # The compatibility gate accepts it: same major, no required features.
        validate_record(doc)
        # Retrieval finds it and the backfill healed the dedupe column.
        found = core.search(agent, "legacy content", namespaces=["shared"])
        assert any(r["record"]["id"] == record_id for r in found["results"])
        payload_hash = core.store.conn.execute(
            "SELECT payload_hash FROM records WHERE id = ?", (record_id,)
        ).fetchone()[0]
        assert payload_hash is not None
    finally:
        core.close()


def test_fresh_store_takes_no_upgrade_backup(tmp_path: Path) -> None:
    core = open_core(tmp_path / "data")
    try:
        assert core.store.applied_migrations == _ALL_VERSIONS
    finally:
        core.close()
    assert not (tmp_path / "data-backups").exists()


def test_db_without_migration_record_refused(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    ensure_layout(data_root)
    db_path = data_root / "database" / "synmory.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE records (id TEXT PRIMARY KEY)")
    conn.commit()
    conn.close()
    with pytest.raises(StorageError, match="unverifiable"):
        open_core(data_root)


# --- schema compatibility contract -------------------------------------------


def test_unknown_major_rejected() -> None:
    with pytest.raises(UnsupportedSchemaVersion):
        assert_schema_compatible("2.0.0")
    doc = _legacy_record(uuid7_str(), "x")
    doc["schema_version"] = "2.0.0"
    with pytest.raises(UnsupportedSchemaVersion):
        validate_record(doc)


def test_minor_versions_accepted() -> None:
    # Same major, any minor: additive contract (1.0.0 history and a future
    # 1.9.0 are both consumable as long as no required feature is declared).
    assert_schema_compatible("1.0.0")
    assert_schema_compatible("1.9.0")


def test_required_feature_quarantine(tmp_path: Path) -> None:
    core = open_core(tmp_path / "data")
    agent = agent_actor("agent:p37", namespaces=frozenset({"shared"}))
    try:
        with pytest.raises(UnsupportedRequiredFeature):
            core.retain(
                agent,
                "semantic",
                {"text": "x"},
                namespace_id="shared",
                required_features=["synmory.future.thing"],
            )
        # A supported feature is accepted and stored on the envelope.
        out = core.retain(
            agent,
            "semantic",
            {"text": "y"},
            namespace_id="shared",
            required_features=["synmory.cognitive.families"],
        )
        doc = core.store.get_record(out["id"])
        assert doc["required_features"] == ["synmory.cognitive.families"]
    finally:
        core.close()


# --- mixed-version clients (sync gate) ---------------------------------------


def test_sync_rejects_foreign_schema_version(tmp_path: Path) -> None:
    core = open_core(tmp_path / "data")
    ledger = SyncLedger(tmp_path / "sync" / "ledger.db")
    engine = SyncEngine(core, ledger, environment_id=ENV)
    try:
        ops = _chain_ops("client-legacy", {"text": "old"}, schema_version="1.0.0")
        with pytest.raises(SyncChainError, match="unsupported schema_version"):
            engine.push("client-legacy", ops)
        # Nothing was applied.
        assert core.store.stats()["records"] == 0
    finally:
        engine.close()
        core.close()


def test_sync_accepts_current_schema_version(tmp_path: Path) -> None:
    core = open_core(tmp_path / "data")
    ledger = SyncLedger(tmp_path / "sync" / "ledger.db")
    engine = SyncEngine(core, ledger, environment_id=ENV)
    try:
        ops = _chain_ops(
            "client-current", {"text": "new"}, schema_version=SCHEMA_VERSION
        )
        result = engine.push("client-current", ops)
        assert result["ok"] is True
        assert core.store.stats()["records"] == 1
    finally:
        engine.close()
        core.close()


# --- concurrent and half-upgraded stores (24 h soak CM-41 findings) ----------


def test_concurrent_first_open_migration_converges(tmp_path: Path) -> None:
    """Concurrent first opens of an old store must all succeed.

    Reproduces the failed 24 h soak (CM-41): hourly crash bursts opened the
    store with three concurrent writer subprocesses while a migration was
    pending. The losers of the race used to die with
    ``duplicate column name`` (non-idempotent ALTER) or FileExistsError on
    the pre-upgrade backup directory (exists()/mkdir race).
    """
    data_root = tmp_path / "data"
    _build_old_store(data_root, up_to=1)

    cores: list = []
    errors: list[str] = []

    def _open(index: int) -> None:
        try:
            cores.append(open_core(data_root))
        except Exception as exc:  # a racing open must never raise
            errors.append(f"open {index}: {exc!r}")

    threads = [threading.Thread(target=_open, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)

    assert errors == []
    try:
        assert len(cores) == 3
        for core in cores:
            versions = core.store.conn.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
            assert [row[0] for row in versions] == _ALL_VERSIONS
        # Exactly one process inserted markers; the others observed the work.
        pending = tuple(v for v in _ALL_VERSIONS if v > 1)
        applied = [tuple(core.store.applied_migrations) for core in cores]
        assert sum(1 for a in applied if a == pending) == 1
        # Every open that saw pending migrations took its own backup dir.
        backups_root = tmp_path / "data-backups"
        receipt_dirs = [p for p in backups_root.iterdir() if p.is_dir()]
        assert all((p / "receipt.json").exists() for p in receipt_dirs)
        assert 1 <= len(receipt_dirs) <= 3
    finally:
        for core in cores:
            core.close()


def test_migrate_heals_missing_marker(tmp_path: Path) -> None:
    """DDL that landed without its marker heals instead of raising."""
    data_root = tmp_path / "data"
    db_path, _ = _build_old_store(data_root, up_to=1)
    # Simulate a half-upgrade: v2's DDL is present, its marker is not.
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("ALTER TABLE records ADD COLUMN payload_hash TEXT")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS records_payload "
            "ON records(payload_hash, namespace_id, deleted)"
        )
        conn.commit()
    finally:
        conn.close()
    core = open_core(data_root)
    try:
        assert core.store.applied_migrations == _ALL_VERSIONS[1:]
        versions = core.store.conn.execute(
            "SELECT version FROM schema_migrations ORDER BY version"
        ).fetchall()
        assert [row[0] for row in versions] == _ALL_VERSIONS
        # The backfill healed the marker-less column on open.
        healed = core.store.conn.execute(
            "SELECT COUNT(*) FROM records WHERE payload_hash IS NOT NULL"
        ).fetchone()[0]
        assert healed == 1
    finally:
        core.close()


def test_pre_upgrade_backup_collision_uses_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A taken backup directory name must fall back, never FileExistsError."""
    import synmory.storage as storage_mod

    data_root = tmp_path / "data"
    db_path, _ = _build_old_store(data_root, up_to=1)
    # Pin the clock so the stamp is deterministic and collides below.
    fixed = datetime(2026, 12, 2, 14, 16, 52, tzinfo=timezone.utc)

    class _FixedDatetime:
        @staticmethod
        def now(tz=None):
            return fixed

    monkeypatch.setattr(storage_mod, "datetime", _FixedDatetime)
    backups_root = tmp_path / "data-backups"
    (backups_root / "pre-upgrade-20261202T141652Z").mkdir(parents=True)

    store = Store(db_path)  # init backup must already have fallen back
    try:
        first = store._pre_upgrade_backup([2])
        second = store._pre_upgrade_backup([2])
        assert first != second
        for directory in (first, second):
            assert (directory / "receipt.json").exists()
            assert (directory / "synmory.db").exists()
        # Three real backup directories (the open's + two explicit calls),
        # each with a receipt; the pre-created colliding dir has none.
        dirs = [p for p in backups_root.iterdir() if p.is_dir()]
        receipted = [p for p in dirs if (p / "receipt.json").exists()]
        assert len(receipted) == 3
    finally:
        store.close()
