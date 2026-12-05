"""Phase 3 (P3-5): lifecycle, retention, and deletion execution (CM-24).

Spec §15.5 (privacy and deletion) and the CM-24 deletion design:
tombstones, erasure levels, the deletion ledger, dependent invalidation,
retention enforcement, and restore-time deletion replay.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from synmory.backup import create_backup, restore_backup
from synmory.canonical import content_hash
from synmory.core import MemoryCore
from synmory.derivation import DERIVED_FROM
from synmory.errors import AuthorizationError, ConflictError, SchemaError
from synmory.identity import Actor, human_actor
from synmory.schema import LIFECYCLE_TRANSITIONS

PAST = "2000-01-01T00:00:00Z"
FUTURE = "2099-01-01T00:00:00Z"
NOW = "2026-12-02T00:00:00Z"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resign_after_ledger(backup_dir: Path, core) -> None:
    """Re-sign the manifest after overwriting deletion-ledger.json.

    Simulates a TOCTOU backup where the ledger read happened after the DB
    snapshot; restore replay must reconcile the gap.
    """
    manifest_path = backup_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ledger_path = backup_dir / "deletion-ledger.json"
    for entry in manifest["files"]:
        if entry["path"] == "deletion-ledger.json":
            entry["bytes"] = ledger_path.stat().st_size
            entry["sha256"] = _sha256_file(ledger_path)
    rows = core.store.deletion_rows()
    manifest["deletion_ledger"] = {
        "rows": len(rows),
        "latest_ts": max((str(r["ts"]) for r in rows), default=None),
    }
    body = {k: v for k, v in manifest.items() if k != "content_hash"}
    manifest["content_hash"] = content_hash(body)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


@pytest.fixture()
def owner_actor() -> Actor:
    return human_actor("human:lifecycle")


@pytest.fixture()
def no_write_actor() -> Actor:
    return Actor(
        id="agent:no-write",
        kind="agent",
        permissions=frozenset({"memory.read", "memory.search"}),
    )


def _derived(core, actor, source_id: str, text: str) -> str:
    return core.retain(
        actor,
        "observation",
        {"text": text},
        namespace_id="shared",
        derivation={
            "reproducibility": "best_effort",
            "input_refs": [source_id],
            "pipeline_version": "test",
        },
    )["id"]


# --- retention classes and validation ----------------------------------------


def test_retain_rejects_permanent_with_expiry(core, agent_a):
    with pytest.raises(SchemaError):
        core.retain(
            agent_a,
            "semantic",
            {"text": "x"},
            namespace_id="shared",
            retention_class="permanent",
            expires_at=FUTURE,
        )


def test_retain_rejects_legal_hold_with_expiry(core, agent_a):
    with pytest.raises(SchemaError):
        core.retain(
            agent_a,
            "semantic",
            {"text": "x"},
            namespace_id="shared",
            retention_class="legal_hold",
            expires_at=FUTURE,
        )


def test_retain_rejects_unknown_retention_class(core, agent_a):
    with pytest.raises(SchemaError):
        core.retain(
            agent_a,
            "semantic",
            {"text": "x"},
            namespace_id="shared",
            retention_class="forever_and_a_day",
        )


def test_retain_rejects_bad_expiry_timestamp(core, agent_a):
    with pytest.raises(SchemaError):
        core.retain(
            agent_a,
            "semantic",
            {"text": "x"},
            namespace_id="shared",
            retention_class="ephemeral",
            expires_at="not-a-timestamp",
        )


def test_retention_block_stored_on_envelope(core, agent_a):
    rid = core.retain(
        agent_a,
        "semantic",
        {"text": "x"},
        namespace_id="shared",
        retention_class="long",
        expires_at=FUTURE,
    )["id"]
    doc = core.store.get_record(rid)
    assert doc["retention"]["retention_class"] == "long"
    assert doc["retention"]["expires_at"] == FUTURE
    # denormalized column for expiry queries
    assert core.store._conn.execute(
        "SELECT expires_at FROM records WHERE id = ?", (rid,)
    ).fetchone()[0] == FUTURE


# --- retention enforcement ----------------------------------------------------


def test_enforce_retention_tombstones_expired_keeps_permanent(core, agent_a):
    expired = core.retain(
        agent_a,
        "semantic",
        {"text": "expired"},
        namespace_id="shared",
        retention_class="ephemeral",
        expires_at=PAST,
    )["id"]
    permanent = core.retain(
        agent_a,
        "semantic",
        {"text": "keep"},
        namespace_id="shared",
        retention_class="permanent",
    )["id"]
    result = core.enforce_retention(now=NOW)
    assert result["expired"] == 1
    assert core.store.get_record(expired) is None
    assert core.store.get_record(permanent) is not None


def test_expired_record_visible_until_enforced(core, agent_a):
    rid = core.retain(
        agent_a,
        "semantic",
        {"text": "temp"},
        namespace_id="shared",
        retention_class="ephemeral",
        expires_at=PAST,
    )["id"]
    # expiry is enforced by the sweep, not eagerly at write time
    assert core.store.get_record(rid) is not None
    core.enforce_retention(now=NOW)
    assert core.store.get_record(rid) is None


def test_enforce_retention_idempotent(core, agent_a):
    core.retain(
        agent_a,
        "semantic",
        {"text": "gone"},
        namespace_id="shared",
        retention_class="ephemeral",
        expires_at=PAST,
    )
    core.enforce_retention(now=NOW)
    again = core.enforce_retention(now=NOW)
    assert again["expired"] == 0


def test_expiry_writes_ledger_and_event(core, agent_a):
    rid = core.retain(
        agent_a,
        "semantic",
        {"text": "expiry"},
        namespace_id="shared",
        retention_class="ephemeral",
        expires_at=PAST,
    )["id"]
    root = core._resolve_root(rid)
    core.enforce_retention(now=NOW)
    rows = core.store.deletion_rows()
    assert len(rows) == 1
    assert rows[0]["root_id"] == root
    assert rows[0]["reason"] == "retention expiry"
    # the event chain carries the expiry event
    ops = core.store.events_since(0, 10000)
    assert any(e["op"] == "memory_retention_expiry" for e in ops)


# --- lifecycle transitions ----------------------------------------------------


def test_transition_active_to_stale(core, agent_a):
    rid = core.retain(agent_a, "semantic", {"text": "t"}, namespace_id="shared")["id"]
    result = core.transition(agent_a, rid, "stale", reason="old")
    assert result["from_state"] == "active"
    assert result["to_state"] == "stale"
    assert core.store.get_record(rid)["lifecycle"] == "stale"


def test_transition_blocks_pending_deletion(core, agent_a):
    rid = core.retain(agent_a, "semantic", {"text": "t"}, namespace_id="shared")["id"]
    with pytest.raises(SchemaError):
        core.transition(agent_a, rid, "pending_deletion")


def test_transition_blocks_illegal_move(core, agent_a):
    rid = core.retain(agent_a, "semantic", {"text": "t"}, namespace_id="shared")["id"]
    # active -> superseded is not an allowed transition
    with pytest.raises(ConflictError):
        core.transition(agent_a, rid, "superseded")


def test_transition_same_state_is_conflict(core, agent_a):
    rid = core.retain(agent_a, "semantic", {"text": "t"}, namespace_id="shared")["id"]
    with pytest.raises(ConflictError):
        core.transition(agent_a, rid, "active")


def test_transition_records_event(core, agent_a):
    rid = core.retain(agent_a, "semantic", {"text": "t"}, namespace_id="shared")["id"]
    core.transition(agent_a, rid, "archived", reason="cleanup")
    ops = core.store.events_since(0, 10000)
    events = [e for e in ops if e["op"] == "memory_lifecycle_transition"]
    assert events and events[-1]["payload"]["to_state"] == "archived"


def test_transition_requires_write_permission(core, agent_a, no_write_actor):
    rid = core.retain(agent_a, "semantic", {"text": "t"}, namespace_id="shared")["id"]
    with pytest.raises(AuthorizationError):
        core.transition(no_write_actor, rid, "stale")


# --- deletion request ---------------------------------------------------------


def test_delete_request_tombstones_record(core, agent_a, owner_actor):
    rid = core.retain(agent_a, "semantic", {"text": "doomed"}, namespace_id="shared")[
        "id"
    ]
    receipt = core.delete_request(owner_actor, rid, reason="cleanup", erasure_level=1)
    assert receipt["status"] == "deleted"
    assert core.store.get_record(rid) is None
    # gone from search and status counts
    found = core.search(agent_a, "doomed", namespaces=["shared"])
    assert all(item["record"]["id"] != rid for item in found["results"])


def test_delete_request_requires_human_admin(core, agent_a):
    rid = core.retain(agent_a, "semantic", {"text": "x"}, namespace_id="shared")["id"]
    with pytest.raises(AuthorizationError):
        core.delete_request(agent_a, rid, reason="nope")


def test_delete_request_requires_reason(core, agent_a, owner_actor):
    rid = core.retain(agent_a, "semantic", {"text": "x"}, namespace_id="shared")["id"]
    with pytest.raises(SchemaError):
        core.delete_request(owner_actor, rid, reason="   ")


def test_delete_erasure_claims(core, agent_a, owner_actor):
    claims = {}
    for level in (0, 1, 2):
        rid = core.retain(
            agent_a, "semantic", {"text": f"lvl{level}"}, namespace_id="shared"
        )["id"]
        receipt = core.delete_request(
            owner_actor, rid, reason="r", erasure_level=level
        )
        claims[level] = receipt["erasure_claim"]
    assert claims[0] == "hidden_from_all_reads"
    assert claims[1] == "content_erased_live"
    assert claims[2] == "content_and_history_erased_live"


def test_delete_l1_overwrites_doc_with_erasure_envelope(core, agent_a, owner_actor):
    rid = core.retain(agent_a, "semantic", {"text": "secret"}, namespace_id="shared")[
        "id"
    ]
    core.delete_request(owner_actor, rid, reason="r", erasure_level=1)
    # the doc cell is now the erasure envelope, not the original payload
    row = core.store._conn.execute(
        "SELECT doc FROM records WHERE id = ?", (rid,)
    ).fetchone()
    doc = json.loads(row["doc"])
    assert doc["payload"] == {}
    assert "erased" in doc["extensions"]
    # FTS parity holds (recovery readiness)
    assert core.store.recovery_report()["ok"] is True


def test_delete_receipt_complete_erasure_without_backups(core, agent_a, owner_actor):
    rid = core.retain(agent_a, "semantic", {"text": "x"}, namespace_id="shared")["id"]
    receipt = core.delete_request(owner_actor, rid, reason="r", erasure_level=1)
    assert receipt["complete_erasure"] is True
    assert receipt["recoverable_until"] == []


def test_delete_receipt_pending_when_backup_predates(
    core, agent_a, owner_actor, tmp_path
):
    rid = core.retain(agent_a, "semantic", {"text": "x"}, namespace_id="shared")["id"]
    create_backup(core.root, tmp_path / "backups")
    receipt = core.delete_request(owner_actor, rid, reason="r", erasure_level=1)
    assert receipt["complete_erasure"] is False
    assert len(receipt["recoverable_until"]) == 1
    assert receipt["recoverable_until"][0]["note"]


# --- dependent invalidation ---------------------------------------------------


def test_delete_marks_derivation_dependents_stale(core, agent_a, owner_actor):
    src = core.retain(agent_a, "semantic", {"text": "evidence"}, namespace_id="shared")[
        "id"
    ]
    dep = _derived(core, agent_a, src, "a conclusion")
    receipt = core.delete_request(owner_actor, src, reason="r", erasure_level=0)
    assert dep in receipt["stale_dependents"]
    assert core.store.get_record(dep)["lifecycle"] == "stale"


def test_delete_disputes_relation_neighbors(core, agent_a, owner_actor):
    victim = core.retain(agent_a, "semantic", {"text": "gone"}, namespace_id="shared")[
        "id"
    ]
    neighbor = core.retain(agent_a, "semantic", {"text": "stays"}, namespace_id="shared")[
        "id"
    ]
    core.relate(agent_a, victim, neighbor, "supports")
    receipt = core.delete_request(owner_actor, victim, reason="r", erasure_level=0)
    assert neighbor in receipt["invalidated_dependents"]
    assert core.store.get_record(neighbor)["lifecycle"] == "disputed"


def test_delete_receipt_never_reveals_deleted_payload(core, agent_a, owner_actor):
    rid = core.retain(agent_a, "semantic", {"text": "top secret"}, namespace_id="shared")[
        "id"
    ]
    receipt = core.delete_request(owner_actor, rid, reason="r", erasure_level=1)
    blob = json.dumps(receipt)
    assert "top secret" not in blob


# --- status and pending erasures ----------------------------------------------


def test_status_includes_deletion_block(core, agent_a, owner_actor):
    rid = core.retain(agent_a, "semantic", {"text": "x"}, namespace_id="shared")["id"]
    core.delete_request(owner_actor, rid, reason="r", erasure_level=0)
    status = core.status()
    assert status["deletion"]["ledger_rows"] == 1
    assert status["deletion"]["pending"]["pending_erasures"] == 0


def test_pending_erasures_tracks_predeletion_backups(
    core, agent_a, owner_actor, tmp_path
):
    rid = core.retain(agent_a, "semantic", {"text": "x"}, namespace_id="shared")["id"]
    create_backup(core.root, tmp_path / "backups")
    core.delete_request(owner_actor, rid, reason="r", erasure_level=1)
    pending = core.pending_erasures()
    assert pending["ledger_rows"] == 1
    assert pending["pending_erasures"] == 1
    assert pending["details"][0]["recoverable_backups"] == 1
    assert core.store.known_backups()


# --- backup ledger and restore replay -----------------------------------------


def test_backup_carries_deletion_ledger(core, agent_a, owner_actor, tmp_path):
    rid = core.retain(agent_a, "semantic", {"text": "x"}, namespace_id="shared")["id"]
    core.delete_request(owner_actor, rid, reason="r", erasure_level=1)
    result = create_backup(core.root, tmp_path / "backups")
    assert result["deletion_ledger"]["rows"] == 1
    backup_dir = Path(result["backup_dir"])
    assert (backup_dir / "deletion-ledger.json").exists()
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["deletion_ledger"]["rows"] == 1
    # the ledger file is digested into the manifest
    assert any(f["path"] == "deletion-ledger.json" for f in manifest["files"])


def test_restore_no_resurrection_when_backup_after_deletion(
    core, agent_a, owner_actor, tmp_path
):
    rid = core.retain(agent_a, "semantic", {"text": "x"}, namespace_id="shared")["id"]
    # delete first, then back up: the snapshot already reflects the tombstone
    receipt = core.delete_request(owner_actor, rid, reason="r", erasure_level=1)
    created = create_backup(core.root, tmp_path / "backups")
    target = tmp_path / "restored"
    restored = restore_backup(Path(created["backup_dir"]), target)
    assert restored["verified"] is True
    assert restored["deletions_replayed"] == 0  # already tombstoned in snapshot
    reopened = MemoryCore.open(target, create=False)
    try:
        assert reopened.store.get_record(rid) is None  # not resurrected
    finally:
        reopened.close()
    assert receipt["complete_erasure"] is True


def test_restore_replay_toctou_never_resurrects(core, agent_a, owner_actor, tmp_path):
    """A ledger row whose record is live in the snapshot must be replayed."""
    rid = core.retain(agent_a, "semantic", {"text": "toctou"}, namespace_id="shared")[
        "id"
    ]
    # backup while the record is live (empty ledger)
    created = create_backup(core.root, tmp_path / "backups")
    backup_dir = Path(created["backup_dir"])
    # delete after the snapshot; the live source's ledger now has the row
    core.delete_request(owner_actor, rid, reason="r", erasure_level=1)
    # simulate the TOCTOU: the backup's ledger is the current one, DB is old
    ledger_rows = core.store.deletion_rows()
    (backup_dir / "deletion-ledger.json").write_text(
        json.dumps({"rows": ledger_rows, "latest_ts": NOW}, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    _resign_after_ledger(backup_dir, core)
    # restore must replay the deletion and not resurrect the record
    target = tmp_path / "restored"
    restored = restore_backup(backup_dir, target)
    assert restored["deletions_replayed"] == 1
    assert restored["rows_replayed"] == 1
    assert restored["verified"] is True
    reopened = MemoryCore.open(target, create=False)
    try:
        assert reopened.store.get_record(rid) is None
    finally:
        reopened.close()


def test_restore_pre_ledger_backup_reports_none(core, agent_a, owner_actor, tmp_path):
    rid = core.retain(agent_a, "semantic", {"text": "x"}, namespace_id="shared")["id"]
    created = create_backup(core.root, tmp_path / "backups")
    backup_dir = Path(created["backup_dir"])
    # remove the ledger file and re-sign as a pre-ledger (v1) backup
    (backup_dir / "deletion-ledger.json").unlink()
    manifest_path = backup_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"] = [
        f for f in manifest["files"] if f["path"] != "deletion-ledger.json"
    ]
    manifest.pop("deletion_ledger", None)
    body = {k: v for k, v in manifest.items() if k != "content_hash"}
    manifest["content_hash"] = content_hash(body)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    target = tmp_path / "restored"
    restored = restore_backup(backup_dir, target)
    assert restored["deletions_replayed"] is None
    assert restored["verified"] is True


def test_restore_replay_counts_match_live(core, agent_a, owner_actor, tmp_path):
    core.retain(agent_a, "semantic", {"text": "a"}, namespace_id="shared")
    rid = core.retain(agent_a, "semantic", {"text": "b"}, namespace_id="shared")["id"]
    core.retain(agent_a, "semantic", {"text": "c"}, namespace_id="shared")
    created = create_backup(core.root, tmp_path / "backups")
    core.delete_request(owner_actor, rid, reason="r", erasure_level=1)
    backup_dir = Path(created["backup_dir"])
    (backup_dir / "deletion-ledger.json").write_text(
        json.dumps(
            {"rows": core.store.deletion_rows(), "latest_ts": NOW},
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    _resign_after_ledger(backup_dir, core)
    target = tmp_path / "restored"
    restored = restore_backup(backup_dir, target)
    # counts reflect the snapshot (3 records) minus the replayed row
    assert restored["counts"]["records"] == 3
    assert restored["rows_replayed"] == 1
    reopened = MemoryCore.open(target, create=False)
    try:
        assert reopened.status()["stats"]["records"] == 2
    finally:
        reopened.close()


# --- schema transition table sanity -------------------------------------------


def test_lifecycle_transitions_table_shape():
    # pending_deletion is terminal and reachable only via the deletion workflow
    assert LIFECYCLE_TRANSITIONS["pending_deletion"] == frozenset()
    assert "pending_deletion" not in LIFECYCLE_TRANSITIONS["active"]
    # superseded can only move to archived (it never returns to active)
    assert LIFECYCLE_TRANSITIONS["superseded"] == frozenset({"archived"})
    # archived can only go back to active
    assert LIFECYCLE_TRANSITIONS["archived"] == frozenset({"active"})
