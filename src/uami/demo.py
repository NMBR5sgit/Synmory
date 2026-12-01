"""Phase 1.0 end-to-end falsification slice.

One host, two real local agents:

1. Agent A stores a useful procedure with provenance.
2. Agent B retrieves it through the normal search path, expands the opaque
   handle, and records that it applied the procedure with evidence.
3. Provenance, authority, and retrieval reasons are checked.
4. A revision, history, relationship, and the offline outbox are exercised.

Returns a transcript with explicit pass/fail checks. Nothing here is a mock
of the retrieval path: every step uses the same core and SQLite store the
MCP server uses.
"""

from __future__ import annotations

from typing import Any

from .core import MemoryCore
from .identity import Actor
from .outbox import Outbox
from .service import MemoryService

PROCEDURE = {
    "title": "Safely restart the UAMI MCP server",
    "prerequisites": ["The UAMI data directory is configured and writable."],
    "steps": [
        {"action": "Stop the MCP client session so no tool call is in flight."},
        {"action": "Run 'uami status' and confirm recovery.ok is true."},
        {"action": "Start 'python -m uami serve' with the configured data directory."},
        {"action": "Call memory_status and confirm state ONLINE_READY."},
    ],
    "expected_result": "The service is ready and history is unchanged.",
    "failure_modes": [
        "If recovery fails, do not delete the database; inspect diagnostics."
    ],
    "tags": ["operations", "restart", "mcp", "procedure"],
}


def run_demo(
    core: MemoryCore, *, agent_a: Actor, agent_b: Actor, outbox: Outbox | None = None
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, condition: bool, detail: Any = None) -> None:
        checks.append({"check": name, "passed": bool(condition), "detail": detail})

    # 1. Agent A records a procedure.
    stored = core.retain(
        agent_a,
        "procedure",
        PROCEDURE,
        subtype="skill",
        importance=0.9,
        evidence_refs=["demo://agent-a/observed-restart"],
        session_id="demo-session-a",
    )
    procedure_id = stored["id"]
    check("agent_a_stored_procedure", stored["status"] == "stored", procedure_id)
    check(
        "procedure_authority_is_agent_observed",
        stored["record"]["epistemics"]["authority"] == "agent_observed",
    )

    # 2. Agent B retrieves it by meaning, not by id.
    search = core.search(agent_b, "restart uami mcp safely", limit=5)
    hit = next(
        (item for item in search["results"] if item["record"]["id"] == procedure_id),
        None,
    )
    check("agent_b_found_procedure", hit is not None, len(search["results"]))
    check(
        "retrieval_reason_is_present",
        bool(hit and hit["retrieval_reason"]["basis"]),
        hit["retrieval_reason"] if hit else None,
    )
    check(
        "retrieval_reports_zero_model_cost",
        search["telemetry"]["embedding_calls"] == 0
        and search["telemetry"]["model_calls"] == 0,
    )

    # 3. Agent B expands the handle and confirms provenance.
    expanded = core.expand(agent_b, hit["handle"]) if hit else None
    check("agent_b_expanded_handle", expanded is not None)
    if expanded:
        provenance = expanded["record"]["provenance"]
        check(
            "provenance_names_agent_a",
            provenance["actor_id"] == agent_a.id,
            provenance["actor_id"],
        )
        check(
            "agent_b_did_not_become_owner",
            expanded["record"]["owner_id"] == agent_a.id,
        )

    # 4. Agent B records that it applied the procedure, citing evidence.
    applied = core.retain(
        agent_b,
        "episodic",
        {
            "title": "Applied UAMI restart procedure",
            "outcome": "success",
            "procedure_followed": procedure_id,
        },
        subtype="experience",
        evidence_refs=[procedure_id],
        session_id="demo-session-b",
    )
    check("agent_b_recorded_application", applied["status"] == "stored")

    # 5. Relationship and one-hop traversal.
    related = core.relate(agent_b, applied["id"], procedure_id, "validated_by")
    check("relationship_created", related["status"] == "related")
    traversal = core.traversals(agent_b, applied["id"])
    check("one_hop_traversal", traversal["count"] == 1, traversal["count"])

    # 6. Revision keeps the old record and its history.
    revised = core.revise(
        agent_a,
        procedure_id,
        patch={"expected_result": "The service reports ONLINE_READY."},
        reason="tighten the success criterion",
        expected_revision=1,
    )
    history = core.history(agent_b, procedure_id)
    check("revision_created", revised["status"] == "revised")
    check("history_keeps_both_revisions", history["count"] == 2)
    check(
        "current_points_to_revision_two",
        history["current_id"] == revised["id"],
        history["current_id"],
    )

    # 7. Permission boundary: an actor outside the namespace sees nothing.
    outsider = Actor(
        id="agent:outsider",
        kind="agent",
        namespaces=frozenset({"elsewhere"}),
    )
    outsider_results = core.search(outsider, "restart uami mcp safely")
    check("namespace_isolation", outsider_results["results"] == [])

    # 8. Offline outbox: queue durably, validate, acknowledge.
    if outbox is not None:
        queued = outbox.enqueue(
            "memory_retain",
            payload={"record_type": "semantic", "reason": "offline demo"},
            agent_id=agent_b.id,
        )
        check("outbox_queued_locally", queued["state"] == "queued_locally")
        validation = outbox.validate()
        check("outbox_validates", validation["ok"], validation["state"])
        acked = outbox.mark_acked(queued["op_id"], {"status": "applied"})
        check("outbox_ack_recorded", acked["state"] == "acked")
        check(
            "outbox_duplicate_ack_is_idempotent",
            outbox.mark_acked(queued["op_id"])["duplicate"] is True,
        )

    passed = all(item["passed"] for item in checks)
    return {
        "phase": "1.0",
        "passed": passed,
        "checks": checks,
        "procedure_id": procedure_id,
        "applied_id": applied["id"],
        "revised_id": revised["id"],
        "context_preview": core.context(agent_b, "restart uami mcp safely")[
            "context"
        ][:600],
    }


def run_demo_service(service: MemoryService, *, agent_a: Actor, agent_b: Actor) -> dict[str, Any]:
    if not service.ready:
        raise RuntimeError(
            f"service is not ready ({service.state}); demo requires recovery"
        )
    return run_demo(service.core, agent_a=agent_a, agent_b=agent_b, outbox=service.outbox)
