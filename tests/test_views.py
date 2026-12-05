"""P6-6: richer materialized mental models (§20, §11.10).

Multi-section views with per-section source fingerprints; staleness +
re-derivation report driven by dependency revisions, not elapsed time.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.views import synthesize_sections_view, view_freshness_report


def _source(core, actor, text: str) -> str:
    return core.retain(
        actor, "semantic", {"text": text}, namespace_id="shared", confidence=0.8
    )["id"]


def test_sections_view_stores_per_section_fingerprints(core, agent_a) -> None:
    s1 = _source(core, agent_a, "the database uses WAL mode")
    s2 = _source(core, agent_a, "retrieval uses RRF fusion")
    s3 = _source(core, agent_a, "deletion is tombstoned")
    rec = synthesize_sections_view(
        core,
        agent_a,
        "What are the current system constraints?",
        [
            {"title": "storage", "summary": "WAL mode on", "inputs": [s1]},
            {
                "title": "retrieval",
                "summary": "RRF fusion",
                "inputs": [s2, s3],
                "scope": "shared",
            },
        ],
        scope="system",
    )
    doc = core.store.get_record(rec["id"])
    sections = doc["payload"]["sections"]
    assert [s["title"] for s in sections] == ["storage", "retrieval"]
    # distinct inputs → distinct fingerprints
    assert sections[0]["fingerprint"] != sections[1]["fingerprint"]
    # per-input version snapshot stored at commit time
    assert sections[0]["input_versions"][s1][0] is not None
    assert sections[0]["input_versions"][s1][1] >= 1
    # full derivation contract over the union of inputs
    assert doc["derivation"]["source_fingerprint"] is not None
    assert sorted(doc["derivation"]["input_refs"]) == sorted([s1, s2, s3])
    assert doc["payload"]["freshness"] == "derived"


def test_sections_view_requires_inputs(core, agent_a) -> None:
    s1 = _source(core, agent_a, "a fact")
    with pytest.raises(ValueError):
        synthesize_sections_view(
            core, agent_a, "q", [{"title": "t", "summary": "s", "inputs": []}]
        )
    with pytest.raises(ValueError):
        synthesize_sections_view(core, agent_a, "q", [])
    # string inputs are accepted and split
    rec = synthesize_sections_view(
        core, agent_a, "q2", [{"title": "t", "summary": "s", "inputs": s1}]
    )
    doc = core.store.get_record(rec["id"])
    assert doc["payload"]["sections"][0]["input_refs"] == [s1]


def test_sections_view_freshness_report_fresh(core, agent_a) -> None:
    s1 = _source(core, agent_a, "fact one")
    s2 = _source(core, agent_a, "fact two")
    rec = synthesize_sections_view(
        core,
        agent_a,
        "constraints?",
        [
            {"title": "a", "summary": "s", "inputs": [s1]},
            {"title": "b", "summary": "s", "inputs": [s2]},
        ],
    )
    report = view_freshness_report(core, rec["id"])
    assert report["ok"] is True
    assert report["fresh"] is True
    assert report["section_count"] == 2
    assert report["stale_sections"] == []
    assert report["rederivation_needed"] == []
    for section in report["sections"]:
        assert section["fresh"] is True
        assert section["changed_inputs"] == []
        assert section["stored_fingerprint"] == section["current_fingerprint"]


def test_sections_view_section_goes_stale_on_source_revision(
    core, agent_a
) -> None:
    s1 = _source(core, agent_a, "the mutable fact")
    s2 = _source(core, agent_a, "the stable fact")
    rec = synthesize_sections_view(
        core,
        agent_a,
        "constraints?",
        [
            {"title": "mutable", "summary": "s", "inputs": [s1]},
            {"title": "stable", "summary": "s", "inputs": [s2]},
        ],
    )
    # revise only the source of the first section
    core.revise(agent_a, s1, patch={"text": "the revised fact"})
    report = view_freshness_report(core, rec["id"])
    assert report["fresh"] is False
    assert report["stale_sections"] == ["mutable"]
    assert report["rederivation_needed"] == ["mutable"]
    by_title = {s["title"]: s for s in report["sections"]}
    assert by_title["mutable"]["fresh"] is False
    assert by_title["mutable"]["changed_inputs"] == [s1]
    assert by_title["stable"]["fresh"] is True
    assert by_title["stable"]["changed_inputs"] == []
    # the engine's transitive stale marking saw it too (§11.3)
    doc = core.store.get_record(core.store.current_id(rec["id"]) or rec["id"])
    assert doc["lifecycle"] == "stale"


def test_sections_view_unresolvable_input(core, agent_a) -> None:
    s1 = _source(core, agent_a, "fact")
    rec = synthesize_sections_view(
        core,
        agent_a,
        "constraints?",
        [
            {
                "title": "mixed",
                "summary": "s",
                "inputs": [s1, "doc:external-note"],
            }
        ],
    )
    report = view_freshness_report(core, rec["id"])
    section = report["sections"][0]
    # unresolvable at commit time stays unresolvable → still fresh
    assert section["fresh"] is True
    assert section["unresolvable_inputs"] == ["doc:external-note"]
    assert section["changed_inputs"] == []


def test_legacy_view_freshness_report(core, agent_a) -> None:
    s1 = _source(core, agent_a, "the legacy source")
    rec = core.synthesize_view(
        agent_a, "legacy question?", "a summary", [s1], scope="legacy"
    )
    report = view_freshness_report(core, rec["id"])
    assert report["ok"] is True
    assert report["section_count"] == 1
    assert report["fresh"] is True
    assert report["sections"][0]["title"] == "view"

    core.revise(agent_a, s1, patch={"text": "revised legacy"})
    report2 = view_freshness_report(core, rec["id"])
    assert report2["fresh"] is False
    assert report2["stale_sections"] == ["view"]
    assert report2["sections"][0]["changed_inputs"] == [s1]
    assert report2["sections"][0]["best_effort_changes"] is True


def test_view_freshness_report_not_a_view(core, agent_a) -> None:
    rec = core.retain(
        agent_a, "semantic", {"text": "not a view"}, namespace_id="shared"
    )
    report = view_freshness_report(core, rec["id"])
    assert report["ok"] is False
    assert "not mental_model" in report["error"]


def test_view_freshness_report_missing(core) -> None:
    report = view_freshness_report(core, "no-such-id")
    assert report["found"] is False


def test_cli_view_sections_and_freshness(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from synmory import cli
    from synmory.core import MemoryCore
    from synmory.identity import agent_actor

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    agent = agent_actor("agent:cli", framework="pytest")
    s1 = _source(core, agent, "cli source one")
    s2 = _source(core, agent, "cli source two")
    core.close()

    sections_json = json.dumps(
        [
            {"title": "one", "summary": "s", "inputs": [s1]},
            {"title": "two", "summary": "s", "inputs": [s2]},
        ]
    )
    rc = cli.main(
        [
            "view", "sections", "--data-dir", str(root),
            "--agent-id", "agent:cli", "--question", "cli question?",
            "--sections", sections_json,
        ]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    view_id = body["id"]

    rc = cli.main(
        ["view", "freshness", "--data-dir", str(root), "--id", view_id]
    )
    assert rc == 0
    fresh = json.loads(capsys.readouterr().out)
    assert fresh["ok"] is True and fresh["fresh"] is True
    assert fresh["section_count"] == 2
