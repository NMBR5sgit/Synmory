"""Phase 3 (P3-3): evidence and derived observations tests.

Spec §6.3 (distinct layers; never discard source evidence merely because a
summary exists) and §11.3 (evidence-grounded consolidation: derived-record
immutability, acyclic derivation DAG, canonical evidence roots, source
fingerprints, transitive stale marking, reproducibility).
"""

from __future__ import annotations

import pytest

from synmory.core import MemoryCore
from synmory.derivation import (
    CONDITIONAL_DEPENDENCY_TYPES,
    DERIVED_FROM,
    DERIVED_LAYER_TYPES,
    REPRODUCIBILITY_VALUES,
    compute_source_fingerprint,
)
from synmory.errors import ConflictError, SchemaError
from synmory.identity import agent_actor
from synmory.schema import MemoryRecord
from synmory.ids import uuid7_str


def _rogue_derived_doc(core, record_id: str, input_refs: list[str]) -> dict:
    """A hand-crafted derived record inserted below the retain path, to
    exercise DAG guards against adversarial pre-existing state."""
    record = MemoryRecord(
        id=record_id,
        record_type="observation",
        namespace_id="shared",
        payload={"text": "rogue"},
        owner_id="agent:rogue",
        creator={"actor_id": "agent:rogue", "kind": "agent"},
        provenance={"actor_id": "agent:rogue", "operation_id": uuid7_str()},
        epistemics={
            "claim_type": "observation",
            "confidence": 0.5,
            "authority": "agent_observed",
            "validation_state": "unvalidated",
        },
        derivation={"reproducibility": "best_effort", "input_refs": input_refs},
    )
    doc = record.to_dict()
    core.store.insert_record(doc, actor_id="agent:rogue")
    return doc


@pytest.fixture()
def core(tmp_path):
    instance = MemoryCore.open(tmp_path)
    try:
        yield instance
    finally:
        instance.close()


@pytest.fixture()
def actor():
    return agent_actor("agent:p33", namespaces=frozenset({"shared"}))


def _evidence(core, actor, text="raw excerpt") -> str:
    return core.retain(
        actor, "evidence", {"text": text}, namespace_id="shared"
    )["id"]


def _derived(core, actor, inputs, *, repro="exact", rtype="observation") -> str:
    return core.retain(
        actor,
        rtype,
        {"text": "derived claim"},
        namespace_id="shared",
        derivation={"reproducibility": repro, "input_refs": list(inputs)},
    )["id"]


# --- §6.3: derived layers and retention rule ---------------------------------


def test_derived_layer_types_match_section_6_3() -> None:
    assert DERIVED_LAYER_TYPES == frozenset(
        {"observation", "mental_model", "procedure", "reflective", "causal_explanation"}
    )
    assert REPRODUCIBILITY_VALUES == ("exact", "best_effort", "lost")
    assert CONDITIONAL_DEPENDENCY_TYPES == frozenset(
        {"supports", "generalizes", "specializes"}
    )


def test_retention_rule_source_evidence_survives_summary(core, actor) -> None:
    ev = _evidence(core, actor)
    obs = _derived(core, actor, [ev])
    # Creating the summary did not touch the source evidence.
    assert core.store.get_record(ev)["lifecycle"] == "active"
    assert core.store.get_record(obs)["lifecycle"] == "active"
    # Retention rule (§6.3): source evidence must never be discarded merely
    # because a summary exists — deletion is blocked while dependents exist.
    assert core.deletion_blockers(ev) == [obs]
    assert core.deletion_blockers(obs) == []


def test_handwritten_derived_layer_type_without_block_is_atomic(core, actor) -> None:
    # A human-written procedure with no derivation block is an atomic
    # memory, not a derived record: no §11.3 enforcement.
    result = core.retain(
        actor,
        "procedure",
        {"title": "t", "steps": [{"action": "a"}]},
        namespace_id="shared",
    )
    doc = result["record"]
    assert doc["derivation"] is None
    assert "synmory.derivation.immutable" not in doc["required_features"]


# --- §11.3: reproducibility and source fingerprint ----------------------------


def test_derivation_block_requires_reproducibility(core, actor) -> None:
    ev = _evidence(core, actor)
    with pytest.raises(SchemaError):
        core.retain(
            actor,
            "observation",
            {"text": "t"},
            namespace_id="shared",
            derivation={"input_refs": [ev]},
        )


def test_derivation_block_rejects_unknown_reproducibility(core, actor) -> None:
    ev = _evidence(core, actor)
    with pytest.raises(SchemaError):
        core.retain(
            actor,
            "observation",
            {"text": "t"},
            namespace_id="shared",
            derivation={"reproducibility": "bogus", "input_refs": [ev]},
        )


def test_derivation_block_requires_input_citations(core, actor) -> None:
    with pytest.raises(SchemaError):
        core.retain(
            actor,
            "observation",
            {"text": "t"},
            namespace_id="shared",
            derivation={"reproducibility": "exact"},
        )


