"""Phase 3 (P3-6): research-backed retrieval and consolidation refinement.

Spec §11.4 (generalization pipeline: non-linear evidence progression with a
validation method fit to the claim type), §11.3 (retrieval refinement: stale
derived records excluded from high-stakes retrieval or surfaced with an
explicit stale warning; `contradicts` relations surfaced; meta-memory facet),
and §11.10 (mental models: precomputed scoped syntheses with dependency-based
freshness; a view must not cite itself, a prior revision, or a descendant).
"""

from __future__ import annotations

import pytest

from synmory.derivation import DERIVED_FROM
from synmory.errors import AuthorityError, ConflictError, InvalidQuery, SchemaError


def _evidence(core, actor, text: str) -> str:
    return core.retain(
        actor, "evidence", {"text": text}, namespace_id="shared"
    )["id"]


def _derived(core, actor, inputs, *, text: str, repro="best_effort") -> str:
    return core.retain(
        actor,
        "observation",
        {"text": text},
        namespace_id="shared",
        derivation={
            "reproducibility": repro,
            "input_refs": list(inputs),
            "pipeline_version": "test",
        },
    )["id"]


# --- §11.4 generalization pipeline -------------------------------------------


def test_generalization_stage_retain_valid(core, agent_a):
    out = core.retain(
        agent_a,
        "observation",
        {
            "text": "a pattern",
            "generalization_stage": "candidate_pattern",
            "validation_method": "synthesis",
        },
        namespace_id="shared",
    )
    doc = core.store.get_record(out["id"])
    assert doc["payload"]["generalization_stage"] == "candidate_pattern"
    assert doc["payload"]["validation_method"] == "synthesis"


def test_generalization_unknown_stage_rejected(core, agent_a):
    with pytest.raises(SchemaError, match="unknown generalization_stage"):
        core.retain(
            agent_a,
            "observation",
            {"text": "x", "generalization_stage": "quantum_leap"},
            namespace_id="shared",
        )


def test_generalization_upward_requires_method(core, agent_a):
    with pytest.raises(SchemaError, match="validation_method"):
        core.retain(
            agent_a,
            "observation",
            {"text": "x", "generalization_stage": "hypothesis"},
            namespace_id="shared",
        )


def test_generalization_method_must_fit_stage(core, agent_a):
    # synthesis cannot establish a validated finding (the method must fit
    # the claim type).
    with pytest.raises(SchemaError, match="not fit for claim stage"):
        core.retain(
            agent_a,
            "observation",
            {
                "text": "x",
                "generalization_stage": "validated_finding",
                "validation_method": "synthesis",
            },
            namespace_id="shared",
        )


def test_generalization_empirical_requires_evidence(core, agent_a):
    with pytest.raises(SchemaError, match="evidence_refs"):
        core.retain(
            agent_a,
            "observation",
            {
                "text": "x",
                "generalization_stage": "validated_finding",
                "validation_method": "experiment",
            },
            namespace_id="shared",
        )
    # retain-level evidence_refs (provenance citations) also count.
    out = core.retain(
        agent_a,
        "observation",
        {
            "text": "x",
            "generalization_stage": "validated_finding",
            "validation_method": "experiment",
        },
        namespace_id="shared",
        evidence_refs=["doc://notes/field-notes.pdf"],
    )
    assert out["status"] == "stored"


def test_generalization_authoritative_requires_promoted_authority(core, agent_a):
    with pytest.raises(AuthorityError, match="promoted authority"):
        core.retain(
            agent_a,
            "observation",
            {
                "text": "x",
                "generalization_stage": "validated_finding",
                "validation_method": "authoritative_source",
            },
            namespace_id="shared",
        )


