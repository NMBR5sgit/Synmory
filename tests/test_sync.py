"""Sync engine tests (spec §12.4–12.7, Phase 2 section P2-1).

Covers: chain validation, idempotent replay, optimistic concurrency with
conflict records (never last-write-wins), change-stream cursors with
paging and checksums, crash-window recovery, and unmet-precondition retry.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from synmory.canonical import GENESIS_HASH, chain_hash, now_iso
from synmory.core import open_core
from synmory.errors import SyncChainError, SynmoryError
from synmory.identity import agent_actor
from synmory.ids import uuid7_str
from synmory.schema import SCHEMA_VERSION, MemoryRecord
from synmory.sync import SyncEngine, SyncLedger

ENV = "env-test"


@pytest.fixture()
def engine(tmp_path: Path) -> SyncEngine:
    core = open_core(tmp_path / "data")
    ledger = SyncLedger(tmp_path / "sync" / "ledger.db")
    instance = SyncEngine(core, ledger, environment_id=ENV)
    try:
        yield instance
    finally:
        instance.close()


def build_ops(
    client_id: str,
    specs: list[dict],
    *,
    env_id: str = ENV,
    start_seq: int = 1,
    start_hash: str = GENESIS_HASH,
) -> list[dict]:
    """Build a valid hash-chained outbox batch from lightweight specs."""
    ops = []
    for spec in specs:
        body = {
            "op_id": spec.get("op_id", uuid7_str()),
            "seq": start_seq,
            "environment_id": env_id,
            "client_id": client_id,
            "agent_id": spec.get("agent_id", "agent-a"),
            "runtime_id": "runtime-1",
            "namespace_id": spec.get("namespace_id", "shared"),
            "op_type": spec.get("op_type", "memory_retain"),
            "target_record_id": spec.get("target_record_id"),
            "base_revision": spec.get("base_revision"),
            "schema_version": SCHEMA_VERSION,
            "payload": spec.get("payload", {}),
            "created_at": now_iso(),
            "idempotency_key": spec.get("idempotency_key", uuid7_str()),
            "authorization_context": {},
        }
        digest = chain_hash(start_hash, body)
        ops.append({**body, "prev_hash": start_hash, "hash": digest})
        start_seq += 1
        start_hash = digest
    return ops


def retain_spec(payload: dict, record_type: str = "semantic", **kw) -> dict:
    spec = {
        "op_type": "memory_retain",
        "payload": {"record_type": record_type, "payload": payload},
    }
    spec.update(kw)
    return spec


def actor_for(engine: SyncEngine, agent_id: str) -> object:
    return agent_actor(agent_id, namespaces=frozenset({"shared"}))


def insert_known_record(
    engine: SyncEngine, record_id: str, payload: dict, actor_id: str = "agent-a"
) -> dict:
    """Insert a record with a known id, simulating another client's write."""
    doc = MemoryRecord(
        id=record_id,
        record_type="semantic",
        namespace_id="shared",
        payload=payload,
        owner_id=actor_id,
        creator={"actor_id": actor_id, "kind": "agent", "agent_id": actor_id},
        provenance={
            "actor_id": actor_id,
            "agent_id": actor_id,
            "operation_id": uuid7_str(),
            "method": "test_helper",
        },
        epistemics={
            "claim_type": "factual",
            "confidence": 0.9,
            "authority": "established",
            "validation_state": "validated",
        },
    ).to_dict()
    engine.core.store.insert_record(doc, actor_id=actor_id)
    return doc


# --- application and change stream ------------------------------------------

