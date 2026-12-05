"""Phase 3 (P3-2): temporal/causal/relational model tests.

Spec §7.4 (five time dimensions, bitemporal queries, "never replace a
historical value"), §7.3 (relationship vocabulary + what relation records
must carry), and §7.2 causal explanations.
"""

from __future__ import annotations

import pytest

from synmory.core import MemoryCore
from synmory.errors import NotFound, SchemaError
from synmory.identity import agent_actor
from synmory.payloads import EVIDENCE_LEVELS
from synmory.schema import RELATION_TYPES

EPOCH = "2026-01-01T00:00:00.000Z"


def _core(tmp_path) -> MemoryCore:
    core = MemoryCore.open(tmp_path)
    return core


@pytest.fixture()
def core(tmp_path):
    instance = _core(tmp_path)
    try:
        yield instance
    finally:
        instance.close()


@pytest.fixture()
def actor() -> object:
    return agent_actor("agent:p32", namespaces=frozenset({"shared"}))


# --- §7.4: five time dimensions ----------------------------------------------


def test_retain_records_all_five_time_dimensions(core, actor) -> None:
    result = core.retain(
        actor,
        "semantic",
        {"text": "dimensioned fact"},
        namespace_id="shared",
        event_time="2026-01-02T09:00:00.000Z",
        observed_at="2026-01-02T09:05:00.000Z",
        valid_from="2026-01-02T00:00:00.000Z",
        valid_until="2026-06-02T00:00:00.000Z",
    )
    doc = result["record"]
    # 1. event time, 2. observation time, 3. valid interval — on the envelope
    assert doc["event_time"] == "2026-01-02T09:00:00.000Z"
    assert doc["observed_at"] == "2026-01-02T09:05:00.000Z"
    assert doc["valid_from"] == "2026-01-02T00:00:00.000Z"
    assert doc["valid_until"] == "2026-06-02T00:00:00.000Z"
    # 4. transaction/record time, 5. revision time — stored and indexed
    assert doc["created_at"]
    assert doc["updated_at"]
    row = core.store.conn.execute(
        "SELECT valid_from, valid_until FROM records WHERE id = ?",
        (result["id"],),
    ).fetchone()
    assert row["valid_from"] == "2026-01-02T00:00:00.000Z"
    assert row["valid_until"] == "2026-06-02T00:00:00.000Z"


def test_as_of_exposes_temporal_block(core, actor) -> None:
    result = core.retain(
        actor,
        "semantic",
        {"text": "t"},
        namespace_id="shared",
        event_time=EPOCH,
        observed_at="2026-01-02T00:00:00.000Z",
        valid_from=EPOCH,
        valid_until="2026-03-01T00:00:00.000Z",
    )
    doc = result["record"]
    out = core.as_of(actor, result["id"], doc["created_at"])
    temporal = out["temporal"]
    assert temporal["event_time"] == EPOCH
    assert temporal["observed_at"] == "2026-01-02T00:00:00.000Z"
    assert temporal["record_time"] == doc["created_at"]
    assert temporal["valid_from"] == EPOCH
    assert temporal["valid_until"] == "2026-03-01T00:00:00.000Z"
    assert temporal["revision_time"] == doc["updated_at"]


# --- §7.4: bitemporal queries -------------------------------------------------


def test_revision_as_of_by_record_time(core, actor) -> None:
    first = core.retain(
        actor,
        "semantic",
        {"text": "value one"},
        namespace_id="shared",
        valid_from="2026-01-01T00:00:00.000Z",
        valid_until="2026-02-01T00:00:00.000Z",
    )
    revised = core.revise(
        actor,
        first["id"],
        patch={"text": "value two"},
        valid_until="2026-04-01T00:00:00.000Z",
    )
    rev1_id = first["id"]
    rev2_id = revised["id"]
    # Make the record-time ordering deterministic: pin revision 1 to an
    # explicit earlier timestamp (revisions may land in the same millisecond).
    core.store.conn.execute(
        "UPDATE records SET created_at = ? WHERE id = ?", (EPOCH, rev1_id)
    )

    # Before the record existed: nothing was stored by that record time.
    with pytest.raises(NotFound):
        core.as_of(actor, rev1_id, "2025-12-31T23:59:59.999Z")

    # As of revision 1's record time: revision 1, with its earlier interval.
    at_rev1 = core.as_of(actor, rev1_id, EPOCH)
    assert at_rev1["id"] == rev1_id
    assert at_rev1["revision"]["number"] == 1
    assert at_rev1["record"]["payload"]["text"] == "value one"
    assert at_rev1["record"]["valid_until"] == "2026-02-01T00:00:00.000Z"

    # As of revision 2's record time: revision 2, with the new interval.
    rev2_created = revised["record"]["created_at"]
    at_rev2 = core.as_of(actor, rev2_id, rev2_created)
    assert at_rev2["id"] == rev2_id
    assert at_rev2["revision"]["number"] == 2
    assert at_rev2["record"]["payload"]["text"] == "value two"
    assert at_rev2["record"]["valid_until"] == "2026-04-01T00:00:00.000Z"

    # A future record time returns the latest revision.
    at_future = core.as_of(actor, rev2_id, "2027-01-01T00:00:00.000Z")
    assert at_future["id"] == rev2_id