def test_generalization_authoritative_jump_allowed(core, owner):
    # §11.4: "A single authoritative source may establish some facts" — the
    # ladder is non-linear, so a human may jump straight to validated finding.
    out = core.retain(
        owner,
        "observation",
        {
            "text": "x",
            "generalization_stage": "validated_finding",
            "validation_method": "authoritative_source",
        },
        namespace_id="shared",
    )
    doc = core.store.get_record(out["id"])
    assert doc["epistemics"]["authority"] == "established"


def test_generalization_downward_move_needs_no_validation(core, owner):
    rid = core.retain(
        owner,
        "observation",
        {
            "text": "x",
            "generalization_stage": "validated_finding",
            "validation_method": "authoritative_source",
        },
        namespace_id="shared",
    )["id"]
    # non-linear: a downward move never requires validation
    out = core.revise(
        owner, rid, patch={"generalization_stage": "hypothesis"}
    )
    assert out["status"] == "revised"
    assert out["record"]["payload"]["generalization_stage"] == "hypothesis"


def test_revise_generalization_upward_fit_validation(core, agent_a):
    rid = core.retain(
        agent_a, "observation", {"text": "t"}, namespace_id="shared"
    )["id"]
    # synthesis is not fit for validated_finding
    with pytest.raises(SchemaError, match="not fit for claim stage"):
        core.revise(
            agent_a,
            rid,
            patch={
                "generalization_stage": "validated_finding",
                "validation_method": "synthesis",
            },
        )
    # experiment + cited evidence is fit
    ev = _evidence(core, agent_a, "experiment backing")
    out = core.revise(
        agent_a,
        rid,
        patch={
            "generalization_stage": "validated_finding",
            "validation_method": "experiment",
        },
        evidence_refs=[ev],
    )
    assert out["status"] == "revised"


# --- §11.3 retrieval refinement ----------------------------------------------


def _stale_pair(core, agent_a):
    """An evidence record plus a derived observation; revising the evidence
    marks the observation stale. Returns the *current* evidence revision id
    (the superseded source revision is not the live record)."""
    ev = _evidence(core, agent_a, "stale evidence source")
    obs = _derived(
        core, agent_a, [ev], text="stale derived claim"
    )
    core.revise(agent_a, ev, patch={"text": "stale evidence revised"})
    current_ev = core.store.current_id(ev) or ev
    return current_ev, obs


def test_stale_derived_included_with_warning_standard(core, agent_a):
    ev, obs = _stale_pair(core, agent_a)
    assert core.store.get_record(obs)["lifecycle"] == "stale"
    found = core.search(agent_a, "stale derived claim", namespaces=["shared"])
    item = next(
        r for r in found["results"] if r["record"]["id"] == obs
    )
    assert item["stale_warning"] == ["stale_dependency"]
    assert "stale" in item["meta_memory"]
    # evidence itself is current
    ev_item = next(
        r for r in found["results"] if r["record"]["id"] == ev
    )
    assert ev_item["stale_warning"] is None


def test_high_stakes_suppresses_stale(core, agent_a):
    ev, obs = _stale_pair(core, agent_a)
    found = core.search(
        agent_a,
        "stale derived claim",
        namespaces=["shared"],
        stakes="high",
    )
    ids = [r["record"]["id"] for r in found["results"]]
    assert obs not in ids
    assert ev in ids
    sup = {s["id"]: s for s in found["suppressed"]}
    assert sup[obs]["reasons"] == ["stale_dependency"]
    assert sup[obs]["warning"]


def test_high_stakes_suppresses_lost_reproducibility(core, agent_a):
    ev = _evidence(core, agent_a, "lost repro evidence")
    obs = _derived(
        core, agent_a, [ev], text="lost repro claim", repro="lost"
    )
    found = core.search(
        agent_a, "lost repro claim", namespaces=["shared"], stakes="high"
    )
    ids = [r["record"]["id"] for r in found["results"]]
    assert obs not in ids
    sup = {s["id"]: s for s in found["suppressed"]}
    assert sup[obs]["reasons"] == ["rederivation_required"]
    # but the record is flagged for re-derivation on the envelope
    assert core.store.get_record(obs)["derivation"]["rederivation_required"]


