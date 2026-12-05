"""P4-3 — entity resolution (§11.1).

Entity resolution is distinct from record dedupe. Automatic merges are
restricted to candidates within the same namespace, source class, and
authority tier. Anything crossing an agent, namespace, scope, or authority
boundary becomes a `merge_proposal` review record (never auto-applied) and is
quarantined when it looks adversarial. Rejected proposals remain auditable.
"""

from __future__ import annotations

import pytest

from synmory.errors import (
    AuthorizationError,
    ConflictError,
    InvalidQuery,
    NotFound,
    SchemaError,
)
from synmory.identity import agent_actor, human_actor


# --- automatic merge (same boundary) ---------------------------------------


def test_auto_merge_within_same_boundary(core, agent_a, agent_b) -> None:
    e1 = core.retain(agent_a, "entity", {"name": "  OpenCode ", "aliases": ["OC"]})
    e2 = core.retain(agent_a, "entity", {"name": "opencode", "identifiers": ["oc"]})
    result = core.resolve_entities(agent_a, e1["id"], e2["id"])
    assert result["status"] == "merged"
    assert "opencode" in result["matched_names"]
    assert result["relation"]["rel_type"] == "same_as"
    # the relation is recorded in the store
    assert core.store.find_same_as(e1["id"], e2["id"]) is not None


def test_auto_merge_is_idempotent(core, agent_a) -> None:
    e1 = core.retain(agent_a, "entity", {"name": "Alpha"})
    e2 = core.retain(agent_a, "entity", {"name": "alpha"})
    core.resolve_entities(agent_a, e1["id"], e2["id"])
    second = core.resolve_entities(agent_a, e1["id"], e2["id"])
    assert second["status"] == "already_merged"
    assert second["relation"]["rel_type"] == "same_as"


def test_name_matching_is_normalized(core, agent_a) -> None:
    # casefold + whitespace collapse: " OpenCode " == "opencode"
    e1 = core.retain(agent_a, "entity", {"name": "   Spaces   Here  "})
    e2 = core.retain(agent_a, "entity", {"name": "spaces here"})
    result = core.resolve_entities(agent_a, e1["id"], e2["id"])
    assert result["status"] == "merged"


def test_no_overlap_does_not_auto_merge(core, agent_a) -> None:
    e1 = core.retain(agent_a, "entity", {"name": "Zebra"})
    e2 = core.retain(agent_a, "entity", {"name": "Quokka"})
    result = core.resolve_entities(agent_a, e1["id"], e2["id"])
    # no overlapping identity -> a proposal (no auto-merge), not quarantined
    assert result["status"] == "proposal_created"
    assert core.store.find_same_as(e1["id"], e2["id"]) is None


# --- cross-boundary -> proposal --------------------------------------------


def test_cross_authority_boundary_creates_quarantined_proposal(
    core, agent_a, owner
) -> None:
    low = core.retain(agent_a, "entity", {"name": "OpenCode"})  # agent_observed
    high = core.retain(owner, "entity", {"name": "OpenCode"})  # established
    result = core.resolve_entities(agent_a, low["id"], high["id"])
    assert result["status"] == "proposal_created"
    assert result["quarantined"] is True
    # no automatic merge happened
    assert core.store.find_same_as(low["id"], high["id"]) is None
    # the proposal record carries the required content
    doc = core.store.get_record(result["proposal_id"])
    assert doc["record_type"] == "review"
    assert doc["subtype"] == "merge_proposal"
    assert doc["payload"]["entity_a"] == low["id"]
    assert doc["payload"]["entity_b"] == high["id"]
    assert doc["payload"]["requesting_actor"] == agent_a.id
    assert "synmory.entity.merge_proposal" in doc["required_features"]


def test_cross_namespace_agent_requester_is_quarantined(core, agent_a, agent_b) -> None:
    # agent_b can only see "shared"; agent_a likewise. Use a shared entity and a
    # second-namespace entity retained by a cross-ns agent.
    cross_agent = agent_actor(
        "agent:cross", namespaces=frozenset({"shared", "other"})
    )
    e_shared = core.retain(agent_a, "entity", {"name": "Boundary"})
    e_other = core.retain(
        cross_agent, "entity", {"name": "Boundary"}, namespace_id="other"
    )
    result = core.resolve_entities(cross_agent, e_shared["id"], e_other["id"])
    assert result["status"] == "proposal_created"
    assert result["quarantined"] is True