def test_retain_applies_and_appears_in_change_stream(engine: SyncEngine) -> None:
    ops = build_ops("client-a", [retain_spec({"text": "hello"})])
    result = engine.push("client-a", ops)
    assert result["ok"] is True
    op_result = result["results"][0]
    assert op_result["status"] == "applied"
    record_id = op_result["record_id"]
    assert record_id

    doc = engine.core.store.get_record(record_id)
    assert doc is not None
    assert doc["payload"] == {"text": "hello"}
    assert doc["provenance"]["operation_id"] == ops[0]["op_id"]

    stream = engine.changes_since()
    assert stream["count"] == 1
    event = stream["events"][0]
    assert event["op"] == "memory_retain"
    assert event["record_id"] == record_id
    assert event["record_summary"]["id"] == record_id
    assert event["record_summary"]["payload_hash"]
    assert stream["server_checkpoint"]["seq"] == 1
    assert stream["has_more"] is False
    assert stream["batch_checksum"]


def test_change_stream_paging_with_cursor(engine: SyncEngine) -> None:
    specs = [retain_spec({"text": f"n{i}"}) for i in range(5)]
    engine.push("client-a", build_ops("client-a", specs))

    seen = []
    cursor = None
    pages = 0
    while True:
        page = engine.changes_since(cursor=cursor, limit=2)
        assert page["batch_checksum"]
        for event in page["events"]:
            seen.append((event["seq"], event["hash"]))
        if page["has_more"]:
            assert page["next_cursor"]
            cursor = page["next_cursor"]
            pages += 1
        else:
            break
        if pages > 10:
            raise AssertionError("cursor paging did not terminate")

    assert [seq for seq, _ in seen] == [1, 2, 3, 4, 5]
    # Chain linkage across pages: each event's prev_hash is the prior hash.
    prev = GENESIS_HASH
    for seq, event_hash in seen:
        page = engine.changes_since(limit=1000)
        event = next(e for e in page["events"] if e["seq"] == seq)
        assert event["prev_hash"] == prev
        prev = event_hash
    # Same cursor and window produce the same checksum (completeness proof).
    first = engine.changes_since(limit=2)
    second = engine.changes_since(limit=2)
    assert first["batch_checksum"] == second["batch_checksum"]


# --- idempotency -------------------------------------------------------------

def test_duplicate_batch_returns_original_results(engine: SyncEngine) -> None:
    ops = build_ops("client-a", [retain_spec({"text": "once"})])
    first = engine.push("client-a", ops)
    record_id = first["results"][0]["record_id"]

    replay = engine.push("client-a", ops)
    op_result = replay["results"][0]
    assert op_result["status"] == "duplicate"
    assert op_result["duplicate"] is True
    assert op_result["original_status"] == "applied"
    assert op_result["record_id"] == record_id

    # No second record was created.
    assert engine.core.store.latest_event()["seq"] == 1


def test_single_op_replay_returns_original_result(engine: SyncEngine) -> None:
    ops = build_ops("client-a", [retain_spec({"text": "solo"})])
    first = engine.push("client-a", ops)
    record_id = first["results"][0]["record_id"]

    # Re-push only the first op (server-side idempotency, §12.5).
    replay = engine.push("client-a", [ops[0]])
    assert replay["results"][0]["status"] == "duplicate"
    assert replay["results"][0]["record_id"] == record_id


# --- chain validation ---------------------------------------------------------

def test_tampered_payload_rejects_batch(engine: SyncEngine) -> None:
    ops = build_ops("client-a", [retain_spec({"text": "x"})])
    ops[0]["payload"]["payload"]["text"] = "tampered"
    with pytest.raises(SyncChainError):
        engine.push("client-a", ops)


def test_sequence_gap_rejects_batch(engine: SyncEngine) -> None:
    ops = build_ops("client-a", [retain_spec({"text": "x"})])
    ops[0]["seq"] = 5
    with pytest.raises(SyncChainError, match="sequence gap"):
        engine.push("client-a", ops)


def test_cross_environment_push_rejected(engine: SyncEngine) -> None:
    ops = build_ops("client-a", [retain_spec({"text": "x"})], env_id="other-env")
    with pytest.raises(SyncChainError, match="environment_id"):
        engine.push("client-a", ops)