def test_as_of_valid_time_coverage(core, actor) -> None:
    result = core.retain(
        actor,
        "semantic",
        {"text": "bounded claim"},
        namespace_id="shared",
        valid_from="2026-02-01T00:00:00.000Z",
        valid_until="2026-08-01T00:00:00.000Z",
    )
    rid = result["id"]
    created = result["record"]["created_at"]

    assert core.as_of(actor, rid, created, valid_at="2026-05-01T00:00:00.000Z")[
        "valid_at"
    ]["covered"] is True
    # Before valid_from.
    assert (
        core.as_of(actor, rid, created, valid_at="2026-01-15T00:00:00.000Z")[
            "valid_at"
        ]["covered"]
        is False
    )
    # valid_until is exclusive.
    assert (
        core.as_of(actor, rid, created, valid_at="2026-08-01T00:00:00.000Z")[
            "valid_at"
        ]["covered"]
        is False
    )
    # Boundary: valid_from is inclusive.
    assert (
        core.as_of(actor, rid, created, valid_at="2026-02-01T00:00:00.000Z")[
            "valid_at"
        ]["covered"]
        is True
    )


def test_valid_at_current_revision(core, actor) -> None:
    result = core.retain(
        actor,
        "semantic",
        {"text": "bounded"},
        namespace_id="shared",
        valid_from="2026-02-01T00:00:00.000Z",
        valid_until="2026-08-01T00:00:00.000Z",
    )
    rid = result["id"]
    out = core.valid_at(actor, rid, "2026-05-01T00:00:00.000Z")
    assert out["id"] == rid
    with pytest.raises(NotFound):
        core.valid_at(actor, rid, "2026-01-01T00:00:00.000Z")
    with pytest.raises(NotFound):
        core.valid_at(actor, rid, "2026-09-01T00:00:00.000Z")


def test_unbounded_interval_is_valid_everywhere(core, actor) -> None:
    result = core.retain(
        actor, "semantic", {"text": "unbounded"}, namespace_id="shared"
    )
    rid = result["id"]
    for at in ("2020-01-01T00:00:00.000Z", "2026-01-01T00:00:00.000Z", "2099-01-01T00:00:00.000Z"):
        assert (
            core.as_of(actor, rid, result["record"]["created_at"], valid_at=at)[
                "valid_at"
            ]["covered"]
            is True
        )


def test_valid_records_at_filters_by_interval(core, actor) -> None:
    always = core.retain(
        actor, "semantic", {"text": "always"}, namespace_id="shared"
    )["id"]
    spring = core.retain(
        actor,
        "semantic",
        {"text": "spring"},
        namespace_id="shared",
        valid_from="2026-03-01T00:00:00.000Z",
        valid_until="2026-09-01T00:00:00.000Z",
    )["id"]
    jan = core.retain(
        actor,
        "semantic",
        {"text": "january"},
        namespace_id="shared",
        valid_from="2026-01-01T00:00:00.000Z",
        valid_until="2026-02-01T00:00:00.000Z",
    )["id"]
    other_ns_actor = agent_actor(
        "agent:p32ns", namespaces=frozenset({"private"})
    )
    other_ns = core.retain(
        other_ns_actor,
        "semantic",
        {"text": "elsewhere"},
        namespace_id="private",
        valid_from="2026-03-01T00:00:00.000Z",
    )["id"]

    may = core.store.valid_records_at(
        "2026-05-01T00:00:00.000Z", namespaces=["shared"]
    )
    # Ordered by created_at DESC: spring was retained after always.
    assert may == [spring, always]
    assert jan not in may and other_ns not in may

    january = core.store.valid_records_at(
        "2026-01-15T00:00:00.000Z", namespaces=["shared"]
    )
    assert set(january) == {always, jan}


