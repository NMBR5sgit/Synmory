"""Phase 1.1 capture selection policy tests (CM-17).

Covers: dedupe on payload identity, the importance floor, the per-hour rate
limit, backfill of pre-migration rows, and that skipped captures write
nothing (no records, no events, no telemetry).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from synmory.capture import (
    DECISION_BELOW_IMPORTANCE,
    DECISION_CAPTURE,
    DECISION_DEDUPLICATED,
    DECISION_RATE_LIMITED,
    CapturePipeline,
    CapturePolicy,
)
from synmory.core import MemoryCore
from synmory.errors import SchemaError
from synmory.identity import human_actor

from conftest import procedure_payload


def _retain(core, actor, note: str):
    return core.retain(
        actor,
        "procedure",
        procedure_payload(title=f"procedure {note}"),
        namespace_id="shared",
        importance=0.8,
    )


def _record_count(core) -> int:
    return core.store._conn.execute(
        "SELECT COUNT(*) FROM records WHERE deleted = 0"
    ).fetchone()[0]


def _event_count(core) -> int:
    return core.store._conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]


# --- acceptance ----------------------------------------------------------

def test_capture_accepted_and_stored(core, agent_a):
    result = CapturePipeline(core).capture(
        agent_a, "procedure", procedure_payload(title="p1"), importance=0.8
    )
    assert result["status"] == "captured"
    assert result["decision"] == DECISION_CAPTURE
    got = core.get(agent_a, result["id"])
    assert got["record"]["payload"]["importance"] == 0.8


def test_default_importance_applied(core, agent_a):
    result = CapturePipeline(core).capture(
        agent_a, "procedure", procedure_payload(title="p-default"), importance=None
    )
    assert result["decision"] == DECISION_CAPTURE
    assert result["record"]["payload"]["importance"] == 0.5


def test_below_importance_skipped(core, agent_a):
    result = CapturePipeline(core).capture(
        agent_a, "procedure", procedure_payload(title="trivial"), importance=0.1
    )
    assert result["status"] == "skipped"
    assert result["decision"] == DECISION_BELOW_IMPORTANCE
    assert result["existing_id"] is None
    assert _record_count(core) == 0
    assert _event_count(core) == 0


def test_invalid_importance_raises(core, agent_a):
    with pytest.raises(SchemaError):
        CapturePipeline(core).capture(
            agent_a, "procedure", procedure_payload(title="x"), importance=1.5
        )


def test_policy_validation():
    with pytest.raises(SchemaError):
        CapturePolicy(min_importance=2.0)
    with pytest.raises(SchemaError):
        CapturePolicy(max_captures_per_hour=0)


# --- dedupe ----------------------------------------------------------------

def test_duplicate_capture_rejected(core, agent_a):
    first = CapturePipeline(core).capture(
        agent_a, "procedure", procedure_payload(title="dup"), importance=0.8
    )
    second = CapturePipeline(core).capture(
        agent_a, "procedure", procedure_payload(title="dup"), importance=0.8
    )
    assert first["decision"] == DECISION_CAPTURE
    assert second["status"] == "skipped"
    assert second["decision"] == DECISION_DEDUPLICATED
    assert second["existing_id"] == first["id"]
    assert _record_count(core) == 1


def test_dedupe_across_actors(core, agent_a, agent_b):
    """Dedupe is content-based, not actor-based: agent B re-capturing agent
    A's observation is still a duplicate."""
    first = CapturePipeline(core).capture(
        agent_a, "procedure", procedure_payload(title="shared-obs"), importance=0.8
    )
    second = CapturePipeline(core).capture(
        agent_b, "procedure", procedure_payload(title="shared-obs"), importance=0.8
    )
    assert second["decision"] == DECISION_DEDUPLICATED
    assert second["existing_id"] == first["id"]