def test_client_id_mismatch_rejected(engine: SyncEngine) -> None:
    ops = build_ops("client-a", [retain_spec({"text": "x"})])
    ops[0]["client_id"] = "client-b"
    with pytest.raises(SyncChainError, match="client_id"):
        engine.push("client-a", ops)


def test_batch_is_all_or_nothing_on_chain_break(engine: SyncEngine) -> None:
    ops = build_ops(
        "client-a",
        [retain_spec({"text": "ok"}), retain_spec({"text": "bad"})],
    )
    ops[1]["payload"]["payload"]["text"] = "tampered"
    with pytest.raises(SyncChainError):
        engine.push("client-a", ops)
    # The valid first op was not applied either.
    assert engine.core.store.latest_event() is None


# --- conflicts (never last-write-wins) ----------------------------------------

def test_concurrent_revise_creates_conflict_record_not_lww(engine: SyncEngine) -> None:
    ops = build_ops("client-a", [retain_spec({"text": "v"})])
    first = engine.push("client-a", ops)
    record_id = first["results"][0]["record_id"]

    # Client B revises from revision 1 and wins.
    b_ops = build_ops(
        "client-b",
        [
            {
                "op_type": "memory_revise",
                "target_record_id": record_id,
                "base_revision": 1,
                "payload": {"patch": {"value": 2}, "reason": "B edit"},
            }
        ],
    )
    b_result = engine.push("client-b", b_ops)
    assert b_result["results"][0]["status"] == "applied"

    # Client A revises from the stale base revision 1 → conflict.
    a_ops = build_ops(
        "client-a",
        [
            {
                "op_type": "memory_revise",
                "target_record_id": record_id,
                "base_revision": 1,
                "payload": {"patch": {"value": 99}, "reason": "A edit"},
            }
        ],
        start_seq=2,
        start_hash=first["checkpoint"]["last_hash"],
    )
    a_result = engine.push("client-a", a_ops)
    op_result = a_result["results"][0]
    assert op_result["status"] == "conflict"
    assert op_result["expected_revision"] == 1
    assert op_result["actual_revision"] == 2
    conflict_id = op_result["conflict_record_id"]
    assert conflict_id

    # No last-write-wins: the record keeps B's payload, not A's.
    current = engine.core.store.get_record(
        engine.core.store.current_id(record_id) or record_id
    )
    assert current["payload"]["value"] == 2
    assert current["revision"]["number"] == 2

    # Conflict record preserves the incoming edit for human resolution.
    conflict = engine.core.store.get_record(conflict_id)
    assert conflict["record_type"] == "review"
    assert conflict["payload"]["requested_target_id"] == record_id
    assert conflict["payload"]["target_record_id"] == current["id"]
    assert conflict["payload"]["incoming"]["patch"] == {"value": 99}
    assert conflict["payload"]["incoming"]["agent_id"] == "agent-a"
    assert conflict["payload"]["resolution"] == "pending_review"
    assert conflict["epistemics"]["validation_state"] == "in_review"


def test_conflict_op_is_terminal_in_ledger(engine: SyncEngine) -> None:
    ops = build_ops("client-a", [retain_spec({"text": "v"})])
    record_id = engine.push("client-a", ops)["results"][0]["record_id"]

    conflict_ops = build_ops(
        "client-b",
        [
            {
                "op_type": "memory_revise",
                "target_record_id": record_id,
                "base_revision": 0,
                "payload": {"patch": {"value": 3}},
            }
        ],
    )
    result = engine.push("client-b", conflict_ops)
    assert result["results"][0]["status"] == "conflict"

    # Re-pushing the same conflict op returns the stored outcome; no second
    # conflict record is created.
    events_before = engine.core.store.latest_event()["seq"]
    replay = engine.push("client-b", conflict_ops)
    assert replay["results"][0]["status"] == "duplicate"
    assert engine.core.store.latest_event()["seq"] == events_before


