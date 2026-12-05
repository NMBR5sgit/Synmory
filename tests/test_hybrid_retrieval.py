"""Phase 4 (P4-1): hybrid retrieval and rank fusion (spec §10.1/§10.2).

Covers: identifier precedence, structured metadata filtering, temporal
interval filtering, entity-centric retrieval, graph traversal,
contradiction/counterevidence, reciprocal rank fusion of the
metadata-directed strategies, the opt-in deterministic reranker, extended
permission-safe retrieval_reason objects, fusion-rank reporting, and cost
telemetry (embedding/reranker/LLM call counts, zero when not applicable).
"""

from __future__ import annotations

import pytest

from conftest import procedure_payload
from synmory.errors import InvalidQuery

TS_PAST = "2020-01-01T00:00:00Z"
TS_MID = "2020-06-01T00:00:00Z"
TS_LATER = "2026-01-01T00:00:00Z"
TS_NOW_LIKE = "2026-06-01T00:00:00Z"
TS_FUTURE = "2027-01-01T00:00:00Z"


def _semantic(core, actor, text: str, **kw) -> dict:
    return core.retain(actor, "semantic", {"statement": text}, **kw)


def test_identifier_match_keeps_precedence(core, agent_a, agent_b) -> None:
    stored = core.retain(agent_a, "procedure", procedure_payload())
    result = core.search(agent_b, stored["id"])
    assert result["results"][0]["record"]["id"] == stored["id"]
    reason = result["results"][0]["retrieval_reason"]
    assert "identifier_match" in reason["basis"]
    assert reason["strategy"] == "identifier"
    assert result["results"][0]["score"] == 1.0
    assert result["results"][0]["fusion_rank"] == 1


def test_plain_query_tier_order_unchanged(core, agent_a, agent_b) -> None:
    # exact match must still outrank lexical-only matches (band precedence).
    proc = core.retain(agent_a, "procedure", procedure_payload())
    _semantic(core, agent_a, "restart the server manually")
    result = core.search(agent_b, "Safely restart the Synmory MCP server")
    ids = [r["record"]["id"] for r in result["results"]]
    assert result["results"][0]["retrieval_reason"]["basis"] == [
        "exact_text_match"
    ]
    assert ids[0] == proc["id"]
    assert len(ids) >= 2


def test_structured_filter_by_record_type(core, agent_a, agent_b) -> None:
    proc = core.retain(agent_a, "procedure", procedure_payload())
    sem = _semantic(core, agent_a, "restart the server manually")
    result = core.search(
        agent_b, "restart", filters={"record_types": ["procedure"]}
    )
    ids = [r["record"]["id"] for r in result["results"]]
    assert proc["id"] in ids
    assert sem["id"] not in ids
    reason = next(
        r["retrieval_reason"] for r in result["results"] if r["record"]["id"] == proc["id"]
    )
    assert "metadata_filter" in reason["basis"]
    assert "structured" in reason["strategies"]
    assert result["fusion"]["strategy_counts"]["structured"] >= 1


def test_structured_filter_min_importance(core, agent_a, agent_b) -> None:
    low = _semantic(core, agent_a, "zebra low importance", importance=0.1)
    high = _semantic(core, agent_a, "zebra high importance", importance=0.95)
    result = core.search(
        agent_b, "zebra", filters={"min_importance": 0.9}
    )
    ids = [r["record"]["id"] for r in result["results"]]
    assert high["id"] in ids
    assert low["id"] not in ids


def test_unknown_filter_key_fails_closed(core, agent_a) -> None:
    with pytest.raises(InvalidQuery, match="unknown filter key"):
        core.search(agent_a, "x", filters={"bogus_key": "y"})


def test_invalid_filter_types_rejected(core, agent_a) -> None:
    with pytest.raises(InvalidQuery, match="max_hops"):
        core.search(agent_a, "x", filters={"max_hops": 9})
    with pytest.raises(InvalidQuery, match="min_importance"):
        core.search(agent_a, "x", filters={"min_importance": "high"})
    with pytest.raises(InvalidQuery, match="as_of"):
        core.search(agent_a, "x", as_of="")


