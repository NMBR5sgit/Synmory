"""Phase 4 (P4-7, §10.5): the Reflect synthesis operation.

Covers: verbatim answer from the most authoritative support, authority-
weighted confidence, internal and external unresolved conflicts, derived
conclusion creation (verbatim transcription + lineage + agent-level
authority), refusal on internal conflict, no canonical mutation, and
authorization.
"""

import pytest

from synmory.errors import AuthorizationError
from synmory.identity import Actor, agent_actor


def test_reflect_answer_and_evidence(core, agent_a, owner) -> None:
    low = core.retain(
        agent_a,
        "observation",
        {"text": "the gateway runs on port 8080 with TLS enabled"},
        confidence=0.7,
    )
    est = core.retain(
        owner,
        "semantic",
        {"text": "the gateway is the only entry point to the service mesh"},
        authority="established",
        confidence=0.9,
    )
    res = core.reflect(agent_a, "gateway port TLS entry point", limit=5)
    assert res["status"] == "ok"
    assert res["supporting_memory_ids"]
    # the established record outranks agent_observed support
    assert res["answer"] == "the gateway is the only entry point to the service mesh"
    assert set(res["supporting_memory_ids"]) >= {low["id"], est["id"]}
    for entry in res["evidence"]:
        assert entry["authority"] is not None
        assert entry["confidence"] is not None
        assert entry["statement"]
    assert res["unresolved_conflicts"] == []
    assert res["derived_reason"] == "not_requested"
    assert res["derived_record_id"] is None


def test_reflect_confidence_weighted_by_authority(core, agent_a, owner) -> None:
    r1 = core.retain(
        agent_a, "semantic", {"text": "alpha one is red"}, confidence=0.6
    )
    r2 = core.retain(
        agent_a, "semantic", {"text": "alpha two is blue"}, confidence=0.8
    )
    r3 = core.retain(
        owner,
        "semantic",
        {"text": "alpha three is green"},
        authority="established",
        confidence=0.9,
    )
    res = core.reflect(agent_a, "alpha one two three", limit=10)
    assert set(res["supporting_memory_ids"]) == {r1["id"], r2["id"], r3["id"]}
    # (3*0.6 + 3*0.8 + 4*0.9) / (3 + 3 + 4) = 7.8 / 10
    assert res["confidence"] == pytest.approx(0.78)


def test_reflect_internal_conflict(core, agent_a) -> None:
    c1 = core.retain(
        agent_a, "semantic", {"text": "the batch job runs at 02:00 nightly"}
    )
    c2 = core.retain(
        agent_a, "semantic", {"text": "the batch job runs at 04:00 nightly"}
    )
    core.relate(agent_a, c1["id"], c2["id"], "contradicts")
    res = core.reflect(agent_a, "batch job runs nightly", limit=5)
    internal = [c for c in res["unresolved_conflicts"] if c["internal"]]
    assert len(internal) == 1
    assert {internal[0]["record_id"], internal[0]["contradicting_id"]} == {
        c1["id"],
        c2["id"],
    }
    # derived conclusions must not be drawn from conflicting evidence
    res_d = core.reflect(
        agent_a, "batch job runs nightly", limit=5, create_derived=True
    )
    assert res_d["derived_reason"] == "unresolved_conflicts"
    assert res_d["derived_record_id"] is None


def test_reflect_external_conflict(core, agent_a) -> None:
    c1 = core.retain(
        agent_a, "semantic", {"text": "the cache evicts entries after the idle timeout"}
    )
    outside = core.retain(
        agent_a,
        "semantic",
        {"text": "the vacuum routine clears the reporting index"},
    )
    core.relate(agent_a, c1["id"], outside["id"], "contradicts")
    res = core.reflect(agent_a, "cache evicts entries idle timeout", limit=5)
    assert c1["id"] in res["supporting_memory_ids"]
    external = [c for c in res["unresolved_conflicts"] if not c["internal"]]
    assert len(external) == 1
    assert external[0]["contradicting_id"] == outside["id"]
    # external conflict alone does not block a derived conclusion
    res_d = core.reflect(
        agent_a, "cache evicts entries idle timeout", limit=5, create_derived=True
    )
    assert res_d["derived_reason"] == "created"