def test_revise_without_base_revision_applies(engine: SyncEngine) -> None:
    ops = build_ops("client-a", [retain_spec({"text": "v"})])
    first = engine.push("client-a", ops)
    record_id = first["results"][0]["record_id"]
    revise_ops = build_ops(
        "client-a",
        [
            {
                "op_type": "memory_revise",
                "target_record_id": record_id,
                "base_revision": None,
                "payload": {"patch": {"value": 2}},
            }
        ],
        start_seq=2,
        start_hash=first["checkpoint"]["last_hash"],
    )
    result = engine.push("client-a", revise_ops)
    assert result["results"][0]["status"] == "applied"
    head = engine.core.store.current_id(record_id)
    doc = engine.core.store.get_record(head)
    assert doc["payload"]["value"] == 2


# --- relate ------------------------------------------------------------------

def test_relate_applies_and_dedupes_on_replay(engine: SyncEngine) -> None:
    first = engine.push(
        "client-a",
        build_ops(
            "client-a", [retain_spec({"text": "A"}), retain_spec({"text": "B"})]
        ),
    )
    id_a = first["results"][0]["record_id"]
    id_b = first["results"][1]["record_id"]
    rel_ops = build_ops(
        "client-a",
        [
            {
                "op_type": "memory_relate",
                "target_record_id": id_a,
                "payload": {"to_id": id_b, "rel_type": "supports"},
            }
        ],
        start_seq=3,
        start_hash=first["checkpoint"]["last_hash"],
    )
    result = engine.push("client-a", rel_ops)
    assert result["results"][0]["status"] == "applied"
    relation_id = result["results"][0]["relation_id"]

    replay = engine.push("client-a", rel_ops)
    assert replay["results"][0]["status"] == "duplicate"
    assert replay["results"][0]["relation_id"] == relation_id
    # Only one relation edge exists.
    edges = engine.core.store.relations_for(id_a)
    assert len(edges) == 1


# --- crash-window recovery ----------------------------------------------------

def test_stale_retain_claim_recovered_on_next_push(engine: SyncEngine) -> None:
    stale = build_ops("client-a", [retain_spec({"text": "crashed"})])
    # Simulate a crash after the ledger claim but before the core apply.
    engine.ledger.claim_op(stale[0])

    followup = build_ops(
        "client-a",
        [retain_spec({"text": "after"})],
        start_seq=2,
        start_hash=stale[0]["hash"],
    )
    result = engine.push("client-a", followup)
    assert len(result["recovered"]) == 1
    assert result["recovered"][0]["status"] == "applied"
    assert result["results"][0]["status"] == "applied"
    assert engine.core.store.latest_event()["seq"] == 2
    seq, last_hash = engine.ledger.checkpoint("client-a")
    assert seq == 2


def test_stale_revise_claim_recovered_as_duplicate_apply(engine: SyncEngine) -> None:
    ops = build_ops("client-a", [retain_spec({"text": "v"})])
    record_id = engine.push("client-a", ops)["results"][0]["record_id"]

    stale = build_ops(
        "client-a",
        [
            {
                "op_type": "memory_revise",
                "target_record_id": record_id,
                "base_revision": 1,
                "payload": {"patch": {"value": 2}},
            }
        ],
    )
    # Simulate a crash after the core apply but before the ledger confirm.
    engine.ledger.claim_op(stale[0])
    engine._apply_op(stale[0])
    assert engine.core.store.get_record(
        engine.core.store.current_id(record_id)
    )["payload"]["value"] == 2

    # An empty push triggers recovery of the stale claim.
    result = engine.push("client-a", [])
    recovered = result["recovered"]
    assert len(recovered) == 1
    assert recovered[0]["status"] == "applied"
    # The record was not revised twice.
    head = engine.core.store.current_id(record_id)
    assert engine.core.store.get_record(head)["revision"]["number"] == 2
    seq, _ = engine.ledger.checkpoint("client-a")
    assert seq == 1
    # No conflict record was created for our own successful apply.
    assert engine.core.store.latest_event()["seq"] == 2


# --- retry on unmet precondition ----------------------------------------------

