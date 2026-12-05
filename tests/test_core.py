from __future__ import annotations

import pytest

from conftest import procedure_payload
from synmory.errors import (
    AuthorizationError,
    AuthorityError,
    ConflictError,
    NotFound,
    SchemaError,
)
from synmory.identity import Actor, agent_actor, human_actor


def test_retain_and_get(core, agent_a) -> None:
    result = core.retain(agent_a, "procedure", procedure_payload(), subtype="skill")
    assert result["status"] == "stored"
    fetched = core.get(agent_a, result["id"])
    assert fetched["record"]["id"] == result["id"]
    assert fetched["record"]["provenance"]["actor_id"] == agent_a.id
    assert fetched["record"]["epistemics"]["authority"] == "agent_observed"
    assert fetched["record"]["integrity"]["content_hash"]


def test_retain_requires_valid_record_type(core, agent_a) -> None:
    with pytest.raises(SchemaError):
        core.retain(agent_a, "not_a_type", {"title": "x"})


def test_agent_cannot_self_promote(core, agent_a) -> None:
    with pytest.raises(AuthorityError):
        core.retain(agent_a, "semantic", {"text": "x"}, authority="user_confirmed")


def test_human_can_confirm_via_revision(core, agent_a, owner) -> None:
    stored = core.retain(agent_a, "semantic", {"statement": "deploys need a backup"})
    confirmed = core.revise(owner, stored["id"], authority="user_confirmed")
    assert confirmed["record"]["epistemics"]["authority"] == "user_confirmed"
    with pytest.raises(AuthorityError):
        core.revise(agent_a, confirmed["id"], patch={"statement": "changed"})


def test_idempotency_key_returns_original(core, agent_a) -> None:
    first = core.retain(
        agent_a, "semantic", {"statement": "idempotent"}, idempotency_key="k-1"
    )
    second = core.retain(
        agent_a, "semantic", {"statement": "different"}, idempotency_key="k-1"
    )
    assert second["status"] == "duplicate"
    assert second["id"] == first["id"]
    assert second["duplicate"] is True


def test_revision_history_is_preserved(core, agent_a, agent_b) -> None:
    first = core.retain(agent_a, "procedure", procedure_payload())
    second = core.revise(
        agent_a, first["id"], patch={"expected_result": "ready"}, expected_revision=1
    )
    assert second["record"]["revision"]["number"] == 2
    assert second["record"]["revision"]["supersedes_id"] == first["id"]
    history = core.history(agent_b, first["id"])
    assert history["count"] == 2
    assert history["current_id"] == second["id"]
    old = core.get(agent_b, first["id"])
    assert old["record"]["lifecycle"] == "superseded"
    assert old["current_id"] == second["id"]


def test_optimistic_concurrency_conflict(core, agent_a) -> None:
    first = core.retain(agent_a, "semantic", {"statement": "v1"})
    with pytest.raises(ConflictError):
        core.revise(agent_a, first["id"], patch={"statement": "v2"}, expected_revision=7)


def test_relations_and_one_hop_traversal(core, agent_a) -> None:
    left = core.retain(agent_a, "procedure", procedure_payload("left"))
    right = core.retain(agent_a, "evidence", {"title": "right"})
    core.relate(agent_a, left["id"], right["id"], "validated_by")
    traversal = core.traversals(agent_a, left["id"])
    assert traversal["count"] == 1
    assert traversal["edges"][0]["relation"]["rel_type"] == "validated_by"
    assert traversal["edges"][0]["record"]["id"] == right["id"]


def test_self_relation_rejected(core, agent_a) -> None:
    stored = core.retain(agent_a, "semantic", {"statement": "self"})
    with pytest.raises(ConflictError):
        core.relate(agent_a, stored["id"], stored["id"], "supports")


def test_private_record_is_hidden_from_other_agents(core, agent_a, agent_b) -> None:
    stored = core.retain(
        agent_a,
        "semantic",
        {"statement": "alpha private note"},
        access_scope="private",
    )
    with pytest.raises(NotFound):
        core.get(agent_b, stored["id"])
    assert core.search(agent_b, "alpha private note")["results"] == []
    assert core.search(agent_a, "alpha private note")["results"]


def test_namespace_isolation(core, agent_a) -> None:
    stored = core.retain(agent_a, "semantic", {"statement": "shared"}, namespace_id="shared")
    outsider = Actor(id="agent:out", kind="agent", namespaces=frozenset({"other"}))
    with pytest.raises(NotFound):
        core.get(outsider, stored["id"])


def test_write_to_ungranted_namespace_is_denied(core) -> None:
    scoped = agent_actor("agent:scoped", namespaces=frozenset({"team"}))
    with pytest.raises(AuthorizationError):
        core.retain(scoped, "semantic", {"statement": "nope"}, namespace_id="shared")
    assert core.retain(
        scoped, "semantic", {"statement": "yes"}, namespace_id="team"
    )["status"] == "stored"


def test_cross_namespace_relation_denied(core, agent_a) -> None:
    multi = agent_actor(
        "agent:multins", namespaces=frozenset({"shared", "team"})
    )
    left = core.retain(multi, "semantic", {"statement": "left"})
    right = core.retain(
        multi, "semantic", {"statement": "right"}, namespace_id="team"
    )
    with pytest.raises(Exception):
        core.relate(multi, left["id"], right["id"], "supports")


def test_core_status_reports_integrity(core) -> None:
    status = core.status()
    assert status["ready"] is True
    assert status["recovery"]["event_chain"]["ok"] is True
    assert status["stats"]["journal_mode"].lower() == "wal"
