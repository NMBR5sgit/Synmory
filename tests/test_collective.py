"""P6-7: advanced collective learning (§20, §11.5/§11.1).

Cross-agent common-problem detection with the §11.5 independence rule;
generalized lesson proposals as review records, never auto-applied.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.collective import detect_common_problems, propose_generalized_lesson
from synmory.errors import NotFound, SchemaError


def _fact(core, actor, text: str, **kw) -> str:
    kw.setdefault("namespace_id", "shared")
    kw.setdefault("confidence", 0.7)
    return core.retain(actor, "semantic", {"text": text}, **kw)["id"]


def test_detect_identical_content_is_not_independent(core, agent_a, agent_b) -> None:
    _fact(core, agent_a, "sync stalls during the nightly drain window")
    _fact(core, agent_b, "sync stalls during the nightly drain window")
    report = detect_common_problems(core)
    assert report["cluster_count"] == 1
    cluster = report["clusters"][0]
    assert cluster["basis"] == "identical_content"
    assert cluster["agent_count"] == 2
    assert cluster["independent"] is False
    assert "identical_content" in cluster["independence_reasons"]
    # §11.5 comparison surface per agent
    assert cluster["agent_profiles"]["agent:alpha"]["models"] == ["deterministic"]
    assert cluster["agent_profiles"]["agent:beta"]["frameworks"] == ["pytest"]


def test_detect_similar_content_independent(core, agent_a, agent_b) -> None:
    _fact(core, agent_a, "sync stalls during the nightly drain window")
    _fact(core, agent_b, "the nightly drain window causes sync to stall badly")
    report = detect_common_problems(core)
    assert report["cluster_count"] == 1
    cluster = report["clusters"][0]
    assert cluster["basis"] == "similar_content"
    assert cluster["independent"] is True
    assert cluster["independence_reasons"] == []


def test_detect_shared_source_is_not_independent(core, agent_a, agent_b) -> None:
    _fact(
        core, agent_a,
        "the cache misses on cold starts of the worker pool",
        source="doc:ops-runbook",
    )
    _fact(
        core, agent_b,
        "cache misses recur on cold starts of the worker pool",
        source="doc:ops-runbook",
    )
    report = detect_common_problems(core)
    cluster = report["clusters"][0]
    assert cluster["basis"] == "similar_content"
    assert cluster["independent"] is False
    assert "shared_source" in cluster["independence_reasons"]


def test_detect_linked_records_is_not_independent(core, agent_a, agent_b) -> None:
    a = _fact(core, agent_a, "the queue backlog grows during peak load")
    b = _fact(core, agent_b, "queue backlog grows during the peak load window")
    core.relate(agent_a, a, b, "supports")
    report = detect_common_problems(core)
    cluster = report["clusters"][0]
    assert cluster["independent"] is False
    assert "linked_by_relation" in cluster["independence_reasons"]


def test_detect_same_agent_clusters_are_excluded(core, agent_a) -> None:
    _fact(core, agent_a, "the worker pool recovers after a restart")
    _fact(core, agent_a, "worker pool recovers after a restart usually")
    report = detect_common_problems(core)
    assert report["cluster_count"] == 0


def test_detect_cross_namespace_clusters(core) -> None:
    from synmory.identity import agent_actor

    ns1_agent = agent_actor(
        "agent:ns1", framework="pytest", model="deterministic",
        namespaces=frozenset({"ns1"}),
    )
    ns2_agent = agent_actor(
        "agent:ns2", framework="pytest", model="deterministic",
        namespaces=frozenset({"ns2"}),
    )
    _fact(core, ns1_agent, "the drain window stalls sync across the board",
          namespace_id="ns1")
    _fact(core, ns2_agent, "the drain window stalls sync across the board",
          namespace_id="ns2")
    report = detect_common_problems(core)
    assert report["cluster_count"] == 1
    assert report["clusters"][0]["record_count"] == 2


def test_propose_generalized_lesson_review_record(
    core, agent_a, agent_b, owner
) -> None:
    a = _fact(core, agent_a, "sync stalls during the nightly drain window")
    b = _fact(core, agent_b, "the nightly drain window causes sync to stall badly")
    report = propose_generalized_lesson(
        core,
        owner,
        "Schedule drains outside the nightly sync window",
        [a, b],
        conditions=["nightly window"],
        expected_outcome="sync stalls disappear",
    )
    assert report["created"] is True
    assert report["applied"] is False
    assert report["status"] == "pending_review"
    assert report["independent"] is True
    doc = core.store.get_record(report["record_id"])
    assert doc["record_type"] == "review"
    assert doc["epistemics"]["authority"] == "proposed"
    payload = doc["payload"]
    assert payload["consolidation_kind"] == "generalized_lesson"
    assert sorted(payload["refs"]) == sorted([a, b])
    assert payload["detail"]["agents"] == ["agent:alpha", "agent:beta"]
    assert payload["detail"]["comparison"]["agent:alpha"]["models"] == [
        "deterministic"
    ]
    assert doc["provenance"]["evidence_refs"] == [a, b]


def test_propose_lesson_requires_two_agents(core, agent_a) -> None:
    a = _fact(core, agent_a, "one observation alone")
    b = _fact(core, agent_a, "another observation from the same agent")
    with pytest.raises(SchemaError):
        propose_generalized_lesson(core, agent_a, "no generalization", [a, b])


def test_propose_lesson_missing_evidence(core, agent_a) -> None:
    a = _fact(core, agent_a, "one observation alone")
    with pytest.raises(NotFound):
        propose_generalized_lesson(
            core, agent_a, "bad evidence", [a, "missing-ref"]
        )


def test_cli_collective_round_trip(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from synmory import cli
    from synmory.core import MemoryCore
    from synmory.identity import agent_actor

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    agent_a = agent_actor("agent:a", framework="pytest", model="m1")
    agent_b = agent_actor("agent:b", framework="pytest", model="m2")
    a = _fact(core, agent_a, "the cli drain window stalls sync badly")
    b = _fact(core, agent_b, "cli drain window stalls sync badly here too")
    core.close()

    rc = cli.main(
        ["collective", "detect", "--data-dir", str(root), "--min-agents", "2"]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["cluster_count"] == 1
    assert body["clusters"][0]["independent"] is True

    rc = cli.main(
        [
            "collective", "lesson", "--data-dir", str(root),
            "--statement", "move drains off the sync window",
            "--evidence", f"{a},{b}", "--agent-id", "agent:owner",
            "--conditions", "nightly window",
        ]
    )
    assert rc == 0
    lbody = json.loads(capsys.readouterr().out)
    assert lbody["created"] is True and lbody["applied"] is False
    assert lbody["authority"] == "proposed"