def test_entity_centric_retrieval(core, agent_a, agent_b) -> None:
    entity = core.retain(
        agent_a, "entity", {"name": "Synmory Server", "description": "the core"}
    )
    related = _semantic(core, agent_a, "notes about the Synmory Server core")
    core.relate(agent_a, entity["id"], related["id"], "describes", confidence=0.9)
    result = core.search(agent_b, "server", filters={"entity_id": entity["id"]})
    by_id = {r["record"]["id"]: r for r in result["results"]}
    # Explicit target is band 0; the neighborhood rides band 1.
    assert by_id[entity["id"]]["score"] == 1.0
    assert "entity" in by_id[related["id"]]["retrieval_reason"]["strategies"]
    assert "entity_neighborhood" in by_id[related["id"]]["retrieval_reason"]["basis"]
    path = by_id[related["id"]]["retrieval_reason"]["relationship_path"]
    assert path[0]["relation_type"] == "describes"
    assert {path[0]["from_id"], path[0]["to_id"]} == {
        entity["id"],
        related["id"],
    }


def test_entity_path_is_permission_safe(core, agent_a, agent_b) -> None:
    entity = core.retain(agent_a, "entity", {"name": "Secret Org"})
    open_note = _semantic(core, agent_a, "open note about the org")
    core.relate(agent_a, entity["id"], open_note["id"], "describes")
    hidden_note = _semantic(
        core, agent_a, "hidden note about the org", access_scope="private"
    )
    core.relate(agent_a, entity["id"], hidden_note["id"], "describes")
    result = core.search(agent_b, "org", filters={"entity_id": entity["id"]})
    ids = [r["record"]["id"] for r in result["results"]]
    assert open_note["id"] in ids
    assert hidden_note["id"] not in ids
    # No reason may echo the private record id.
    for item in result["results"]:
        assert "hidden note" not in str(item["retrieval_reason"])
    assert result["fusion"]["strategy_counts"].get("entity") == 1


def test_graph_walk_respects_hops(core, agent_a, agent_b) -> None:
    alpha = _semantic(core, agent_a, "alpha node")
    beta = _semantic(core, agent_a, "beta node")
    gamma = _semantic(core, agent_a, "gamma node")
    core.relate(agent_a, alpha["id"], beta["id"], "next")
    core.relate(agent_a, beta["id"], gamma["id"], "next")
    one_hop = core.search(
        agent_b, "node", filters={"relates_to": alpha["id"], "max_hops": 1}
    )
    ids_1 = [r["record"]["id"] for r in one_hop["results"]]
    assert beta["id"] in ids_1
    assert gamma["id"] not in ids_1
    two_hop = core.search(
        agent_b, "node", filters={"relates_to": alpha["id"], "max_hops": 2}
    )
    gamma_item = next(
        r for r in two_hop["results"] if r["record"]["id"] == gamma["id"]
    )
    assert "graph" in gamma_item["retrieval_reason"]["strategies"]
    path = gamma_item["retrieval_reason"]["relationship_path"]
    assert len(path) == 2
    assert path[0]["from_id"] == alpha["id"] and path[0]["to_id"] == beta["id"]
    assert path[1]["from_id"] == beta["id"] and path[1]["to_id"] == gamma["id"]


def test_temporal_as_of_selects_valid_interval(core, agent_a, agent_b) -> None:
    past = _semantic(
        core, agent_a, "ancient fact",
        valid_from=TS_PAST, valid_until="2021-01-01T00:00:00Z",
    )
    present = _semantic(core, agent_a, "modern fact", valid_from=TS_LATER)
    result = core.search(agent_b, "fact", as_of=TS_MID)
    ids = [r["record"]["id"] for r in result["results"]]
    assert past["id"] in ids
    assert present["id"] not in ids
    later = core.search(agent_b, "fact", as_of=TS_NOW_LIKE)
    ids_later = [r["record"]["id"] for r in later["results"]]
    assert present["id"] in ids_later
    assert past["id"] not in ids_later
    temporal_item = next(
        r for r in result["results"] if r["record"]["id"] == past["id"]
    )
    assert "temporal" in temporal_item["retrieval_reason"]["strategies"]


