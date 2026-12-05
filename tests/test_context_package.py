"""P4-2 — context package and budget manager (§10.3, §10.4).

Covers:
* the structured context package (summary, records, evidence refs,
  authority/confidence/freshness, scope, permission-safe provenance,
  contradiction indicators, relationship paths, retrieval reason, token
  estimate, expansion handles);
* the budget manager (smallest useful package, dedup against supplied task
  context via adapter metadata, caller-supplied budget + safe defaults);
* retrieval feedback signals (used/not used, relevant/irrelevant,
  helped/prevented error, outcome, correction) and the invariant that
  feedback never elevates truth or popularity.
"""

from __future__ import annotations

import pytest

from synmory.errors import InvalidQuery, NotFound
from synmory.retrieval import FEEDBACK_SIGNALS, _freshness
from synmory.identity import human_actor

from conftest import procedure_payload

PACKAGE_FIELDS = (
    "id",
    "handle",
    "record_type",
    "subtype",
    "summary",
    "evidence_refs",
    "authority",
    "confidence",
    "freshness",
    "lifecycle",
    "scope",
    "provenance",
    "contradictions",
    "relationship_paths",
    "retrieval_reason",
    "token_estimate",
    "score",
    "fusion_rank",
    "meta_memory",
    "stale_warning",
)


# --- context package structure (§10.3) -------------------------------------


def test_context_package_has_all_fields(core, agent_a, agent_b) -> None:
    stored = core.retain(
        agent_a,
        "procedure",
        procedure_payload(),
        subtype="skill",
        evidence_refs=["obs://restart-1"],
        session_id="session-x",
    )
    result = core.context(agent_b, "restart mcp safely")
    assert result["status"] == "ok"
    assert "summary" in result
    assert "context" in result
    item = next(
        i for i in result["items"] if i["id"] == stored["id"]
    )
    for field in PACKAGE_FIELDS:
        assert field in item, field
    assert item["record_type"] == "procedure"
    assert item["subtype"] == "skill"
    assert item["evidence_refs"] == ["obs://restart-1"]
    assert item["scope"]["namespace_id"] == "shared"
    assert item["scope"]["access_scope"] == "shared"
    # permission-safe provenance: capture facts, no restricted metadata
    assert item["provenance"]["actor_id"] == agent_a.id
    assert item["provenance"]["session_id"] == "session-x"
    assert item["provenance"]["evidence_refs"] == ["obs://restart-1"]
    assert item["provenance"]["method"] == "memory_retain"
    # retrieval reason is present and permission-safe
    assert item["retrieval_reason"]["strategy"]
    assert "score_components" in item["retrieval_reason"]
    assert "matched_terms" in item["retrieval_reason"]
    # token estimate is a positive integer
    assert isinstance(item["token_estimate"], int)
    assert item["token_estimate"] > 0
    # expansion handle is opaque and resolvable
    assert item["handle"]
    expanded = core.expand(agent_b, item["handle"])
    assert expanded["record"]["id"] == stored["id"]


def test_context_summary_is_compact(core, agent_a, agent_b) -> None:
    long_text = "word " * 200
    core.retain(
        agent_a,
        "semantic",
        {"statement": long_text},
        evidence_refs=["obs://long-1"],
    )
    result = core.context(agent_b, "word")
    item = next(
        i
        for i in result["items"]
        if i["summary"] and len(i["summary"]) < len(long_text)
    )
    assert len(item["summary"]) <= 300


def test_context_freshness_values(core, agent_a, agent_b) -> None:
    stored = core.retain(agent_a, "semantic", {"statement": "fresh fact"})
    result = core.context(agent_b, "fresh fact")
    item = next(i for i in result["items"] if i["id"] == stored["id"])
    assert item["freshness"] == "fresh"
    assert item["authority"] is not None
    assert 0.0 <= float(item["confidence"]) <= 1.0


def test_context_top_level_summary_mentions_records(core, agent_a, agent_b) -> None:
    core.retain(agent_a, "procedure", procedure_payload())
    result = core.context(agent_b, "restart")
    assert "record" in result["summary"]
    assert result["telemetry"]["tokens_returned"] >= 0