def test_unmet_precondition_retries_until_met(engine: SyncEngine) -> None:
    id_a, id_b = uuid7_str(), uuid7_str()
    ops = build_ops(
        "client-b",
        [
            {
                "op_type": "memory_relate",
                "target_record_id": id_a,
                "payload": {"to_id": id_b, "rel_type": "supports"},
            }
        ],
    )
    first = engine.push("client-b", ops)
    op_result = first["results"][0]
    assert op_result["status"] == "error"
    assert op_result["retryable"] is True
    assert op_result["code"] == "not_found"
    # The claim stays open; the checkpoint did not advance past seq 0.
    seq, _ = engine.ledger.checkpoint("client-b")
    assert seq == 0

    # A recovery retry while the records are still missing stays pending.
    again = engine.push("client-b", [])
    assert again["recovered"][0]["status"] == "retry_pending"

    # The records arrive from another client in the meantime.
    insert_known_record(engine, id_a, {"text": "A"})
    insert_known_record(engine, id_b, {"text": "B"})

    # The next push recovers the stale claim and applies it (§12.7 retry).
    result = engine.push("client-b", [])
    assert result["recovered"][0]["status"] == "applied"
    seq, _ = engine.ledger.checkpoint("client-b")
    assert seq == 1


def test_partial_failure_does_not_block_later_ops(engine: SyncEngine) -> None:
    missing = uuid7_str()
    ops = build_ops(
        "client-a",
        [
            {
                "op_type": "memory_relate",
                "target_record_id": missing,
                "payload": {"to_id": missing, "rel_type": "supports"},
            },
            retain_spec({"text": "survivor"}),
        ],
    )
    result = engine.push("client-a", ops)
    assert result["results"][0]["status"] == "error"
    assert result["results"][1]["status"] == "applied"
    # The failed op's claim stays open at seq 1, but the confirmed op at
    # seq 2 advanced the checkpoint past it.
    seq, _ = engine.ledger.checkpoint("client-a")
    assert seq == 2


def test_ops_after_open_claim_still_validate(engine: SyncEngine) -> None:
    missing = uuid7_str()
    ops = build_ops(
        "client-a",
        [
            {
                "op_type": "memory_relate",
                "target_record_id": missing,
                "payload": {"to_id": missing, "rel_type": "supports"},
            },
            retain_spec({"text": "second"}),
            retain_spec({"text": "third"}),
        ],
    )
    first = engine.push("client-a", ops)
    assert first["results"][0]["status"] == "error"
    assert first["results"][1]["status"] == "applied"
    assert first["results"][2]["status"] == "applied"
    seq, last_hash = engine.ledger.checkpoint("client-a")
    assert seq == 3

    # A fresh op chained after the frontier validates fine even with the
    # open claim still behind it; recovery retries (and fails) the claim.
    followup = build_ops(
        "client-a",
        [retain_spec({"text": "fourth"})],
        start_seq=4,
        start_hash=last_hash,
    )
    second = engine.push("client-a", followup)
    assert second["results"][0]["status"] == "applied"
    assert second["recovered"][0]["status"] == "retry_pending"


# --- persistence ---------------------------------------------------------------

def test_ledger_survives_reopen(tmp_path: Path) -> None:
    core = open_core(tmp_path / "data")
    ledger = SyncLedger(tmp_path / "sync" / "ledger.db")
    engine = SyncEngine(core, ledger, environment_id=ENV)
    ops = build_ops("client-a", [retain_spec({"text": "durable"})])
    record_id = engine.push("client-a", ops)["results"][0]["record_id"]
    engine.close()

    core2 = open_core(tmp_path / "data")
    ledger2 = SyncLedger(tmp_path / "sync" / "ledger.db")
    engine2 = SyncEngine(core2, ledger2, environment_id=ENV)
    replay = engine2.push("client-a", ops)
    assert replay["results"][0]["status"] == "duplicate"
    assert replay["results"][0]["record_id"] == record_id
    engine2.close()
