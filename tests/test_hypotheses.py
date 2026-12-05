"""Phase 6 (P6-3, §20): cross-domain hypothesis generation.

Covers: pattern summaries, the §11.5 independence check (shared source =>
not independent), cross-namespace comparison, hypothesis proposal (status
open, proposed authority, evidence_for edges where the namespace policy
allows, cross-namespace evidence still provenanced), and the CLI commands.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.errors import NotFound, SchemaError
from synmory.hypotheses import (
    compare_patterns,
    pattern_summary,
    propose_hypothesis,
)


def _anchor(core, actor, text, *, namespace="shared"):
    rid = core.retain(
        actor, "observation", {"text": text}, confidence=0.7, namespace_id=namespace
    )["id"]
    return rid


def _support(core, actor, source_text, target_id, *, namespace="shared"):
    sid = core.retain(
        actor,
        "semantic",
        {"text": source_text},
        confidence=0.6,
        namespace_id=namespace,
    )["id"]
    core.relate(actor, sid, target_id, "supports")
    return sid


def test_pattern_summary_collects_sources(core, agent_a) -> None:
    anchor = _anchor(core, agent_a, "the pattern anchor")
    s1 = _support(core, agent_a, "source one of the pattern", anchor)
    s2 = _support(core, agent_a, "source two of the pattern", anchor)
    summary = pattern_summary(core.store, anchor)
    assert summary["found"] is True
    assert summary["sources"] == [s1, s2] or summary["sources"] == [s2, s1]
    assert summary["source_count"] == 2


def test_compare_patterns_independent_across_namespaces(
    core, agent_a, agent_b
) -> None:
    actor_ns1 = pytest.importorskip("synmory.identity").agent_actor(
        "agent:ns1", namespaces=frozenset({"ns1"})
    )
    actor_ns2 = pytest.importorskip("synmory.identity").agent_actor(
        "agent:ns2", namespaces=frozenset({"ns2"})
    )
    a = _anchor(core, actor_ns1, "the ns1 pattern", namespace="ns1")
    sa = _support(core, actor_ns1, "the ns1 source", a, namespace="ns1")
    b = _anchor(core, actor_ns2, "the ns2 pattern", namespace="ns2")
    sb = _support(core, actor_ns2, "the ns2 source", b, namespace="ns2")
    report = compare_patterns(core.store, a, b)
    assert report["ok"] is True
    assert report["cross_domain"] is True
    assert report["shared_sources"] == []
    assert report["independent"] is True
    assert sa not in report["shared_sources"] and sb not in report["shared_sources"]


def test_compare_patterns_shared_source_is_not_independent(
    core, agent_a
) -> None:
    a = _anchor(core, agent_a, "pattern a from the shared source")
    b = _anchor(core, agent_a, "pattern b from the shared source")
    shared = _support(core, agent_a, "the single shared source", a)
    core.relate(agent_a, shared, b, "supports")
    report = compare_patterns(core.store, a, b)
    assert report["ok"] is True
    assert report["independent"] is False
    assert report["shared_sources"] == [shared]
    assert "11.5" in report["reason"]


def test_compare_patterns_copied_content_is_not_independent(
    core, agent_a
) -> None:
    # Two anchors with byte-identical payload+type+namespace = a copy.
    a = core.retain(
        agent_a, "observation", {"text": "the copied fact"}, confidence=0.7
    )["id"]
    b = core.retain(
        agent_a, "observation", {"text": "the copied fact"}, confidence=0.7
    )["id"]
    report = compare_patterns(core.store, a, b)
    assert report["ok"] is True
    assert report["content_copies"] is True
    assert report["independent"] is False
    assert "11.5" in report["reason"]
    # and distinct content with no shared source IS independent
    c = core.retain(
        agent_a, "observation", {"text": "a genuinely different fact"},
        confidence=0.7,
    )["id"]
    report2 = compare_patterns(core.store, a, c)
    assert report2["content_copies"] is False
    assert report2["independent"] is True


def test_compare_patterns_reports_context_profiles(core, agent_a) -> None:
    from synmory.identity import agent_actor

    actor_model = agent_actor("agent:model-x", framework="opencode", model="m-1")
    a = core.retain(
        actor_model, "observation", {"text": "the context anchor"}, confidence=0.7
    )["id"]
    b = core.retain(
        agent_a, "observation", {"text": "the other anchor"}, confidence=0.7
    )["id"]
    report = compare_patterns(core.store, a, b)
    assert report["pattern_a"]["context"]["agent_id"] == "agent:model-x"
    assert report["pattern_a"]["context"]["model"] == "m-1"
    assert report["pattern_a"]["context"]["framework"] == "opencode"
    assert report["pattern_b"]["context"]["agent_id"] == "agent:alpha"
    # content hashes are present and distinct
    assert report["pattern_a"]["content_hash"] != report["pattern_b"]["content_hash"]
    assert report["content_copies"] is False


def test_compare_patterns_missing_anchor(core, agent_a) -> None:
    a = _anchor(core, agent_a, "pattern a only")
    report = compare_patterns(core.store, a, "missing-anchor")
    assert report["ok"] is False
    assert "missing-anchor" in report["error"]


def test_propose_hypothesis_same_namespace(core, agent_a) -> None:
    e1 = _anchor(core, agent_a, "evidence one of the hypothesis")
    e2 = _anchor(core, agent_a, "evidence two of the hypothesis")
    report = propose_hypothesis(
        core,
        agent_a,
        "the drain job explains the nightly stall",
        [e1, e2],
        conditions=["nightly window"],
        expected_outcome="stall disappears when the job is disabled",
    )
    assert report["created"] is True
    assert report["cross_domain"] is False
    assert sorted(report["edges_added"]) == sorted([e1, e2])
    assert report["edges_skipped_cross_namespace"] == []
    doc = core.store.get_record(report["record_id"])
    assert doc["record_type"] == "hypothesis"
    assert doc["payload"]["status"] == "open"
    assert doc["payload"]["prediction"] == "the drain job explains the nightly stall"
    assert doc["payload"]["conditions"] == ["nightly window"]
    # a hypothesis is never a fact: agent authority stays proposed
    assert doc["epistemics"]["authority"] == "proposed"
    assert sorted(doc["provenance"]["evidence_refs"]) == sorted([e1, e2])


def test_propose_hypothesis_cross_namespace_evidence(core, agent_a) -> None:
    from synmory.identity import agent_actor

    actor_all = agent_actor(
        "agent:all", namespaces=frozenset({"shared", "ns1", "ns2"})
    )
    e_ns1 = _anchor(core, actor_all, "the ns1 evidence", namespace="ns1")
    e_ns2 = _anchor(core, actor_all, "the ns2 evidence", namespace="ns2")
    report = propose_hypothesis(
        core,
        actor_all,
        "the pattern generalizes across domains",
        [e_ns1, e_ns2],
        confidence=0.6,
    )
    # hypothesis retained in shared (default): cross-namespace edges skipped,
    # provenance still complete
    assert report["cross_domain"] is True
    assert report["edges_added"] == []
    assert sorted(report["edges_skipped_cross_namespace"]) == sorted(
        [e_ns1, e_ns2]
    )
    doc = core.store.get_record(report["record_id"])
    assert sorted(doc["provenance"]["evidence_refs"]) == sorted(
        [e_ns1, e_ns2]
    )
    # and when retained inside one evidence namespace, that edge is legal
    report2 = propose_hypothesis(
        core,
        actor_all,
        "the ns1-local generalization",
        [e_ns1, e_ns2],
        confidence=0.6,
    )
    assert report2["created"] is True
    core.retain(
        actor_all,
        "semantic",
        {"text": "a placeholder"},
        namespace_id="ns1",
    )
    doc2 = core.store.get_record(report2["record_id"])
    assert doc2["namespace_id"] == "shared"


def test_propose_hypothesis_requires_two_evidence(core, agent_a) -> None:
    e1 = _anchor(core, agent_a, "single evidence")
    with pytest.raises(SchemaError):
        propose_hypothesis(core, agent_a, "a lone claim", [e1])
    with pytest.raises(NotFound):
        propose_hypothesis(
            core, agent_a, "a claim with missing evidence", ["missing", e1]
        )
    with pytest.raises(SchemaError):
        propose_hypothesis(core, agent_a, "", [e1, e1])


def test_cli_hypothesis_compare(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from synmory import cli
    from synmory.core import MemoryCore
    from synmory.identity import agent_actor

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    agent = agent_actor("agent:cli", framework="pytest")
    a = core.retain(agent, "observation", {"text": "the cli pattern a"})["id"]
    b = core.retain(agent, "observation", {"text": "the cli pattern b"})["id"]
    s = core.retain(agent, "semantic", {"text": "the cli source"})["id"]
    core.relate(agent, s, a, "supports")
    core.relate(agent, s, b, "supports")
    core.close()
    rc = cli.main(
        ["hypothesis", "compare", "--data-dir", str(root), "--a", a, "--b", b]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["ok"] is True
    assert body["independent"] is False
    assert body["shared_sources"] == [s]


def test_cli_hypothesis_propose(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from synmory import cli
    from synmory.core import MemoryCore
    from synmory.identity import agent_actor

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    agent = agent_actor("agent:cli", framework="pytest")
    e1 = core.retain(agent, "observation", {"text": "cli evidence one"})["id"]
    e2 = core.retain(agent, "observation", {"text": "cli evidence two"})["id"]
    core.close()
    rc = cli.main(
        [
            "hypothesis", "propose", "--data-dir", str(root),
            "--statement", "the cli hypothesis statement",
            "--evidence", f"{e1},{e2}",
        ]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["created"] is True
    assert body["status"] == "open"
    assert sorted(body["edges_added"]) == sorted([e1, e2])