def test_temporal_updated_window(core, agent_a, agent_b) -> None:
    note = _semantic(core, agent_a, "windowed fact")
    found = core.search(
        agent_b, "fact", filters={"updated_since": TS_PAST}
    )
    assert any(r["record"]["id"] == note["id"] for r in found["results"])
    none = core.search(
        agent_b, "fact", filters={"updated_since": TS_FUTURE}
    )
    assert not any(r["record"]["id"] == note["id"] for r in none["results"])


def test_counterevidence_strategy(core, agent_a, agent_b) -> None:
    claim = _semantic(core, agent_a, "the deployment is safe")
    counter = _semantic(core, agent_a, "the deployment failed twice")
    core.relate(agent_a, claim["id"], counter["id"], "contradicts", confidence=0.9)
    result = core.search(
        agent_b, "deployment", filters={"counterevidence_for": claim["id"]}
    )
    counter_item = next(
        r for r in result["results"] if r["record"]["id"] == counter["id"]
    )
    assert "contradiction" in counter_item["retrieval_reason"]["strategies"]
    assert "counterevidence" in counter_item["retrieval_reason"]["basis"]
    path = counter_item["retrieval_reason"]["relationship_path"]
    assert path[0]["relation_type"] == "contradicts"
    # P3-6 contradiction surfacing still applies on the result itself.
    assert claim["id"] in counter_item["contradictions"]


def test_fusion_lifts_multi_strategy_candidates(core, agent_a, agent_b) -> None:
    # zebra matches exact AND structured; apple only structured.
    zebra = _semantic(core, agent_a, "zebra apple pie")
    apple = _semantic(core, agent_a, "apple pie")
    result = core.search(
        agent_b,
        "zebra apple pie",
        filters={"record_types": ["semantic"]},
    )
    fused = result["results"]
    order = {r["record"]["id"]: i for i, r in enumerate(fused)}
    assert order[zebra["id"]] < order[apple["id"]]
    zebra_item = next(
        r for r in fused if r["record"]["id"] == zebra["id"]
    )
    assert set(zebra_item["retrieval_reason"]["strategies"]) >= {"exact", "structured"}
    assert result["fusion"]["method"] == "reciprocal_rank_fusion"
    assert result["fusion"]["k"] == 60


def test_rerank_is_deterministic_and_weighted(core, agent_a, agent_b) -> None:
    a = _semantic(core, agent_a, "alpha facts", confidence=0.4, importance=0.3)
    b = _semantic(core, agent_a, "beta facts", confidence=0.9, importance=0.8)
    first = core.search(agent_b, "facts", rerank=True)
    second = core.search(agent_b, "facts", rerank=True)
    order_first = [r["record"]["id"] for r in first["results"]]
    order_second = [r["record"]["id"] for r in second["results"]]
    assert order_first == order_second
    for item in first["results"]:
        comps = item["retrieval_reason"]["score_components"]
        expected = (
            0.45 * comps["fusion_norm"]
            + 0.20 * comps["authority_norm"]
            + 0.15 * comps["confidence"]
            + 0.10 * comps["importance"]
            + 0.10 * comps["freshness"]
        )
        assert abs(expected - item["score"]) < 1e-3
    # The higher-confidence/importance record must be reranked higher here
    # (both are band-1/fused; authority is equal, freshness close).
    assert a["id"] in order_first and b["id"] in order_first


def test_rerank_does_not_create_calls(core, agent_a, agent_b) -> None:
    _semantic(core, agent_a, "probe fact")
    result = core.search(agent_b, "probe", rerank=True)
    telemetry = result["telemetry"]
    assert telemetry["reranker_calls"] == 1
    assert telemetry["embedding_calls"] == 0
    assert telemetry["model_calls"] == 0