def test_cross_namespace_human_requester_not_quarantined(core) -> None:
    human2 = human_actor("human:ns", namespaces=frozenset({"shared", "other"}))
    e_a = core.retain(human2, "entity", {"name": "Boundary"}, namespace_id="shared")
    e_b = core.retain(human2, "entity", {"name": "Boundary"}, namespace_id="other")
    result = core.resolve_entities(human2, e_a["id"], e_b["id"])
    assert result["status"] == "proposal_created"
    assert result["quarantined"] is False


# --- proposal decision ------------------------------------------------------


def test_agent_cannot_decide_quarantined_proposal(core, agent_a, agent_b, owner) -> None:
    low = core.retain(agent_a, "entity", {"name": "OpenCode"})
    high = core.retain(owner, "entity", {"name": "OpenCode"})
    result = core.resolve_entities(agent_a, low["id"], high["id"])
    assert result["quarantined"] is True
    with pytest.raises(AuthorizationError):
        core.resolve_merge_proposal(agent_b, result["proposal_id"], "approve")


def test_agent_lacks_memory_admin(core, agent_a, agent_b) -> None:
    low = core.retain(
        agent_a, "entity", {"name": "Thing"}, authority="hypothesis"
    )
    high = core.retain(agent_a, "entity", {"name": "thing"}, authority="proposed")
    result = core.resolve_entities(agent_a, low["id"], high["id"])
    assert result["status"] == "proposal_created"
    assert result["quarantined"] is False
    with pytest.raises(AuthorizationError):
        core.resolve_merge_proposal(agent_b, result["proposal_id"], "approve")


def test_human_can_approve_quarantined_proposal(core, agent_a, owner) -> None:
    low = core.retain(agent_a, "entity", {"name": "OpenCode"})
    high = core.retain(owner, "entity", {"name": "OpenCode"})
    result = core.resolve_entities(agent_a, low["id"], high["id"])
    decided = core.resolve_merge_proposal(
        owner, result["proposal_id"], "approve", reason="same tool"
    )
    assert decided["status"] == "approved"
    assert core.store.find_same_as(low["id"], high["id"]) is not None


def test_already_decided_raises_conflict(core, agent_a, owner) -> None:
    low = core.retain(agent_a, "entity", {"name": "OpenCode"})
    high = core.retain(owner, "entity", {"name": "OpenCode"})
    result = core.resolve_entities(agent_a, low["id"], high["id"])
    core.resolve_merge_proposal(owner, result["proposal_id"], "approve")
    with pytest.raises(ConflictError):
        core.resolve_merge_proposal(owner, result["proposal_id"], "reject")


def test_rejected_proposal_remains_auditable(core, agent_a, owner) -> None:
    low = core.retain(agent_a, "entity", {"name": "OpenCode"})
    high = core.retain(owner, "entity", {"name": "OpenCode"}, authority="verified")
    result = core.resolve_entities(agent_a, low["id"], high["id"])
    core.resolve_merge_proposal(
        owner, result["proposal_id"], "reject", reason="different projects"
    )
    # no merge was applied
    assert core.store.find_same_as(low["id"], high["id"]) is None
    # the decision is recorded in history (auditable)
    history = core.history(owner, result["proposal_id"])
    assert history["count"] == 2
    assert history["revisions"][-1]["payload"]["verdict"] == "reject"


def test_cross_namespace_approve_is_blocked(core) -> None:
    human2 = human_actor("human:ns", namespaces=frozenset({"shared", "other"}))
    e_a = core.retain(human2, "entity", {"name": "Boundary"}, namespace_id="shared")
    e_b = core.retain(human2, "entity", {"name": "Boundary"}, namespace_id="other")
    result = core.resolve_entities(human2, e_a["id"], e_b["id"])
    with pytest.raises(AuthorizationError) as exc:
        core.resolve_merge_proposal(human2, result["proposal_id"], "approve")
    assert "cross-namespace" in str(exc.value)