def test_reproducibility_lost_flags_rederivation(core, actor) -> None:
    result = core.retain(
        actor,
        "observation",
        {"text": "t"},
        namespace_id="shared",
        derivation={"reproducibility": "lost"},
    )
    doc = result["record"]
    assert doc["derivation"]["reproducibility"] == "lost"
    assert doc["derivation"]["rederivation_required"] is True
    assert doc["derivation"]["source_fingerprint"]


def test_source_fingerprint_tracks_dependency_versions(core, actor) -> None:
    ev = _evidence(core, actor)
    obs = _derived(core, actor, [ev])
    expected = compute_source_fingerprint(
        [
            (
                ev,
                core.store.get_record(ev)["integrity"]["content_hash"],
                1,
            )
        ]
    )
    assert core.store.get_record(obs)["derivation"]["source_fingerprint"] == expected

    # Source revision: the dependent is stale, and a fresh derivation
    # fingerprints the new dependency version set.
    out = core.revise(actor, ev, patch={"text": "updated excerpt"})
    assert out["stale_dependents"] == [obs]
    obs2 = _derived(core, actor, [ev])
    assert (
        core.store.get_record(obs2)["derivation"]["source_fingerprint"]
        != expected
    )
    # The re-derivation is current: not stale, fingerprint matches the
    # current source hash.
    assert core.store.get_record(obs2)["lifecycle"] == "active"
    assert (
        core.store.get_record(obs2)["derivation"]["source_fingerprint"]
        == compute_source_fingerprint(
            [
                (
                    ev,
                    core.store.get_record(core.store.current_id(ev))[
                        "integrity"
                    ]["content_hash"],
                    2,
                )
            ]
        )
    )


def test_derived_record_declares_immutable_feature(core, actor) -> None:
    ev = _evidence(core, actor)
    obs = _derived(core, actor, [ev])
    assert (
        "synmory.derivation.immutable"
        in core.store.get_record(obs)["required_features"]
    )


# --- §11.3: canonical evidence root -------------------------------------------


def test_external_reference_is_canonical_root(core, actor) -> None:
    obs = core.retain(
        actor,
        "observation",
        {"text": "t"},
        namespace_id="shared",
        derivation={
            "reproducibility": "exact",
            "input_refs": ["doc://reports/q3.pdf"],
        },
    )["id"]
    assert core.store.get_record(obs)["derivation"]["source_fingerprint"]


def test_chained_derivation_reaches_canonical(core, actor) -> None:
    ev = _evidence(core, actor)
    first = _derived(core, actor, [ev])
    second = _derived(core, actor, [first])
    assert core.store.get_record(second)["lifecycle"] == "active"


def test_summary_only_chain_rejected(core, actor) -> None:
    # Rogue circular chain with no canonical root, inserted below the
    # retain path. A new derived record chaining only through it must fail.
    r1, r2 = uuid7_str(), uuid7_str()
    _rogue_derived_doc(core, r1, [r2])
    _rogue_derived_doc(core, r2, [r1])
    with pytest.raises(SchemaError, match="canonical evidence"):
        _derived(core, actor, [r1])


# --- §11.3: acyclic derivation DAG --------------------------------------------


def test_derivation_cycle_blocked_via_relate(core, actor) -> None:
    ev = _evidence(core, actor)
    obs = _derived(core, actor, [ev])
    # obs -> ev already; adding ev -> obs closes a cycle.
    with pytest.raises(ConflictError, match="derivation dependency cycle"):
        core.relate(actor, ev, obs, DERIVED_FROM)
    # The edge was not committed.
    assert core.store.iter_relation_rows() == []


def test_ordinary_semantic_cycle_allowed(core, actor) -> None:
    # Two non-derived records supporting each other: an ordinary semantic
    # cycle, not a derivation dependency — the spec allows it.
    a = core.retain(actor, "semantic", {"text": "a"}, namespace_id="shared")["id"]
    b = core.retain(actor, "semantic", {"text": "b"}, namespace_id="shared")["id"]
    assert core.relate(actor, a, b, "supports")["status"] == "related"
    assert core.relate(actor, b, a, "supports")["status"] == "related"


def test_uncited_supports_edge_is_not_a_dependency(core, actor) -> None:
    ev = _evidence(core, actor)
    obs_a = _derived(core, actor, [ev])
    obs_b = _derived(core, actor, [ev])
    # obs_b is not among obs_a's inputs, so this supports edge is semantic,
    # not a derivation dependency: even the reverse is allowed.
    assert core.relate(actor, obs_a, obs_b, "supports")["status"] == "related"
    assert core.relate(actor, obs_b, obs_a, "supports")["status"] == "related"


def test_conditional_supports_edge_can_form_cycle(core, actor) -> None:
    # obs_a cites obs_b as an input; obs_b citing obs_a back closes a cycle.
    ev = _evidence(core, actor)
    obs_b = _derived(core, actor, [ev])
    obs_a = _derived(core, actor, [ev, obs_b])
    # An input citation is a DAG edge: obs_a -> obs_b.
    adjacency = core._derivation_adjacency()
    assert obs_b in adjacency[obs_a]
    # A supports edge to a non-input is semantic, not a dependency: allowed
    # even when it points back at a citing record's source.
    assert core.relate(actor, obs_a, ev, "supports")["status"] == "related"
    # A derived_from edge from obs_b back to obs_a would be a cycle:
    with pytest.raises(ConflictError, match="derivation dependency cycle"):
        core.relate(actor, obs_b, obs_a, DERIVED_FROM)


