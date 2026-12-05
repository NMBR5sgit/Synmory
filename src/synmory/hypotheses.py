"""Phase 6 (P6-3, §20): cross-domain hypothesis generation.

§11.4 gives the progression Observation → Candidate Pattern → Hypothesis →
Experiment/Corroboration → Validated Finding; §11.5 requires comparing
context before proposing a generalized lesson and warns: "Independence must
not be assumed when agents used the same source or copied one another."

This module is deterministic:

- ``pattern_summary`` describes one pattern anchor: the record plus its
  corroborating source records (supports edges in either direction).
- ``compare_patterns`` compares two anchors across namespaces and applies
  the §11.5 independence rule: a shared source record OR identical content
  (copied payload) means the observations are NOT independent. It also
  reports each anchor's context (creator agent/model/framework, namespace)
  for the "compare context, tools, model versions, environments" step.
- ``propose_hypothesis`` retains a ``hypothesis`` record from corroborating
  evidence. A hypothesis is never a fact: it is stored with status open,
  PROPOSED authority, full evidence provenance, and the same-namespace
  relation edges it can legally carry (cross-namespace evidence still
  counts — the envelope's evidence_refs is the provenance of record).
"""

from __future__ import annotations

from typing import Any

from .authority import PROPOSED
from .canonical import payload_hash
from .errors import NotFound, SchemaError

__all__ = [
    "compare_patterns",
    "pattern_summary",
    "propose_hypothesis",
]


def _sources_of(store: Any, record_id: str) -> list[str]:
    sources: set[str] = set()
    for e in store.relations_for(record_id, limit=100):
        if e.get("rel_type") != "supports":
            continue
        if e["to_id"] == record_id:
            sources.add(e["from_id"])
        elif e["from_id"] == record_id:
            sources.add(e["to_id"])
    return sorted(sources)


def _context_of(doc: dict[str, Any]) -> dict[str, Any]:
    """§11.5 context profile for an anchor: who/what produced it."""
    creator = doc.get("creator") or {}
    return {
        "agent_id": creator.get("agent_id") or creator.get("actor_id"),
        "model": creator.get("model"),
        "framework": creator.get("framework"),
        "namespace_id": doc.get("namespace_id"),
        "record_type": doc.get("record_type"),
    }


def pattern_summary(store: Any, record_id: str) -> dict[str, Any]:
    """One pattern anchor: the record, its corroborating sources, and the
    §11.5 context profile used for independence comparison."""
    doc = store.get_record(record_id)
    if doc is None:
        return {"id": record_id, "found": False}
    sources = _sources_of(store, record_id)
    return {
        "id": record_id,
        "found": True,
        "record_type": doc.get("record_type"),
        "namespace_id": doc.get("namespace_id"),
        "sources": sources,
        "source_count": len(sources),
        "content_hash": payload_hash(
            doc.get("record_type") or "",
            doc.get("payload") or {},
            doc.get("namespace_id") or "",
        ),
        "context": _context_of(doc),
    }


def compare_patterns(
    store: Any, pattern_a_id: str, pattern_b_id: str
) -> dict[str, Any]:
    """Compare two pattern anchors across domains (§11.5).

    ``cross_domain`` reports namespace separation; ``independent`` applies
    the §11.5 rule — a shared source means the same evidence is doing the
    corroborating twice, so the patterns are NOT independent observations.
    """
    a = pattern_summary(store, pattern_a_id)
    b = pattern_summary(store, pattern_b_id)
    if not a["found"] or not b["found"]:
        missing = []
        if not a["found"]:
            missing.append(f"a ({pattern_a_id})")
        if not b["found"]:
            missing.append(f"b ({pattern_b_id})")
        return {
            "ok": False,
            "error": "pattern not found: " + ", ".join(missing),
            "pattern_a": a,
            "pattern_b": b,
        }
    shared = sorted(set(a["sources"]) & set(b["sources"]))
    same_ns = a["namespace_id"] == b["namespace_id"]
    # §11.5: copied content is NOT independent — identical capture identity.
    copied = a["content_hash"] == b["content_hash"]
    independent = not shared and not copied
    if shared:
        reason = (
            "shared source(s) "
            + ", ".join(shared)
            + " — the same evidence cannot corroborate twice (§11.5)"
        )
    elif copied:
        reason = (
            "identical content (payload hash match) — the second is a copy, "
            "not an independent observation (§11.5)"
        )
    else:
        reason = "no shared source records and distinct content; independent evidence"
    return {
        "ok": True,
        "pattern_a": a,
        "pattern_b": b,
        "same_namespace": same_ns,
        "cross_domain": not same_ns,
        "shared_sources": shared,
        "content_copies": copied,
        "independent": independent,
        "reason": reason,
    }


def propose_hypothesis(
    core: Any,
    actor: Any,
    statement: str,
    evidence_ids: list[str],
    *,
    conditions: list[str] | None = None,
    expected_outcome: str | None = None,
    confidence: float = 0.5,
) -> dict[str, Any]:
    """Retain a hypothesis from corroborating evidence (never a fact).

    Requires >= 2 distinct readable evidence records. The envelope's
    evidence_refs carries the full provenance across namespaces; relation
    edges (``evidence_for``) are added where the same-namespace relation
    policy allows and skipped otherwise — reported, never hidden.
    """
    store = core.store
    if not statement or not statement.strip():
        raise SchemaError("statement must not be empty")
    if len(evidence_ids) < 2:
        raise SchemaError("at least two evidence records are required")
    seen: set[str] = set()
    for eid in evidence_ids:
        doc = store.get_record(eid)
        if doc is None:
            raise NotFound(f"evidence {eid} not found")
        seen.add(eid)
    unique = sorted(seen)
    namespaces = sorted({
        store.get_record(eid)["namespace_id"] for eid in unique
    })
    payload: dict[str, Any] = {
        "prediction": statement.strip(),
        "text": statement.strip(),
        "status": "open",
    }
    if conditions:
        payload["conditions"] = list(conditions)
    if expected_outcome:
        payload["expected_outcome"] = expected_outcome
    # A proposal is below an observation: explicit PROPOSED authority
    # (rank 2), never the engine default agent_observed.
    result = core.retain(
        actor,
        "hypothesis",
        payload,
        confidence=confidence,
        evidence_refs=unique,
        authority=PROPOSED,
    )
    hyp_id = result["id"]
    hyp_doc = store.get_record(hyp_id) or {}
    hyp_ns = hyp_doc.get("namespace_id")
    edges_added = []
    edges_skipped = []
    for eid in unique:
        if store.get_record(eid).get("namespace_id") == hyp_ns:
            core.relate(actor, eid, hyp_id, "evidence_for")
            edges_added.append(eid)
        else:
            edges_skipped.append(eid)
    return {
        "created": True,
        "record_id": hyp_id,
        "status": "open",
        "evidence": unique,
        "evidence_namespaces": namespaces,
        "cross_domain": len(namespaces) > 1,
        "edges_added": edges_added,
        "edges_skipped_cross_namespace": edges_skipped,
    }