def test_context_retrieval_reason_has_no_restricted_paths(
    core, agent_a, agent_b
) -> None:
    """A relationship walk that passes through a record the caller cannot
    read must not leak that record's id through any relationship path or
    retrieval reason in the context package."""
    visible = core.retain(agent_a, "semantic", {"statement": "public note"})
    private = core.retain(
        agent_a,
        "semantic",
        {"statement": "private note"},
        access_scope="private",
    )
    third = core.retain(agent_a, "semantic", {"statement": "third note"})
    core.relate(agent_a, visible["id"], private["id"], "relates_to")
    core.relate(agent_a, private["id"], third["id"], "relates_to")
    result = core.context(
        agent_b,
        "note",
        filters={"relates_to": visible["id"], "max_hops": 2},
    )
    ids = [i["id"] for i in result["items"]]
    assert private["id"] not in ids
    for item in result["items"]:
        for path in item["relationship_paths"]:
            assert path.get("from_id") != private["id"]
            assert path.get("to_id") != private["id"]
        assert private["id"] not in str(item["retrieval_reason"])


def test_context_telemetry_carries_deduplicated(core, agent_a, agent_b) -> None:
    core.retain(agent_a, "semantic", {"statement": "dedupe probe"})
    result = core.context(agent_b, "dedupe probe")
    assert result["telemetry"]["deduplicated"] == []


# --- budget manager (§10.3) --------------------------------------------------


def test_budget_shapes_package_not_fixed_top_k(core, agent_a, agent_b) -> None:
    """The package is as large as the budget allows (smallest useful), not a
    fixed top-K: a bigger budget admits more records, a tiny budget admits
    only what fits."""
    for index in range(8):
        core.retain(
            agent_a,
            "procedure",
            procedure_payload(f"restart procedure variant {index}"),
        )
    small = core.context(agent_b, "restart procedure", budget_tokens=120)
    large = core.context(agent_b, "restart procedure", budget_tokens=2000)
    assert 0 < len(small["items"]) < len(large["items"]) <= 8
    # every admitted record fits within the budget by construction
    small_tokens = sum(i["token_estimate"] for i in small["items"])
    assert small_tokens <= 120 + max(
        i["token_estimate"] for i in small["items"]
    )


def test_default_budget_is_safe(core, agent_a, agent_b) -> None:
    for index in range(6):
        core.retain(
            agent_a, "semantic", {"statement": f"default budget item {index}"}
        )
    result = core.context(agent_b, "default budget item")
    assert result["telemetry"]["budget_tokens"] == 1500
    assert len(result["items"]) >= 1


def test_exclude_ids_deduplicates_supplied_records(core, agent_a, agent_b) -> None:
    first = core.retain(agent_a, "semantic", {"statement": "already supplied one"})
    core.retain(agent_a, "semantic", {"statement": "already supplied two"})
    result = core.context(
        agent_b, "already supplied", exclude_ids=[first["id"]]
    )
    ids = [i["id"] for i in result["items"]]
    assert first["id"] not in ids
    assert result["telemetry"]["deduplicated"] == [first["id"]]


def test_exclude_ids_resolves_superseded_to_current(core, agent_a, agent_b) -> None:
    stored = core.retain(agent_a, "semantic", {"statement": "to be revised"})
    revised = core.revise(
        agent_a,
        stored["id"],
        patch={"statement": "revised statement"},
        expected_revision=1,
    )
    result = core.context(
        agent_b, "revised statement", exclude_ids=[stored["id"]]
    )
    ids = [i["id"] for i in result["items"]]
    assert revised["id"] not in ids
    assert result["telemetry"]["deduplicated"] == [revised["id"]]
    assert stored["id"] not in ids


def test_exclude_ids_does_not_leak_unauthorized(core, agent_a, agent_b) -> None:
    private = core.retain(
        agent_a,
        "semantic",
        {"statement": "private dedupe probe"},
        access_scope="private",
    )
    core.retain(agent_a, "semantic", {"statement": "visible dedupe probe"})
    result = core.context(
        agent_b, "dedupe probe", exclude_ids=[private["id"]]
    )
    assert private["id"] not in result["telemetry"]["deduplicated"]
    assert private["id"] not in [i["id"] for i in result["items"]]