# --- §11.3: derived-record immutability across revisions -----------------------


def test_revise_derived_creates_new_revision_with_derived_from_link(core, actor) -> None:
    ev = _evidence(core, actor)
    rev1 = _derived(core, actor, [ev])
    out = core.revise(actor, rev1, patch={"text": "reconsolidated"})
    assert out["status"] == "revised"
    rev2 = out["id"]
    assert rev2 != rev1

    doc = core.store.get_record(rev2)
    # The correction links to the prior derived revision.
    links = {
        (rel["rel_type"], rel["target_id"]) for rel in doc["relationships"]
    }
    assert (DERIVED_FROM, rev1) in links
    # The derivation block is preserved: provenance is never shed.
    assert doc["derivation"]["reproducibility"] == "exact"
    assert doc["derivation"]["input_refs"] == [ev]
    assert doc["derivation"]["source_fingerprint"]
    # The prior revision remains auditable with its original content.
    old = core.store.get_record(rev1)
    assert old["lifecycle"] == "superseded"
    assert old["payload"]["text"] == "derived claim"
    # The correction is not marked stale by its own source change.
    assert out["stale_dependents"] == []


def test_revise_carries_over_relationships_for_plain_records(core, actor) -> None:
    b = core.retain(actor, "semantic", {"text": "b"}, namespace_id="shared")["id"]
    rid = core.retain(
        actor,
        "semantic",
        {"text": "revisable"},
        namespace_id="shared",
        relationships=[{"rel_type": "supports", "target_id": b}],
    )["id"]
    out = core.revise(actor, rid, patch={"text": "changed"})
    doc = core.store.get_record(out["id"])
    assert {"rel_type": "supports", "target_id": b} in doc["relationships"]


# --- §11.3: source fingerprints, transitive stale marking ----------------------


def test_source_revision_marks_dependent_stale(core, actor) -> None:
    ev = _evidence(core, actor)
    obs = _derived(core, actor, [ev])
    out = core.revise(actor, ev, patch={"text": "changed source"})
    assert out["stale_dependents"] == [obs]
    assert core.store.get_record(obs)["lifecycle"] == "stale"
    # The stale mark is in the event chain with a reason.
    row = core.store.conn.execute(
        "SELECT op, payload FROM events "
        "WHERE op = 'memory_stale_mark' ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    assert row is not None
    import json as _json

    assert _json.loads(row["payload"])["reason"] == "source_revised"


def test_transitive_stale_marking(core, actor) -> None:
    ev = _evidence(core, actor)
    first = _derived(core, actor, [ev])
    second = _derived(core, actor, [first])
    out = core.revise(actor, ev, patch={"text": "changed source"})
    assert set(out["stale_dependents"]) == {first, second}
    assert core.store.get_record(first)["lifecycle"] == "stale"
    assert core.store.get_record(second)["lifecycle"] == "stale"


def test_stale_marking_resolves_inputs_by_root(core, actor) -> None:
    ev = _evidence(core, actor)
    obs = _derived(core, actor, [ev])
    # The dependent cites revision 1 of the source; revise moves the current
    # revision to a new id but keeps the root. Stale marking must resolve.
    out = core.revise(actor, ev, patch={"text": "v2"})
    assert out["stale_dependents"] == [obs]
    current = core.store.current_id(ev)
    assert current != ev
    assert core.store.get_record(obs)["lifecycle"] == "stale"


def test_invalidate_source_public_api(core, actor) -> None:
    ev = _evidence(core, actor)
    obs = _derived(core, actor, [ev])
    out = core.invalidate_source(
        actor, ev, reason="deleted_by_admin"
    )
    assert out["status"] == "invalidated"
    assert out["stale_dependents"] == [obs]
    assert core.store.get_record(obs)["lifecycle"] == "stale"


def test_stale_record_not_remarked(core, actor) -> None:
    ev = _evidence(core, actor)
    obs = _derived(core, actor, [ev])
    core.revise(actor, ev, patch={"text": "changed source"})
    first = core.store.conn.execute(
        "SELECT COUNT(*) FROM events WHERE op = 'memory_stale_mark'"
    ).fetchone()[0]
    out = core.invalidate_source(actor, ev, reason="deleted_by_admin")
    second = core.store.conn.execute(
        "SELECT COUNT(*) FROM events WHERE op = 'memory_stale_mark'"
    ).fetchone()[0]
    # Already-stale dependents are reported, not re-marked.
    assert out["stale_dependents"] == [obs]
    assert second == first


def test_deletion_blockers_are_transitive(core, actor) -> None:
    ev = _evidence(core, actor)
    first = _derived(core, actor, [ev])
    second = _derived(core, actor, [first])
    blockers = core.deletion_blockers(ev)
    assert set(blockers) == {first, second}
    assert blockers == sorted(blockers)
    assert core.deletion_blockers(first) == [second]
