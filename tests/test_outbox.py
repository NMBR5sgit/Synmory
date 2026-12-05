from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from synmory.errors import OutboxCorruption
from synmory.outbox import ACKED, QUEUED, Outbox


@pytest.fixture()
def outbox(tmp_path: Path) -> Outbox:
    instance = Outbox(tmp_path / "sync" / "outbox.db", "client-test")
    try:
        yield instance
    finally:
        instance.close()


def test_enqueue_commits_sequence_and_hash(outbox: Outbox) -> None:
    first = outbox.enqueue("memory_retain", payload={"n": 1})
    second = outbox.enqueue("memory_retain", payload={"n": 2})
    assert first["state"] == QUEUED
    assert first["seq"] == 1
    assert second["seq"] == 2
    assert first["op"]["hash"]
    assert second["op"]["prev_hash"] == first["op"]["hash"]
    stats = outbox.stats()
    assert stats["pending_count"] == 2
    assert stats["last_seq"] == 2


def test_operations_survive_reopen(tmp_path: Path) -> None:
    path = tmp_path / "sync" / "outbox.db"
    with Outbox(path, "client-test") as first:
        first.enqueue("memory_retain", payload={"n": 1})
        first.enqueue("memory_retain", payload={"n": 2})
    with Outbox(path, "client-test") as second:
        assert second.validate()["ok"] is True
        assert [op["seq"] for op in second.pending()] == [1, 2]
        assert second.stats()["last_seq"] == 2


def test_corrupt_tail_is_quarantined_and_prefix_preserved(
    outbox: Outbox,
) -> None:
    for index in range(3):
        outbox.enqueue("memory_retain", payload={"n": index})
    outbox._conn.execute(
        "UPDATE outbox SET hash = ? WHERE seq = 2", ("f" * 64,)
    )
    report = outbox.validate()
    assert report["ok"] is False
    assert report["state"] == "SYNC_BLOCKED_LOCAL_CORRUPTION"
    assert report["quarantined_from"] == 2
    assert report["valid_prefix"] == 1
    pending = outbox.pending()
    assert [op["seq"] for op in pending] == [1]
    assert outbox.stats()["quarantined"] is True
    with pytest.raises(OutboxCorruption):
        outbox.enqueue("memory_retain", payload={"n": 99})


def test_counter_mismatch_is_detected(outbox: Outbox) -> None:
    outbox.enqueue("memory_retain", payload={"n": 1})
    outbox._conn.execute(
        "UPDATE client_state SET last_seq = 5 WHERE client_id = 'client-test'"
    )
    report = outbox.validate()
    assert report["ok"] is False
    assert report["state"] == "SYNC_BLOCKED_LOCAL_CORRUPTION"


def test_ack_is_idempotent_and_advances_checkpoint(outbox: Outbox) -> None:
    queued = outbox.enqueue("memory_retain", payload={"n": 1})
    first = outbox.mark_acked(queued["op_id"], {"status": "applied"})
    second = outbox.mark_acked(queued["op_id"], {"status": "different"})
    assert first["state"] == ACKED
    assert second["duplicate"] is True
    assert second["result"] == {"status": "applied"}
    stats = outbox.stats()
    assert stats["pending_count"] == 0
    assert stats["last_acked_seq"] == 1
    assert outbox.validate()["ok"] is True


def test_concurrent_enqueue_produces_unique_sequences(outbox: Outbox) -> None:
    def work(index: int) -> int:
        return outbox.enqueue("memory_retain", payload={"n": index})["seq"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        sequences = list(pool.map(work, range(80)))
    assert sorted(sequences) == list(range(1, 81))
    assert outbox.validate()["ok"] is True


def test_envelopes_carry_required_fields(outbox: Outbox) -> None:
    queued = outbox.enqueue(
        "memory_retain",
        target_record_id=None,
        payload={"x": 1},
        agent_id="agent:alpha",
        namespace_id="shared",
    )
    op = queued["op"]
    for field in (
        "op_id",
        "seq",
        "environment_id",
        "client_id",
        "agent_id",
        "runtime_id",
        "namespace_id",
        "op_type",
        "target_record_id",
        "base_revision",
        "schema_version",
        "payload",
        "created_at",
        "idempotency_key",
        "authorization_context",
        "hash",
        "prev_hash",
    ):
        assert field in op


def test_quarantined_state_is_not_silently_reset(tmp_path: Path) -> None:
    path = tmp_path / "outbox.db"
    with Outbox(path, "c") as first:
        first.enqueue("memory_retain", payload={})
        first._conn.execute("UPDATE outbox SET hash = ? WHERE seq = 1", ("0" * 64,))
        assert first.validate()["ok"] is False
    with Outbox(path, "c") as second:
        report = second.validate()
        assert report["ok"] is False
        assert report["state"] == "SYNC_BLOCKED_LOCAL_CORRUPTION"
        assert second.stats()["quarantined"] is True
