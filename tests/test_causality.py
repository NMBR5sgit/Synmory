"""Phase 6 (P6-1, §20): causal reasoning.

Covers: causal chain tracing (upstream/downstream, depth-bounded, cycle-safe,
edge evidence), causal hypothesis generation (deterministic evidence ladder:
none/anecdotal/correlational/experimental), and the CLI causal commands.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.causality import (
    generate_causal_hypothesis,
    trace_causal_chain,
)


def _chain(core, agent_a):
    """Build a small causal graph:

    cause0 -caused_by-> cause1 -caused_by-> effect
          cause2 -contributes_to-> effect
          effect -contributes_to-> down1
    """
    r = {}
    for key, text in (
        ("cause0", "the root cause0 of everything"),
        ("cause1", "the intermediate cause1 of the outage"),
        ("cause2", "the contributing cause2 of the outage"),
        ("effect", "the outage effect of the gateway"),
        ("down1", "the downstream effect1 of the outage"),
    ):
        r[key] = core.retain(
            agent_a, "semantic", {"text": text}, confidence=0.6
        )["id"]
    core.relate(agent_a, r["cause1"], r["cause0"], "caused_by")
    core.relate(agent_a, r["effect"], r["cause1"], "caused_by")
    core.relate(agent_a, r["cause2"], r["effect"], "contributes_to")
    core.relate(agent_a, r["effect"], r["down1"], "contributes_to")
    return r


def test_trace_upstream_follows_all_cause_edges(core, agent_a) -> None:
    r = _chain(core, agent_a)
    report = trace_causal_chain(core.store, r["effect"], direction="upstream")
    assert report["found"] is True
    assert set(report["nodes"]) == {
        r["effect"], r["cause1"], r["cause0"], r["cause2"]
    }
    assert r["down1"] not in report["nodes"]
    assert len(report["edges"]) == 3
    for edge in report["edges"]:
        assert edge["rel_type"] in ("caused_by", "contributes_to")
        assert edge["relation_id"]
        assert edge["confidence"] is not None


def test_trace_downstream_follows_consequence_edges(core, agent_a) -> None:
    r = _chain(core, agent_a)
    report = trace_causal_chain(core.store, r["effect"], direction="downstream")
    assert set(report["nodes"]) == {r["effect"], r["down1"]}
    edge = report["edges"][0]
    assert edge["rel_type"] == "contributes_to"
    assert edge["from_id"] == r["effect"] and edge["to_id"] == r["down1"]


def test_trace_is_cycle_safe(core, agent_a) -> None:
    a = core.retain(agent_a, "semantic", {"text": "cycle node A"})["id"]
    b = core.retain(agent_a, "semantic", {"text": "cycle node B"})["id"]
    core.relate(agent_a, a, b, "caused_by")
    core.relate(agent_a, b, a, "caused_by")
    report = trace_causal_chain(core.store, a, direction="upstream", max_depth=10)
    assert set(report["nodes"]) == {a, b}
    # the back edge is cut by the visited set: only the first hop is recorded
    assert len(report["edges"]) == 1


def test_trace_unknown_anchor_reports_not_found(core, agent_a) -> None:
    report = trace_causal_chain(core.store, "missing-id", direction="upstream")
    assert report["found"] is False
    assert report["nodes"] == {} and report["edges"] == []


def test_trace_depth_bounded(core, agent_a) -> None:
    r = _chain(core, agent_a)
    report = trace_causal_chain(core.store, r["effect"], direction="upstream", max_depth=1)
    assert set(report["nodes"]) == {r["effect"], r["cause1"], r["cause2"]}
    assert r["cause0"] not in report["nodes"]


def test_hypothesis_no_signal_is_not_created(core, agent_a) -> None:
    effect = core.retain(
        agent_a, "semantic", {"text": "the queue drains nightly"}, confidence=0.6
    )["id"]
    cause = core.retain(
        agent_a, "semantic", {"text": "an unrelated fact about widgets"}, confidence=0.6
    )["id"]
    report = generate_causal_hypothesis(core, agent_a, effect, [cause])
    assert report["created"] is False
    assert report["evidence_level"] == "none"
    assert "no causal signal" in report["reason"]


def test_hypothesis_direct_edge_is_anecdotal(core, agent_a) -> None:
    cause = core.retain(
        agent_a, "semantic", {"text": "the disk filled up completely"}, confidence=0.6
    )["id"]
    effect = core.retain(
        agent_a, "semantic", {"text": "the service went down today"}, confidence=0.6
    )["id"]
    core.relate(agent_a, effect, cause, "caused_by")
    report = generate_causal_hypothesis(core, agent_a, effect, [cause])
    assert report["created"] is True
    assert report["evidence_level"] == "anecdotal"
    assert report["best_cause"] == cause
    doc = core.store.get_record(report["record_id"])
    assert doc["record_type"] == "causal_explanation"
    assert doc["payload"]["evidence_level"] == "anecdotal"
    assert cause in (doc["provenance"].get("evidence_refs") or [])


def test_hypothesis_direct_plus_shared_support_is_correlational(
    core, agent_a
) -> None:
    cause = core.retain(
        agent_a, "semantic", {"text": "the patch changed the retry logic"}, confidence=0.6
    )["id"]
    effect = core.retain(
        agent_a, "semantic", {"text": "the pipeline stalled after deploy"}, confidence=0.6
    )["id"]
    supporter = core.retain(
        agent_a,
        "observation",
        {"text": "the log shows retries piling up on both sides"},
        confidence=0.6,
    )["id"]
    core.relate(agent_a, effect, cause, "caused_by")
    core.relate(agent_a, supporter, effect, "supports")
    core.relate(agent_a, supporter, cause, "supports")
    report = generate_causal_hypothesis(core, agent_a, effect, [cause])
    assert report["evidence_level"] == "correlational"
    assert supporter in report["per_cause"][cause]["shared_support"]
    assert report["created"] is True


def test_hypothesis_token_overlap_alone_is_correlational(
    core, agent_a
) -> None:
    cause = core.retain(
        agent_a,
        "semantic",
        {"text": "the gateway port 8080 accepts the nightly drain job"},
        confidence=0.6,
    )["id"]
    effect = core.retain(
        agent_a,
        "semantic",
        {"text": "the nightly drain job reached the gateway port 8080"},
        confidence=0.6,
    )["id"]
    report = generate_causal_hypothesis(core, agent_a, effect, [cause])
    assert report["created"] is True
    assert report["evidence_level"] == "correlational"
    overlap = report["per_cause"][cause]["token_overlap"]
    assert "gateway" in overlap and "port" in overlap


def test_hypothesis_experiment_record_lifts_to_experimental(
    core, agent_a
) -> None:
    cause = core.retain(
        agent_a, "semantic", {"text": "the config flip caused the stall"}, confidence=0.6
    )["id"]
    effect = core.retain(
        agent_a, "semantic", {"text": "the worker queue stalled"}, confidence=0.6
    )["id"]
    experiment = core.retain(
        agent_a,
        "observation",
        {"text": "reproduced: flipping the config stalls the queue", "experiment": True},
        confidence=0.7,
    )["id"]
    core.relate(agent_a, effect, cause, "caused_by")
    core.relate(agent_a, experiment, cause, "supports")
    report = generate_causal_hypothesis(core, agent_a, effect, [cause])
    assert report["evidence_level"] == "experimental"
    assert experiment in report["per_cause"][cause]["experimental"]


def test_hypothesis_picks_strongest_candidate(core, agent_a) -> None:
    weak = core.retain(
        agent_a, "semantic", {"text": "a vague candidate without an edge"}, confidence=0.5
    )["id"]
    strong = core.retain(
        agent_a, "semantic", {"text": "the strong candidate with an edge"}, confidence=0.5
    )["id"]
    effect = core.retain(
        agent_a, "semantic", {"text": "the observed failure state"}, confidence=0.6
    )["id"]
    core.relate(agent_a, effect, strong, "caused_by")
    report = generate_causal_hypothesis(core, agent_a, effect, [weak, strong])
    assert report["best_cause"] == strong
    assert report["per_cause"][weak]["evidence_level"] == "none"


def test_cli_causal_trace(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from synmory import cli
    from synmory.core import MemoryCore
    from synmory.identity import agent_actor

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    agent = agent_actor("agent:cli", framework="pytest")
    cause = core.retain(agent, "semantic", {"text": "the cli cause text"})["id"]
    effect = core.retain(agent, "semantic", {"text": "the cli effect text"})["id"]
    core.relate(agent, effect, cause, "caused_by")
    core.close()
    rc = cli.main(
        [
            "causal", "trace", "--data-dir", str(root),
            "--id", effect, "--direction", "upstream",
        ]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["found"] is True
    assert cause in body["nodes"]


def test_cli_causal_hypothesize(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from synmory import cli
    from synmory.core import MemoryCore
    from synmory.identity import agent_actor

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    agent = agent_actor("agent:cli", framework="pytest")
    cause = core.retain(
        agent, "semantic", {"text": "the widget storage fact"}, confidence=0.6
    )["id"]
    effect = core.retain(
        agent, "semantic", {"text": "the observed failure state"}, confidence=0.6
    )["id"]
    core.relate(agent, effect, cause, "caused_by")
    core.close()
    rc = cli.main(
        [
            "causal", "hypothesize", "--data-dir", str(root),
            "--effect", effect, "--causes", cause, "--agent-id", "agent:cli",
        ]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["created"] is True
    assert body["evidence_level"] == "anecdotal"
