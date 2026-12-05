from __future__ import annotations

import pytest

from conftest import procedure_payload
from synmory.canonical import iso_after
from synmory.errors import InvalidHandle, InvalidQuery, NotFound
from synmory.identity import agent_actor


def test_exact_identifier_match(core, agent_a, agent_b) -> None:
    stored = core.retain(agent_a, "procedure", procedure_payload())
    result = core.search(agent_b, stored["id"])
    assert result["results"]
    assert result["results"][0]["record"]["id"] == stored["id"]
    assert "identifier_match" in result["results"][0]["retrieval_reason"]["basis"]


def test_exact_text_match(core, agent_a, agent_b) -> None:
    core.retain(agent_a, "procedure", procedure_payload())
    result = core.search(agent_b, "Safely restart the Synmory MCP server")
    assert result["results"]
    assert "exact_text_match" in result["results"][0]["retrieval_reason"]["basis"]


def test_lexical_match_without_exact_phrase(core, agent_a, agent_b) -> None:
    core.retain(agent_a, "procedure", procedure_payload())
    result = core.search(agent_b, "restart mcp")
    assert result["results"]
    assert any(
        "lexical_match" in item["retrieval_reason"]["basis"]
        for item in result["results"]
    )


def test_empty_query_is_rejected(core, agent_a) -> None:
    with pytest.raises(InvalidQuery):
        core.search(agent_a, "   ")


def test_context_reports_telemetry(core, agent_a, agent_b) -> None:
    core.retain(agent_a, "procedure", procedure_payload())
    result = core.context(agent_b, "restart mcp")
    telemetry = result["telemetry"]
    for key in (
        "tokens_estimated",
        "tokens_returned",
        "embedding_calls",
        "reranker_calls",
        "model_calls",
        "elapsed_ms",
    ):
        assert key in telemetry
    assert telemetry["embedding_calls"] == 0
    assert "untrusted data" in result["context"]


def test_budget_limits_returned_items(core, agent_a, agent_b) -> None:
    for index in range(8):
        core.retain(
            agent_a,
            "procedure",
            procedure_payload(f"restart procedure variant {index}"),
        )
    result = core.search(agent_b, "restart procedure", budget_tokens=1)
    assert len(result["results"]) == 1


def test_deadline_returns_explicit_degradation(core, agent_a, agent_b) -> None:
    core.retain(agent_a, "procedure", procedure_payload())
    result = core.search(agent_b, "restart", deadline_ms=0)
    assert result["status"] == "degraded_timeout"
    assert result["telemetry"]["deadline_ms"] == 0


def test_handle_is_actor_bound(core, agent_a, agent_b) -> None:
    stored = core.retain(agent_a, "procedure", procedure_payload())
    handle = core.get(agent_a, stored["id"])["handle"]
    with pytest.raises(InvalidHandle):
        core.expand(agent_b, handle)
    assert core.expand(agent_a, handle)["record"]["id"] == stored["id"]


def test_handle_expiry_enforced(core, agent_a) -> None:
    stored = core.retain(agent_a, "procedure", procedure_payload())
    handle = core.get(agent_a, stored["id"])["handle"]
    core.store.conn.execute(
        "UPDATE handles SET expires_at = ? WHERE token = ?",
        ("2000-01-01T00:00:00.000Z", handle),
    )
    with pytest.raises(InvalidHandle):
        core.expand(agent_a, handle)


def test_expired_handles_are_purged_periodically(core, agent_a) -> None:
    stored = core.retain(agent_a, "procedure", procedure_payload())
    for index in range(5):
        core.store.conn.execute(
            "INSERT INTO handles(token, record_id, actor_id, namespace_id, "
            "purpose, issued_at, expires_at) VALUES (?,?,?,?,?,?,?)",
            (
                f"expired-{index}",
                stored["id"],
                agent_a.id,
                "shared",
                "search_result",
                "2000-01-01T00:00:00.000Z",
                "2000-01-01T00:00:00.000Z",
            ),
        )
    before = core.store.conn.execute(
        "SELECT COUNT(*) FROM handles WHERE token LIKE 'expired-%'"
    ).fetchone()[0]
    assert before == 5

    for _ in range(core.retrieval.PURGE_EVERY):
        core.retrieval.issue_handle(agent_a, stored["record"], purpose="test")

    remaining = core.store.conn.execute(
        "SELECT COUNT(*) FROM handles WHERE token LIKE 'expired-%'"
    ).fetchone()[0]
    assert remaining == 0
    live = core.retrieval.issue_handle(agent_a, stored["record"], purpose="test")
    assert core.expand(agent_a, live)["record"]["id"] == stored["id"]


def test_handle_does_not_reveal_record_id(core, agent_a) -> None:
    stored = core.retain(agent_a, "procedure", procedure_payload())
    handle = core.get(agent_a, stored["id"])["handle"]
    assert stored["id"] not in handle


def test_private_record_absent_from_reasons(core, agent_a, agent_b) -> None:
    secret = core.retain(
        agent_a,
        "semantic",
        {"title": "zebra classified phrase", "statement": "zebra classified phrase"},
        access_scope="private",
    )
    result = core.search(agent_b, "zebra classified phrase")
    assert all(item["record"]["id"] != secret["id"] for item in result["results"])
    for item in result["results"]:
        assert "zebra" not in str(item["retrieval_reason"])


def test_restricted_record_requires_admin(core, agent_a, agent_b) -> None:
    stored = core.retain(
        agent_a,
        "semantic",
        {"statement": "restricted material"},
        access_scope="restricted",
    )
    with pytest.raises(NotFound):
        core.get(agent_b, stored["id"])
    assert core.get(agent_a, stored["id"])["record"]["id"] == stored["id"]


def test_superseded_revision_maps_to_current(core, agent_a, agent_b) -> None:
    first = core.retain(agent_a, "semantic", {"statement": "old wording"})
    second = core.revise(agent_a, first["id"], patch={"statement": "new wording"})
    result = core.search(agent_b, "old wording")
    ids = [item["record"]["id"] for item in result["results"]]
    assert second["id"] in ids
    assert first["id"] not in ids