def test_reflect_derived_lineage(core, agent_a) -> None:
    s1 = core.retain(
        agent_a, "semantic", {"text": "the gateway runs on port 8080 with TLS enabled"}
    )
    s2 = core.retain(
        agent_a,
        "observation",
        {"text": "the gateway restarts itself when the TLS certificate rotates"},
    )
    res = core.reflect(agent_a, "gateway port TLS", limit=5, create_derived=True)
    assert res["derived_reason"] == "created"
    derived = core.store.get_record(res["derived_record_id"])
    assert derived["record_type"] == "reflective"
    summary = derived["payload"]["summary"]
    assert "the gateway runs on port 8080 with TLS enabled" in summary
    assert (
        "the gateway restarts itself when the TLS certificate rotates" in summary
    )
    assert derived["derivation"]["reproducibility"] == "exact"
    assert derived["derivation"]["pipeline_version"] == "p47-reflect/1"
    assert set(derived["derivation"]["input_refs"]) == set(
        res["supporting_memory_ids"]
    )
    assert set(derived["provenance"]["evidence_refs"]) == set(
        res["supporting_memory_ids"]
    )
    # a derived conclusion never outruns its creator
    assert derived["epistemics"]["authority"] == "agent_observed"
    assert "synmory.derivation.immutable" in derived["required_features"]


def test_reflect_no_canonical_mutation(core, agent_a) -> None:
    s = core.retain(
        agent_a, "semantic", {"text": "the worker pool uses twenty threads"}
    )
    res = core.reflect(agent_a, "worker pool threads", limit=5)
    assert res["derived_record_id"] is None
    before = core.store.get_record(s["id"])["revision"]["number"]
    # a pure reflect writes nothing to canonical beliefs
    res2 = core.reflect(agent_a, "worker pool threads", limit=5, create_derived=False)
    assert res2["derived_record_id"] is None
    after = core.store.get_record(s["id"])["revision"]["number"]
    assert before == after == 1


def test_reflect_no_support(core, agent_a) -> None:
    res = core.reflect(agent_a, "quantum flux capacitor alignment", limit=5)
    assert res["answer"] == ""
    assert res["confidence"] == 0.0
    assert res["supporting_memory_ids"] == []
    assert res["unresolved_conflicts"] == []
    res_d = core.reflect(
        agent_a, "quantum flux capacitor alignment", limit=5, create_derived=True
    )
    assert res_d["derived_reason"] == "no_support"


def test_reflect_deterministic(core, agent_a) -> None:
    core.retain(agent_a, "semantic", {"text": "the queue drains after the deploy"})
    res1 = core.reflect(agent_a, "queue drains deploy", limit=5)
    res2 = core.reflect(agent_a, "queue drains deploy", limit=5)
    assert res1["answer"] == res2["answer"]
    assert res1["confidence"] == res2["confidence"]
    assert res1["supporting_memory_ids"] == res2["supporting_memory_ids"]


def test_reflect_requires_search_permission(core) -> None:
    writer = agent_actor("agent:writer", framework="pytest", model="deterministic")
    core.retain(writer, "semantic", {"text": "the gateway runs on port 8080"})
    no_search = Actor(
        id="agent:nosearch",
        kind="agent",
        agent_id="agent:nosearch",
        display_name="agent:nosearch",
        framework="pytest",
        model="deterministic",
        namespaces=frozenset({"shared"}),
        permissions=frozenset({"memory.read"}),
    )
    with pytest.raises(AuthorizationError):
        core.reflect(no_search, "gateway", limit=5)