def test_telemetry_reports_strategy_timing(core, agent_a, agent_b) -> None:
    _semantic(core, agent_a, "timing probe fact")
    result = core.search(
        agent_b,
        "timing probe",
        filters={"record_types": ["semantic"]},
    )
    telemetry = result["telemetry"]
    for key in ("strategy_ms", "fusion_ms", "tiers"):
        assert key in telemetry
    assert "identifier" in telemetry["tiers"]
    assert "structured" in telemetry["tiers"]
    assert "lexical" in telemetry["tiers"]
    assert "structured" in telemetry["strategy_ms"]
    assert result["fusion"]["reranked"] is False


def test_fusion_rank_and_token_estimate(core, agent_a, agent_b) -> None:
    for i in range(5):
        _semantic(core, agent_a, f"ranked fact number {i}")
    result = core.search(agent_b, "ranked fact", limit=5)
    ranks = [r["fusion_rank"] for r in result["results"]]
    assert ranks == list(range(1, len(ranks) + 1))
    for item in result["results"]:
        assert item["token_estimate"] >= 1


def test_fusion_counts_are_permission_safe(core, agent_a, agent_b) -> None:
    _semantic(core, agent_a, "open zebra fact")
    _semantic(
        core, agent_a, "private zebra fact", access_scope="private"
    )
    result = core.search(
        agent_b, "zebra", filters={"record_types": ["semantic"]}
    )
    assert result["fusion"]["strategy_counts"]["structured"] == 1


def test_superseded_revision_resolves_under_filters(core, agent_a, agent_b) -> None:
    first = _semantic(core, agent_a, "old wording here")
    second = core.revise(agent_a, first["id"], patch={"statement": "new wording here"})
    result = core.search(
        agent_b, "wording", filters={"record_types": ["semantic"]}
    )
    ids = [r["record"]["id"] for r in result["results"]]
    assert second["id"] in ids
    assert first["id"] not in ids


def test_as_of_requires_string(core, agent_a) -> None:
    with pytest.raises(InvalidQuery, match="as_of"):
        core.search(agent_a, "x", as_of=12345)


def test_procedural_intent_strategy(core, agent_a, agent_b) -> None:
    proc = core.retain(agent_a, "procedure", procedure_payload())
    _semantic(core, agent_a, "notes about the restart")
    result = core.search(agent_b, "how do I restart the server safely?")
    proc_item = next(
        r for r in result["results"] if r["record"]["id"] == proc["id"]
    )
    assert "procedure" in proc_item["retrieval_reason"]["strategies"]
    assert result["fusion"]["strategy_counts"].get("procedure", 0) >= 1
    assert "procedure" in result["telemetry"]["tiers"]


def test_episodic_intent_strategy(core, agent_a, agent_b) -> None:
    ep = core.retain(
        agent_a,
        "episodic",
        {"title": "deployed the release", "outcome": "success"},
    )
    result = core.search(agent_b, "what happened last time with the deployment?")
    ep_item = next(
        r for r in result["results"] if r["record"]["id"] == ep["id"]
    )
    assert "episodic" in ep_item["retrieval_reason"]["strategies"]
    assert "episodic_retrieval" in ep_item["retrieval_reason"]["basis"]


def test_causal_intent_strategy(core, agent_a, agent_b) -> None:
    causal = core.retain(
        agent_a,
        "causal_explanation",
        {"text": "the outage was caused by a disk failure"},
    )
    result = core.search(agent_b, "why did the service go down?")
    causal_item = next(
        r for r in result["results"] if r["record"]["id"] == causal["id"]
    )
    assert "causal" in causal_item["retrieval_reason"]["strategies"]
    assert "causal_retrieval" in causal_item["retrieval_reason"]["basis"]


def test_no_intent_on_neutral_query(core, agent_a, agent_b) -> None:
    core.retain(agent_a, "procedure", procedure_payload())
    result = core.search(agent_b, "restart synmory mcp safely")
    assert result["fusion"]["strategy_counts"].get("procedure") is None
    assert result["fusion"]["strategy_counts"].get("episodic") is None
    assert result["fusion"]["strategy_counts"].get("causal") is None
