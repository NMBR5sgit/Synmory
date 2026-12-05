"""Phase 6 (P6-2, §20): advanced meta-memory.

Covers: knowledge gap classification (known / weakly supported / unknown via
the authorized retrieval path), the memory quality report (corroboration,
contradiction, staleness, confidence rates), and the CLI meta commands.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.metamemory import (
    KNOWN_THRESHOLD,
    knowledge_gaps,
    memory_quality_report,
)


def test_knowledge_gaps_known_and_unknown(core, agent_a) -> None:
    core.retain(
        agent_a,
        "semantic",
        {"text": "the gateway runs on port 8080"},
        confidence=0.7,
    )
    report = knowledge_gaps(
        core, agent_a, ["gateway port 8080", "quantum flux capacitor alignment"]
    )
    by_query = {g["query"]: g for g in report["gaps"]}
    known = by_query["gateway port 8080"]
    assert known["facet"] == "known"
    assert known["top_id"]
    assert known["top_score"] >= KNOWN_THRESHOLD
    unknown = by_query["quantum flux capacitor alignment"]
    assert unknown["facet"] == "unknown"
    assert unknown["top_id"] is None
    assert unknown["result_count"] == 0
    assert report["summary"] == {"known": 1, "weakly_supported": 0, "unknown": 1}
    assert report["known_threshold"] == KNOWN_THRESHOLD


def test_knowledge_gaps_weakly_supported_via_threshold(core, agent_a) -> None:
    """No result ever reaches a threshold above 1.0, so every hit classifies
    as weakly supported — the weak branch of the classifier."""
    core.retain(
        agent_a, "semantic", {"text": "the queue drains nightly"}, confidence=0.7
    )
    report = knowledge_gaps(
        core, agent_a, ["queue drains nightly"], known_threshold=0.99
    )
    gap = report["gaps"][0]
    assert gap["facet"] == "weakly_supported"
    assert gap["result_count"] >= 1
    assert gap["top_score"] < 0.99
    assert report["summary"]["weakly_supported"] == 1


def test_quality_report_counts_and_rates(core, agent_a) -> None:
    supported_a = core.retain(
        agent_a, "semantic", {"text": "the supported fact holds"}, confidence=0.8
    )["id"]
    supported_b = core.retain(
        agent_a, "observation", {"text": "the supporting observation"}, confidence=0.8
    )["id"]
    core.relate(agent_a, supported_b, supported_a, "supports")

    contradicted = core.retain(
        agent_a, "semantic", {"text": "the disputed fact"}, confidence=0.5
    )["id"]
    refuter = core.retain(
        agent_a, "observation", {"text": "the refuting observation"}, confidence=0.5
    )["id"]
    core.relate(agent_a, refuter, contradicted, "contradicts")

    plain = core.retain(
        agent_a, "semantic", {"text": "the plain fact"}, confidence=0.6
    )["id"]

    report = memory_quality_report(core.store, agent_a)
    assert report["total"] == 5
    assert report["by_type"] == {"semantic": 3, "observation": 2}
    assert report["supported"] == 2  # supported_a (target) + supported_b (source)
    assert report["supported_rate"] == 0.4
    assert report["contradicted"] == 2
    assert report["contradicted_rate"] == 0.4
    assert report["stale"] == 0
    assert report["stale_rate"] == 0.0
    assert report["avg_confidence"] is not None
    assert 0.0 < report["avg_confidence"] < 1.0


def test_quality_report_staleness(core, agent_a) -> None:
    rid = core.retain(
        agent_a, "semantic", {"text": "the to-be-stale fact"}, confidence=0.6
    )["id"]
    other = core.retain(
        agent_a, "semantic", {"text": "the fresh fact"}, confidence=0.6
    )["id"]
    core._set_lifecycle_stale(rid, "test-stale")
    report = memory_quality_report(core.store, agent_a)
    assert report["stale"] == 1
    assert report["stale_rate"] == 0.5
    # the stale record still counts as readable (history requested)
    assert report["total"] == 2
    # superseded/unauthorized records are suppressed, not counted
    assert report["suppressed_unauthorized"] == 0
    assert other


def test_quality_report_suppresses_unauthorized(core, agent_a, agent_b) -> None:
    # agent_b's namespaces are the default 'shared'; records with a narrower
    # access scope are suppressed for it
    rid = core.retain(
        agent_a, "semantic", {"text": "the narrow-scope fact"}, confidence=0.6
    )["id"]
    # force a narrow access scope on the stored record (test-only hook;
    # the lifecycle-transition path keeps the integrity hash honest)
    from synmory.canonical import content_hash

    doc = core.store.get_record(rid)
    doc["access_scope"] = "restricted"
    doc["integrity"]["content_hash"] = content_hash(
        {key: value for key, value in doc.items() if key != "integrity"}
    )
    core.store.update_record(doc, actor_id="system")
    report = memory_quality_report(core.store, agent_b)
    assert report["total"] == 0
    assert report["suppressed_unauthorized"] == 1
    assert report["supported_rate"] is None


def test_cli_meta_gaps(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from synmory import cli
    from synmory.core import MemoryCore
    from synmory.identity import agent_actor

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    agent = agent_actor("agent:cli", framework="pytest")
    core.retain(agent, "semantic", {"text": "the cli known fact about sockets"})
    core.close()
    rc = cli.main(
        [
            "meta", "gaps", "--data-dir", str(root),
            "--queries", "cli known fact sockets;totally absent topic",
        ]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    facets = [g["facet"] for g in body["gaps"]]
    assert facets == ["known", "unknown"]


def test_cli_meta_quality(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from synmory import cli
    from synmory.core import MemoryCore
    from synmory.identity import agent_actor

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    agent = agent_actor("agent:cli", framework="pytest")
    a = core.retain(agent, "semantic", {"text": "the cli fact a"})["id"]
    b = core.retain(agent, "observation", {"text": "the cli fact b"})["id"]
    core.relate(agent, b, a, "supports")
    core.close()
    rc = cli.main(
        ["meta", "quality", "--data-dir", str(root)]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["total"] == 2
    assert body["supported"] == 2
    assert body["by_type"] == {"semantic": 1, "observation": 1}