def test_valid_records_at_excludes_superseded(core, actor) -> None:
    result = core.retain(
        actor,
        "semantic",
        {"text": "old"},
        namespace_id="shared",
        valid_from="2026-01-01T00:00:00.000Z",
    )
    core.revise(
        actor,
        result["id"],
        patch={"text": "new"},
        valid_until="2026-01-02T00:00:00.000Z",
    )
    # The revision 1 row keeps the old open-ended interval, but it is no
    # longer active: only the current revision can match.
    ids = core.store.valid_records_at(
        "2026-01-01T00:00:00.000Z", namespaces=["shared"]
    )
    assert ids == [core.store.current_id(result["id"])]


# --- §7.4: never replace a historical value -----------------------------------


def test_revision_preserves_earlier_interval_and_evidence(core, actor) -> None:
    first = core.retain(
        actor,
        "semantic",
        {"text": "original"},
        namespace_id="shared",
        valid_from="2026-01-01T00:00:00.000Z",
        valid_until="2026-02-01T00:00:00.000Z",
        evidence_refs=["obs://1"],
    )
    core.revise(
        actor,
        first["id"],
        patch={"text": "corrected"},
        valid_until="2026-04-01T00:00:00.000Z",
        evidence_refs=["obs://2"],
    )
    history = core.store.history(first["id"])
    assert [h["revision"]["number"] for h in history] == [1, 2]
    rev1, rev2 = history
    # Revision 1 still carries its earlier interval, payload, and evidence.
    assert rev1["payload"]["text"] == "original"
    assert rev1["valid_until"] == "2026-02-01T00:00:00.000Z"
    assert rev1["provenance"]["evidence_refs"] == ["obs://1"]
    # Revision 2 carries the corrected interval and evidence.
    assert rev2["payload"]["text"] == "corrected"
    assert rev2["valid_until"] == "2026-04-01T00:00:00.000Z"
    assert rev2["provenance"]["evidence_refs"] == ["obs://2"]
    # Content hashes are stable across the query.
    assert rev1["integrity"]["content_hash"]
    assert rev1["integrity"]["content_hash"] != rev2["integrity"]["content_hash"]


def test_revise_preserves_interval_when_unspecified(core, actor) -> None:
    result = core.retain(
        actor,
        "semantic",
        {"text": "keep interval"},
        namespace_id="shared",
        valid_from="2026-01-01T00:00:00.000Z",
        valid_until="2026-05-01T00:00:00.000Z",
    )
    revised = core.revise(
        actor, result["id"], patch={"text": "kept"}
    )
    assert revised["record"]["valid_from"] == "2026-01-01T00:00:00.000Z"
    assert revised["record"]["valid_until"] == "2026-05-01T00:00:00.000Z"


# --- §7.3: relationship vocabulary ---------------------------------------------


def test_relation_vocabulary_has_thirty_terms() -> None:
    # 30 published in spec §7.3 + same_as added by P4-3 (§11.1).
    assert len(RELATION_TYPES) == 31
    for term in (
        "supports",
        "contradicts",
        "derived_from",
        "caused_by",
        "contributes_to",
        "before",
        "after",
        "refutes",
        "same_as",
    ):
        assert term in RELATION_TYPES


def test_all_vocabulary_terms_are_usable(core, actor) -> None:
    a = core.retain(actor, "semantic", {"text": "a"}, namespace_id="shared")["id"]
    b = core.retain(actor, "semantic", {"text": "b"}, namespace_id="shared")["id"]
    for term in sorted(RELATION_TYPES):
        out = core.relate(actor, a, b, term)
        assert out["status"] == "related"
    edges = core.store.relations_for(a)
    assert len(edges) == 31
    assert {e["rel_type"] for e in edges} == RELATION_TYPES