def test_contradicts_surfaced(core, agent_a):
    a = core.retain(
        agent_a,
        "semantic",
        {"text": "contradict record alpha"},
        namespace_id="shared",
    )["id"]
    b = core.retain(
        agent_a,
        "semantic",
        {"text": "contradict record beta"},
        namespace_id="shared",
    )["id"]
    assert core.relate(agent_a, a, b, "contradicts")["status"] == "related"
    found = core.search(
        agent_a, "contradict record alpha", namespaces=["shared"]
    )
    item = next(
        r for r in found["results"] if r["record"]["id"] == a
    )
    assert item["contradictions"] == [b]
    assert "contradictory" in item["meta_memory"]


def test_meta_memory_facets(core, agent_a, owner):
    # unknown: no evidence at all
    u = core.retain(
        agent_a,
        "semantic",
        {"text": "facet unknown record"},
        namespace_id="shared",
    )["id"]
    # weakly supported: cited evidence but agent-level authority
    ev = _evidence(core, agent_a, "facet evidence")
    w = _derived(core, agent_a, [ev], text="facet weak claim")
    # known: cited evidence + promoted (human) authority
    k = core.retain(
        owner,
        "semantic",
        {"text": "facet known record"},
        namespace_id="shared",
        evidence_refs=[ev],
    )["id"]
    found = core.search(agent_a, "facet", namespaces=["shared"], limit=10)
    items = {r["record"]["id"]: r for r in found["results"]}
    assert "unknown" in items[u]["meta_memory"]
    assert "weakly_supported" in items[w]["meta_memory"]
    assert "known" in items[k]["meta_memory"]


def test_search_invalid_stakes_rejected(core, agent_a):
    with pytest.raises(InvalidQuery):
        core.search(agent_a, "anything", stakes="critical")


# --- §11.10 mental models and synthesized views -------------------------------


def test_synthesize_view_is_derived_with_fingerprint(core, agent_a):
    ev = _evidence(core, agent_a, "view source one")
    out = core.synthesize_view(
        agent_a,
        "What is X?",
        "X is Y",
        [ev],
        scope="project-x",
    )
    doc = core.store.get_record(out["id"])
    assert doc["record_type"] == "mental_model"
    assert doc["payload"]["question"] == "What is X?"
    assert doc["payload"]["scope"] == "project-x"
    assert doc["derivation"]["reproducibility"] == "best_effort"
    assert doc["derivation"]["input_refs"] == [ev]
    assert doc["derivation"]["source_fingerprint"]
    assert doc["lifecycle"] == "active"


def test_synthesize_view_stale_on_source_revision(core, agent_a):
    """Freshness is determined from dependency revisions, not elapsed time."""
    ev = _evidence(core, agent_a, "view source two")
    view = core.synthesize_view(agent_a, "Q?", "A", [ev])["id"]
    # immediately after creation the view is current
    assert core.store.get_record(view)["lifecycle"] == "active"
    core.revise(agent_a, ev, patch={"text": "view source revised"})
    # the source revision marks the view stale transitively
    assert core.store.get_record(view)["lifecycle"] == "stale"


def test_synthesize_view_descendant_cycle_rejected(core, agent_a):
    """A synthesized view must not cite itself, a prior revision, or a
    descendant in its own dependency chain as evidence."""
    ev = _evidence(core, agent_a, "cycle view source")
    v1 = core.synthesize_view(agent_a, "Q1?", "A1", [ev])["id"]
    v2 = core.synthesize_view(agent_a, "Q2?", "A2", [v1])["id"]
    # v2 depends on v1; adding v1 -> v2 closes a derivation cycle
    with pytest.raises(ConflictError, match="derivation dependency cycle"):
        core.relate(agent_a, v1, v2, DERIVED_FROM)
