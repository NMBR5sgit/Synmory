"""Phase 6 (P6-2, §20): advanced meta-memory (deterministic).

§11.1 calls for knowledge-gap detection; §11.8 for self-model awareness.
This module answers the two meta-questions the engine can answer honestly
about itself:

- ``knowledge_gaps``: for a list of topic queries, does the store hold
  authorized support, and how strong is it? Each query is classified as
  known / weakly_supported / unknown. "Known" requires a top result whose
  score reaches a full top-rank RRF contribution (1 / (RRF_K + 1)) — a
  result below that is support, but weak support.
- ``memory_quality_report``: structural health per record type — corroboration
  rate (supports edges), contradiction rate (contradicts edges), staleness
  rate (lifecycle stale/disputed), average epistemic confidence.
"""

from __future__ import annotations

from typing import Any

from .identity import may_read
from .retrieval import RRF_K

# A top-rank result in one retrieval list contributes 1/(k+1) to the fused
# score. Reaching it means the store holds a strong match, not a near miss.
KNOWN_THRESHOLD = round(1.0 / (RRF_K + 1), 6)

STALE_LIFECYCLES = frozenset({"stale", "disputed"})

__all__ = [
    "KNOWN_THRESHOLD",
    "STALE_LIFECYCLES",
    "knowledge_gaps",
    "memory_quality_report",
]


def knowledge_gaps(
    core: Any,
    actor: Any,
    queries: list[str],
    *,
    limit: int = 5,
    known_threshold: float = KNOWN_THRESHOLD,
) -> dict[str, Any]:
    """Classify each query as known / weakly supported / unknown.

    The classification is deterministic and honest: it uses the same
    authorized retrieval path an agent would, and it reports the score that
    decided the facet. A query with results below ``known_threshold`` is
    weakly supported, not known; a query with no results is unknown.
    """
    gaps: list[dict[str, Any]] = []
    for q in queries:
        found = core.search(actor, q, limit=limit)
        results = found.get("results") or []
        top = results[0] if results else None
        score = round(float(top["score"]), 6) if top else 0.0
        if top is not None and score >= known_threshold:
            facet = "known"
        elif top is not None:
            facet = "weakly_supported"
        else:
            facet = "unknown"
        gaps.append(
            {
                "query": q,
                "facet": facet,
                "top_id": top["record"]["id"] if top else None,
                "top_score": score,
                "result_count": len(results),
            }
        )
    summary = {
        "known": sum(1 for g in gaps if g["facet"] == "known"),
        "weakly_supported": sum(1 for g in gaps if g["facet"] == "weakly_supported"),
        "unknown": sum(1 for g in gaps if g["facet"] == "unknown"),
    }
    return {
        "gaps": gaps,
        "summary": summary,
        "known_threshold": known_threshold,
    }


def memory_quality_report(
    store: Any,
    actor: Any,
    *,
    as_of: str | None = None,
    limit: int = 2000,
) -> dict[str, Any]:
    """Structural health of the actor's readable memory at ``as_of``.

    Rates are fractions of the readable record set; unauthorized or
    superseded records are excluded (suppressed_unauthorized counts what
    access control withheld). Staleness is lifecycle-based, not
    elapsed-time-based (§11.10 freshness is determined from dependency
    revisions).
    """
    from .canonical import now_iso

    as_of = as_of or now_iso()
    namespaces = sorted(actor.namespaces) or None
    ids = store.valid_records_at(as_of, namespaces=namespaces, limit=limit)
    # stale/disputed records are excluded from valid_records_at but are
    # exactly what a quality report must account for
    stale_ids = store.lifecycle_records(
        tuple(STALE_LIFECYCLES), namespaces=namespaces, limit=limit
    )
    ids = ids + [rid for rid in stale_ids if rid not in ids]
    total = 0
    suppressed = 0
    by_type: dict[str, int] = {}
    supported = 0
    contradicted = 0
    stale = 0
    confidences: list[float] = []
    for rid in ids:
        doc = store.get_record(rid)
        if doc is None:
            continue
        if not may_read(actor, doc):
            suppressed += 1
            continue
        total += 1
        rtype = doc.get("record_type") or "unknown"
        by_type[rtype] = by_type.get(rtype, 0) + 1
        rels = store.relations_for(rid, limit=100)
        if any(r.get("rel_type") == "supports" for r in rels):
            supported += 1
        if any(r.get("rel_type") == "contradicts" for r in rels):
            contradicted += 1
        if doc.get("lifecycle") in STALE_LIFECYCLES:
            stale += 1
        conf = (doc.get("epistemics") or {}).get("confidence")
        if isinstance(conf, (int, float)):
            confidences.append(float(conf))
    return {
        "as_of": as_of,
        "total": total,
        "suppressed_unauthorized": suppressed,
        "by_type": by_type,
        "supported": supported,
        "supported_rate": round(supported / total, 4) if total else None,
        "contradicted": contradicted,
        "contradicted_rate": round(contradicted / total, 4) if total else None,
        "stale": stale,
        "stale_rate": round(stale / total, 4) if total else None,
        "avg_confidence": (
            round(sum(confidences) / len(confidences), 4) if confidences else None
        ),
    }