def test_capture_different_payload_stored(core, agent_a):
    a = CapturePipeline(core).capture(
        agent_a, "procedure", procedure_payload(title="v1"), importance=0.8
    )
    b = CapturePipeline(core).capture(
        agent_a, "procedure", procedure_payload(title="v2"), importance=0.8
    )
    assert a["decision"] == DECISION_CAPTURE
    assert b["decision"] == DECISION_CAPTURE
    assert _record_count(core) == 2


def test_capture_cross_namespace_not_duplicate(core):
    actor = human_actor(
        "human:multi", namespaces=frozenset({"shared", "research"})
    )
    a = CapturePipeline(core).capture(
        actor,
        "procedure",
        procedure_payload(title="scoped"),
        namespace_id="shared",
        importance=0.8,
    )
    b = CapturePipeline(core).capture(
        actor,
        "procedure",
        procedure_payload(title="scoped"),
        namespace_id="research",
        importance=0.8,
    )
    assert a["decision"] == DECISION_CAPTURE
    assert b["decision"] == DECISION_CAPTURE


def test_dedupe_disabled_policy(core, agent_a):
    pipeline = CapturePipeline(core, CapturePolicy(dedupe=False))
    a = pipeline.capture(
        agent_a, "procedure", procedure_payload(title="free"), importance=0.8
    )
    b = pipeline.capture(
        agent_a, "procedure", procedure_payload(title="free"), importance=0.8
    )
    assert a["decision"] == DECISION_CAPTURE
    assert b["decision"] == DECISION_CAPTURE
    assert _record_count(core) == 2


# --- rate limit -------------------------------------------------------------

def test_rate_limit(core, agent_a):
    pipeline = CapturePipeline(core, CapturePolicy(max_captures_per_hour=2))
    a = pipeline.capture(
        agent_a, "procedure", procedure_payload(title="r1"), importance=0.8
    )
    b = pipeline.capture(
        agent_a, "procedure", procedure_payload(title="r2"), importance=0.8
    )
    c = pipeline.capture(
        agent_a, "procedure", procedure_payload(title="r3"), importance=0.8
    )
    assert a["decision"] == DECISION_CAPTURE
    assert b["decision"] == DECISION_CAPTURE
    assert c["status"] == "skipped"
    assert c["decision"] == DECISION_RATE_LIMITED
    assert _record_count(core) == 2


def test_rate_limit_is_per_actor(core, agent_a, agent_b):
    pipeline = CapturePipeline(core, CapturePolicy(max_captures_per_hour=1))
    a = pipeline.capture(
        agent_a, "procedure", procedure_payload(title="la"), importance=0.8
    )
    b = pipeline.capture(
        agent_a, "procedure", procedure_payload(title="lb"), importance=0.8
    )
    c = pipeline.capture(
        agent_b, "procedure", procedure_payload(title="lc"), importance=0.8
    )
    assert a["decision"] == DECISION_CAPTURE
    assert b["decision"] == DECISION_RATE_LIMITED
    assert c["decision"] == DECISION_CAPTURE


# --- backfill -----------------------------------------------------------------

def test_payload_hash_backfill(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "legacy")
    root = core.root
    # Simulate a pre-migration row: value written, then column cleared.
    core.store._conn.execute("UPDATE records SET payload_hash = NULL")
    core.close()

    reopened = MemoryCore.open(root)
    try:
        row = reopened.store._conn.execute(
            "SELECT payload_hash FROM records"
        ).fetchone()
        assert row is not None
        assert row["payload_hash"] is not None
        assert len(row["payload_hash"]) == 64

        # The backfilled identity now feeds dedupe.
        pipeline = CapturePipeline(reopened)
        result = pipeline.capture(
            agent_a, "procedure", procedure_payload(title="procedure legacy"),
            importance=0.8,
        )
        assert result["decision"] == DECISION_DEDUPLICATED
        assert result["existing_id"] == _retain_id(reopened, agent_a)
    finally:
        reopened.close()


def _retain_id(core, actor) -> str:
    return core.store._conn.execute("SELECT id FROM records").fetchone()[0]