def test_unknown_relation_term_is_preserved_not_rejected(core, actor) -> None:
    """Extensibility without breaking older clients: a term outside the
    published vocabulary is stored and returned, never rejected."""
    a = core.retain(actor, "semantic", {"text": "a"}, namespace_id="shared")["id"]
    b = core.retain(actor, "semantic", {"text": "b"}, namespace_id="shared")["id"]
    out = core.relate(actor, a, b, "future_term")
    assert out["relation"]["rel_type"] == "future_term"
    edges = core.store.relations_for(a)
    assert edges[0]["rel_type"] == "future_term"


# --- §7.3: relation records carry the required dimensions -----------------------


def test_relation_edge_carries_temporal_validity_and_scope(core, actor) -> None:
    a = core.retain(actor, "semantic", {"text": "a"}, namespace_id="shared")["id"]
    b = core.retain(actor, "semantic", {"text": "b"}, namespace_id="shared")["id"]
    out = core.relate(
        actor,
        a,
        b,
        "depends_on",
        confidence=0.8,
        valid_from="2026-01-01T00:00:00.000Z",
        valid_until="2026-12-31T00:00:00.000Z",
        scope="project-x",
    )
    rel = out["relation"]
    # Direction (from/to), provenance, confidence/authority, temporal
    # validity, and scope — all on the relation record.
    assert rel["from_id"] == a and rel["to_id"] == b
    assert rel["created_by"] == actor.id
    assert rel["confidence"] == 0.8
    assert rel["authority"] == "proposed"
    assert rel["valid_from"] == "2026-01-01T00:00:00.000Z"
    assert rel["valid_until"] == "2026-12-31T00:00:00.000Z"
    assert rel["scope"] == "project-x"
    # Persisted columns and doc agree.
    row = core.store.conn.execute(
        "SELECT valid_from, valid_until, scope FROM relations WHERE id = ?",
        (rel["id"],),
    ).fetchone()
    assert (
        row["valid_from"],
        row["valid_until"],
        row["scope"],
    ) == (
        "2026-01-01T00:00:00.000Z",
        "2026-12-31T00:00:00.000Z",
        "project-x",
    )
    # Revision history: the relate op is in the event chain.
    import json as _json

    event = core.store.conn.execute(
        "SELECT op, payload FROM events ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    assert event["op"] == "memory_relate"
    assert _json.loads(event["payload"])["scope"] == "project-x"


# --- §7.2: causal explanations --------------------------------------------------


def test_evidence_levels_ladder() -> None:
    assert EVIDENCE_LEVELS == ("none", "anecdotal", "correlational", "experimental")


@pytest.mark.parametrize("level", EVIDENCE_LEVELS)
def test_causal_explanation_with_every_evidence_level(core, actor, level) -> None:
    out = core.retain(
        actor,
        "causal_explanation",
        {
            "cause": "wal checkpoint",
            "contributing_factors": ["load", "disk latency"],
            "mechanism": "fsync stall",
            "effect": "slow writes",
            "counterfactual": "no checkpoint",
            "evidence_level": level,
        },
        namespace_id="shared",
    )
    assert out["record"]["epistemics"]["claim_type"] == "causal"
    doc = out["record"]
    assert doc["payload"]["cause"] == "wal checkpoint"
    assert doc["payload"]["effect"] == "slow writes"
    assert doc["payload"]["evidence_level"] == level


def test_causal_explanation_rejects_bad_evidence_level(core, actor) -> None:
    with pytest.raises(SchemaError):
        core.retain(
            actor,
            "causal_explanation",
            {"cause": "c", "evidence_level": "bogus"},
            namespace_id="shared",
        )


# --- migration 3 backfill -------------------------------------------------------


def test_backfill_valid_intervals_from_doc(core, actor) -> None:
    result = core.retain(
        actor,
        "semantic",
        {"text": "backfill me"},
        namespace_id="shared",
        valid_from="2026-02-01T00:00:00.000Z",
        valid_until="2026-03-01T00:00:00.000Z",
    )
    # Simulate a pre-migration row: columns NULL, doc has the interval.
    core.store.conn.execute(
        "UPDATE records SET valid_from = NULL, valid_until = NULL WHERE id = ?",
        (result["id"],),
    )
    core.store._backfill_valid_intervals()
    row = core.store.conn.execute(
        "SELECT valid_from, valid_until FROM records WHERE id = ?",
        (result["id"],),
    ).fetchone()
    assert row["valid_from"] == "2026-02-01T00:00:00.000Z"
    assert row["valid_until"] == "2026-03-01T00:00:00.000Z"