# --- input validation / no-leak --------------------------------------------


def test_non_entity_record_raises_schema_error(core, agent_a) -> None:
    entity = core.retain(agent_a, "entity", {"name": "Entity"})
    note = core.retain(agent_a, "semantic", {"statement": "not an entity"})
    with pytest.raises(SchemaError):
        core.resolve_entities(agent_a, entity["id"], note["id"])


def test_hidden_entity_no_leak(core, agent_a, agent_b) -> None:
    visible = core.retain(agent_a, "entity", {"name": "Visible"})
    hidden = core.retain(
        agent_a, "entity", {"name": "Visible"}, access_scope="private"
    )
    # agent_b cannot read agent_a's private record; it must be reported as
    # not-found, not resolved against
    with pytest.raises(NotFound):
        core.resolve_entities(agent_b, visible["id"], hidden["id"])


def test_self_resolution_rejected(core, agent_a) -> None:
    e1 = core.retain(agent_a, "entity", {"name": "Solo"})
    with pytest.raises(SchemaError):
        core.resolve_entities(agent_a, e1["id"], e1["id"])


def test_invalid_decision_rejected(core, agent_a, owner) -> None:
    low = core.retain(agent_a, "entity", {"name": "OpenCode"})
    high = core.retain(owner, "entity", {"name": "OpenCode"})
    result = core.resolve_entities(agent_a, low["id"], high["id"])
    with pytest.raises(InvalidQuery):
        core.resolve_merge_proposal(owner, result["proposal_id"], "maybe")


def test_inaccessible_proposal_no_leak(core, agent_a, owner) -> None:
    # owner (shared-only) cannot see an "other"-namespace proposal
    cross_agent = agent_actor(
        "agent:cross", namespaces=frozenset({"shared", "other"})
    )
    # doc_a is in "other", so the proposal is retained there; owner (shared-only)
    # cannot read it -> NotFound, no leak
    e_a = core.retain(
        cross_agent, "entity", {"name": "Boundary"}, namespace_id="other"
    )
    e_b = core.retain(agent_a, "entity", {"name": "Boundary"})
    result = core.resolve_entities(cross_agent, e_a["id"], e_b["id"])
    with pytest.raises(NotFound):
        core.resolve_merge_proposal(owner, result["proposal_id"], "approve")


# --- candidates -------------------------------------------------------------


def test_entity_candidates_lists_overlapping_ids(core, agent_a) -> None:
    target = core.retain(agent_a, "entity", {"name": "OpenCode", "aliases": ["OC"]})
    match = core.retain(agent_a, "entity", {"name": "opencode", "identifiers": ["oc"]})
    other = core.retain(agent_a, "entity", {"name": "Unrelated"})
    result = core.entity_candidates(agent_a, target["id"])
    ids = [c["id"] for c in result["candidates"]]
    assert match["id"] in ids
    assert other["id"] not in ids
    entry = next(c for c in result["candidates"] if c["id"] == match["id"])
    assert "opencode" in entry["matched_names"]


def test_entity_candidates_flags_merged(core, agent_a) -> None:
    a = core.retain(agent_a, "entity", {"name": "OpenCode"})
    b = core.retain(agent_a, "entity", {"name": "opencode"})
    core.resolve_entities(agent_a, a["id"], b["id"])
    result = core.entity_candidates(agent_a, a["id"])
    entry = next(c for c in result["candidates"] if c["id"] == b["id"])
    assert entry["already_merged"] is True


def test_entity_candidates_sorted_by_overlap_size(core, agent_a) -> None:
    target = core.retain(
        agent_a,
        "entity",
        {"name": "OpenCode", "aliases": ["OC"], "identifiers": ["code"]},
    )
    # one candidate sharing one name, one sharing two
    one_match = core.retain(agent_a, "entity", {"name": "opencode"})
    two_matches = core.retain(agent_a, "entity", {"name": "oc", "identifiers": ["code"]})
    result = core.entity_candidates(agent_a, target["id"])
    ids = [c["id"] for c in result["candidates"]]
    assert ids[0] == two_matches["id"]
    assert ids[-1] == one_match["id"]