def test_search_exclude_ids_same_contract(core, agent_a, agent_b) -> None:
    first = core.retain(agent_a, "semantic", {"statement": "search dedupe one"})
    core.retain(agent_a, "semantic", {"statement": "search dedupe two"})
    result = core.search(agent_b, "search dedupe", exclude_ids=[first["id"]])
    assert first["id"] not in [r["record"]["id"] for r in result["results"]]
    assert result["telemetry"]["deduplicated"] == [first["id"]]


# --- retrieval feedback (§10.4) ---------------------------------------------


def test_feedback_recorded(core, agent_a, agent_b) -> None:
    stored = core.retain(agent_a, "semantic", {"statement": "feedback target"})
    receipt = core.retrieval_feedback(agent_b, stored["id"], "relevant")
    assert receipt["status"] == "recorded"
    assert receipt["feedback_id"]
    assert receipt["signal"] == "relevant"
    rows = core.store.feedback_rows(stored["id"])
    assert len(rows) == 1
    assert rows[0]["actor_id"] == agent_b.id
    assert rows[0]["signal"] == "relevant"


def test_feedback_full_vocabulary(core, agent_a, agent_b) -> None:
    stored = core.retain(agent_a, "semantic", {"statement": "vocabulary target"})
    for signal in sorted(FEEDBACK_SIGNALS):
        core.retrieval_feedback(agent_b, stored["id"], signal, detail="probe")
    stats = core.store.feedback_stats(stored["id"])
    assert set(stats["records"][stored["id"]]["signals"]) == FEEDBACK_SIGNALS
    assert stats["total_rows"] == len(FEEDBACK_SIGNALS)


def test_feedback_rejects_unknown_signal(core, agent_a, agent_b) -> None:
    stored = core.retain(agent_a, "semantic", {"statement": "bad signal"})
    with pytest.raises(InvalidQuery, match="signal must be one of"):
        core.retrieval_feedback(agent_b, stored["id"], "truthy")


def test_feedback_requires_read_authorization(core, agent_a, agent_b) -> None:
    private = core.retain(
        agent_a,
        "semantic",
        {"statement": "private feedback probe"},
        access_scope="private",
    )
    with pytest.raises(NotFound):
        core.retrieval_feedback(agent_b, private["id"], "used")
    # no row may exist for a record the actor cannot read
    assert core.store.feedback_rows(private["id"]) == []


def test_feedback_appends_event_and_chain_verifies(core, agent_a, agent_b) -> None:
    stored = core.retain(agent_a, "semantic", {"statement": "event probe"})
    receipt = core.retrieval_feedback(agent_b, stored["id"], "helped")
    assert receipt["event_id"]
    assert core.store.verify_event_chain()["ok"] is True


def test_feedback_never_elevates_truth_or_popularity(
    core, agent_a, agent_b
) -> None:
    """A flood of positive signals from many actors must not change authority,
    confidence, lifecycle, or the retrieval score (popularity bias guard)."""
    stored = core.retain(
        agent_a,
        "semantic",
        {"statement": "popularity guard probe"},
        confidence=0.4,
    )
    doc_before = core.store.get_record(stored["id"])
    score_before = core.search(agent_b, "popularity guard probe")["results"][0][
        "score"
    ]
    for index in range(12):
        actor = human_actor(f"human:rat-{index}")
        for signal in ("relevant", "helped", "used", "outcome_success"):
            core.retrieval_feedback(actor, stored["id"], signal)
    doc_after = core.store.get_record(stored["id"])
    assert doc_after["epistemics"]["authority"] == doc_before["epistemics"][
        "authority"
    ]
    assert doc_after["epistemics"]["confidence"] == doc_before["epistemics"][
        "confidence"
    ]
    assert doc_after["lifecycle"] == doc_before["lifecycle"]
    score_after = core.search(agent_b, "popularity guard probe")["results"][0][
        "score"
    ]
    assert score_after == score_before
    # the stats expose distinct-actor counts so P4-6 can apply the guard
    stats = core.store.feedback_stats(stored["id"])
    entry = stats["records"][stored["id"]]
    assert entry["signals"]["relevant"] == 12
    assert len(entry["actors"]) == 12
    assert entry["actor_signals"]["human:rat-0::relevant"] == 1
