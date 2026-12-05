"""Phase 1.1 evidence validation workflow tests (CM-19).

Covers: the validation state machine, the human-only ``memory.review``
permission, the self-review guard, event recording, content-hash integrity,
and that validation is a state transition (no revision bump).
"""

from __future__ import annotations

import pytest

from synmory.errors import (
    AuthorityError,
    AuthorizationError,
    ConflictError,
    NotFound,
)
from synmory.identity import Actor, agent_actor, human_actor

from conftest import procedure_payload


def _retain(core, actor, note: str):
    return core.retain(
        actor,
        "procedure",
        procedure_payload(title=f"procedure {note}"),
        namespace_id="shared",
        importance=0.8,
    )


def _reviewer_agent() -> Actor:
    """An agent granted the human-only permission, to prove the self-review
    guard is independent of the permission set."""
    return Actor(
        id="agent:reviewer",
        kind="agent",
        display_name="Reviewer",
        namespaces=frozenset({"shared"}),
        permissions=frozenset(
            {"memory.read", "memory.review", "memory.write.experience"}
        ),
    )


# --- state machine ---------------------------------------------------------

def test_full_validation_workflow(core, agent_a, owner):
    rid = _retain(core, agent_a, "validate me")["id"]
    doc = core.get(agent_a, rid)["record"]
    assert doc["epistemics"]["validation_state"] == "unvalidated"
    revision_before = doc["revision"]["number"]

    r1 = core.validate(owner, rid, "review")
    assert r1["previous_state"] == "unvalidated"
    assert r1["validation_state"] == "in_review"

    r2 = core.validate(owner, rid, "validate", note="two independent sources")
    assert r2["previous_state"] == "in_review"
    assert r2["validation_state"] == "validated"

    doc = core.get(agent_a, rid)["record"]
    assert doc["epistemics"]["validation_state"] == "validated"
    # Revision is a state transition, not a payload revision.
    assert doc["revision"]["number"] == revision_before

    events = doc["epistemics"]["validation_events"]
    assert len(events) == 2
    assert events[0].endswith(":review:human:owner")
    assert events[1].endswith(":validate:human:owner:two independent sources")

    # Content hash recomputed: the stored doc is schema-valid.
    from synmory.schema import validate_record

    validate_record(core.store.get_record(rid))


def test_refute_and_reopen(core, agent_a, owner):
    rid = _retain(core, agent_a, "refute me")["id"]
    core.validate(owner, rid, "review")
    r = core.validate(owner, rid, "refute")
    assert r["validation_state"] == "refuted"

    reopened = core.validate(owner, rid, "review")
    assert reopened["validation_state"] == "in_review"


def test_expire_and_reopen(core, agent_a, owner):
    rid = _retain(core, agent_a, "expire me")["id"]
    core.validate(owner, rid, "review")
    core.validate(owner, rid, "validate")
    r = core.validate(owner, rid, "expire")
    assert r["validation_state"] == "expired"
    reopened = core.validate(owner, rid, "review")
    assert reopened["validation_state"] == "in_review"


def test_drop_back_to_unvalidated(core, agent_a, owner):
    rid = _retain(core, agent_a, "drop me")["id"]
    core.validate(owner, rid, "review")
    r = core.validate(owner, rid, "drop")
    assert r["validation_state"] == "unvalidated"


def test_invalid_transitions_rejected(core, agent_a, owner):
    rid = _retain(core, agent_a, "bad transitions")["id"]
    with pytest.raises(ConflictError):
        core.validate(owner, rid, "validate")  # must go through review first
    with pytest.raises(ConflictError):
        core.validate(owner, rid, "expire")
    with pytest.raises(ConflictError):
        core.validate(owner, rid, "nuke")  # unknown action


def test_validation_appends_chained_events(core, agent_a, owner):
    rid = _retain(core, agent_a, "event chain")["id"]
    core.validate(owner, rid, "review")
    core.validate(owner, rid, "validate")
    report = core.store.verify_event_chain()
    assert report["ok"] is True
    ops = [
        row["op"]
        for row in core.store._conn.execute(
            "SELECT op FROM events WHERE record_id = ? ORDER BY seq", (rid,)
        )
    ]
    assert ops == ["memory_retain", "memory_validate:review", "memory_validate:validate"]


# --- authorization -----------------------------------------------------------

def test_agent_cannot_validate(core, agent_a):
    rid = _retain(core, agent_a, "locked")["id"]
    with pytest.raises(AuthorizationError):
        core.validate(agent_a, rid, "review")


def test_agent_cannot_validate_own_record(core):
    reviewer = _reviewer_agent()
    rid = core.retain(
        reviewer,
        "procedure",
        procedure_payload(title="self"),
        namespace_id="shared",
        importance=0.8,
    )["id"]
    with pytest.raises(AuthorityError):
        core.validate(reviewer, rid, "review")


def test_authorized_agent_can_validate_others(core, agent_a, agent_b):
    rid = _retain(core, agent_a, "cross")["id"]
    reviewer = _reviewer_agent()
    r = core.validate(reviewer, rid, "review")
    assert r["validation_state"] == "in_review"


def test_human_can_review_own_record(core, owner):
    rid = _retain(core, owner, "mine")["id"]
    r = core.validate(owner, rid, "review")
    assert r["validation_state"] == "in_review"


def test_not_found(core, owner):
    with pytest.raises(NotFound):
        core.validate(owner, "missing-id", "review")


def test_namespace_access_denied(core, agent_a):
    rid = _retain(core, agent_a, "private ns")["id"]
    outsider = human_actor(
        "human:outsider", namespaces=frozenset({"other"})
    )
    with pytest.raises(NotFound):
        core.validate(outsider, rid, "review")
