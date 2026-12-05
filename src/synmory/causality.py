"""Phase 6 (P6-1, §20): causal reasoning (deterministic).

The relationship vocabulary (§7.3) includes ``caused_by`` and
``contributes_to``; §11.1 calls for causal hypothesis generation and §11.4
for evidence-grounded progression. This module is pure and deterministic:

- ``trace_causal_chain`` walks the causal edges out of a record — upstream
  (what caused this record) and downstream (what this record caused or
  contributed to) — depth-bounded and cycle-safe, keeping the edge evidence.
- ``generate_causal_hypothesis`` scores an effect against candidate causes on
  deterministic signals (explicit causal edge, shared supporting evidence,
  payload token overlap, an explicit experiment record) and maps them to the
  §7.2 evidence ladder (none/anecdotal/correlational/experimental). It never
  invents a cause without a signal; a generated hypothesis is an atomic
  ``causal_explanation`` memory with evidence_refs, not a canonical fact.
"""

from __future__ import annotations

import re
from collections import deque
from typing import Any

CAUSAL_REL_TYPES: tuple[str, ...] = ("caused_by", "contributes_to")

# §7.2 evidence ladder (payloads.EVIDENCE_LEVELS), ordered weakest first.
_LEVEL_ORDER: dict[str, int] = {
    "none": 0,
    "anecdotal": 1,
    "correlational": 2,
    "experimental": 3,
}

_STOP = frozenset(
    """
    the and that this with from into over under after before when while then
    than there here have has had will would can could should about between
    during without within where which whose what how why who not but because
    since until although though each every some such only own same so too very
    just also now one two three
    """.split()
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _significant_tokens(text: str) -> frozenset[str]:
    return frozenset(
        t for t in _TOKEN_RE.findall(text.lower()) if len(t) >= 4 and t not in _STOP
    )


def _payload_text(doc: dict[str, Any]) -> str:
    payload = doc.get("payload") or {}
    return " ".join(
        str(v) for v in payload.values() if isinstance(v, str)
    ) or str(doc.get("id", ""))


def _causal_edges(store: Any, record_id: str) -> list[dict[str, Any]]:
    return [
        r
        for r in store.relations_for(record_id, limit=200)
        if r.get("rel_type") in CAUSAL_REL_TYPES
    ]


def _next_nodes(
    store: Any, node: str, direction: str
) -> list[tuple[str, dict[str, Any]]]:
    """One hop: the nodes reached from ``node`` in ``direction`` with the
    edge that connects them (evidence)."""
    out: list[tuple[str, dict[str, Any]]] = []
    for e in _causal_edges(store, node):
        rel = e["rel_type"]
        if direction == "upstream":
            if rel == "caused_by" and e["from_id"] == node:
                out.append((e["to_id"], e))
            elif rel == "contributes_to" and e["to_id"] == node:
                out.append((e["from_id"], e))
        else:  # downstream
            if rel == "caused_by" and e["to_id"] == node:
                out.append((e["from_id"], e))
            elif rel == "contributes_to" and e["from_id"] == node:
                out.append((e["to_id"], e))
    return out


def _edge_summary(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "from_id": e["from_id"],
        "to_id": e["to_id"],
        "rel_type": e["rel_type"],
        "confidence": e.get("confidence"),
        "created_by": e.get("created_by"),
    }


def trace_causal_chain(
    store: Any,
    record_id: str,
    *,
    direction: str = "upstream",
    max_depth: int = 3,
    max_nodes: int = 50,
) -> dict[str, Any]:
    """Walk causal edges from ``record_id``.

    ``direction`` is ``upstream`` (follow the causes of a node) or
    ``downstream`` (follow what the node caused/contributed to). The walk is
    depth-bounded (``max_depth`` hops), cycle-safe (a node is visited once),
    and branch-bounded (``max_nodes`` distinct nodes; ``truncated`` reports a
    cut). Every traversed edge keeps its evidence (relation record id,
    rel_type, confidence, creator).
    """
    if direction not in ("upstream", "downstream"):
        raise ValueError("direction must be 'upstream' or 'downstream'")
    anchor = store.get_record(record_id)
    if anchor is None:
        return {
            "record_id": record_id,
            "direction": direction,
            "found": False,
            "nodes": {},
            "edges": [],
            "truncated": False,
        }
    visited = {record_id}
    queue: deque[tuple[str, int]] = deque([(record_id, 0)])
    edges: list[dict[str, Any]] = []
    truncated = False
    while queue:
        node, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for nxt, e in _next_nodes(store, node, direction):
            if nxt in visited:
                continue
            visited.add(nxt)
            if len(visited) > max_nodes:
                truncated = True
                continue
            summary = _edge_summary(e)
            summary["relation_id"] = e.get("id")
            edges.append(summary)
            queue.append((nxt, depth + 1))
    nodes: dict[str, dict[str, Any]] = {}
    for nid in sorted(visited):
        doc = store.get_record(nid) or {}
        text = _payload_text(doc)
        nodes[nid] = {
            "id": nid,
            "record_type": doc.get("record_type"),
            "namespace_id": doc.get("namespace_id"),
            "text_snippet": text[:120],
        }
    return {
        "record_id": record_id,
        "direction": direction,
        "found": True,
        "nodes": nodes,
        "edges": edges,
        "truncated": truncated,
    }


def _signals(
    store: Any, cause_id: str, effect_id: str
) -> dict[str, Any]:
    """Deterministic corroboration signals between one candidate cause and
    the effect.

    - direct: an explicit causal edge (effect caused_by cause, or cause
      contributes_to effect);
    - shared_support: a third record with supports edges to both;
    - token_overlap: payload text shares >= 2 significant tokens;
    - experimental: a record with payload.experiment truthy supports either
      endpoint.
    """
    cause_doc = store.get_record(cause_id) or {}
    effect_doc = store.get_record(effect_id) or {}
    direct = False
    supporters_of_effect: set[str] = set()
    supporters_of_cause: set[str] = set()
    for e in store.relations_for(effect_id, limit=200):
        rel = e.get("rel_type")
        if rel == "caused_by" and e["from_id"] == effect_id and e["to_id"] == cause_id:
            direct = True
        elif rel == "contributes_to" and e["from_id"] == cause_id and e["to_id"] == effect_id:
            direct = True
        elif rel == "supports" and e["to_id"] == effect_id:
            supporters_of_effect.add(e["from_id"])
    for e in store.relations_for(cause_id, limit=200):
        rel = e.get("rel_type")
        if rel == "caused_by" and e["from_id"] == effect_id and e["to_id"] == cause_id:
            direct = True
        elif rel == "contributes_to" and e["from_id"] == cause_id and e["to_id"] == effect_id:
            direct = True
        elif rel == "supports" and e["to_id"] == cause_id:
            supporters_of_cause.add(e["from_id"])
    # shared_support: a third record with supports edges to both endpoints
    shared = sorted(supporters_of_effect & supporters_of_cause)
    overlap = _significant_tokens(_payload_text(cause_doc)) & _significant_tokens(
        _payload_text(effect_doc)
    )
    # experimental: payload.experiment truthy on a record supporting either
    experimental = sorted(
        sid
        for sid in supporters_of_effect | supporters_of_cause
        if isinstance((store.get_record(sid) or {}).get("payload"), dict)
        and (store.get_record(sid) or {}).get("payload", {}).get("experiment")
    )
    return {
        "direct": direct,
        "shared_support": shared,
        "token_overlap": sorted(overlap),
        "experimental": experimental,
    }


def _level_for(signals: dict[str, Any]) -> str:
    has_direct = bool(signals.get("direct"))
    corroboration = bool(
        signals.get("shared_support") or signals.get("token_overlap")
    )
    experimental = bool(signals.get("experimental"))
    if experimental and has_direct:
        return "experimental"
    if has_direct and corroboration:
        return "correlational"
    if has_direct:
        return "anecdotal"
    if corroboration:
        return "correlational"
    return "none"


def generate_causal_hypothesis(
    core: Any,
    actor: Any,
    effect_id: str,
    candidate_cause_ids: list[str],
    *,
    explanation: str | None = None,
    confidence: float = 0.5,
) -> dict[str, Any]:
    """Score candidate causes against the effect and, when justified, retain
    one atomic ``causal_explanation`` memory (never a canonical fact).

    Returns the per-candidate signal table, the strongest evidence level,
    and — when a level above ``none`` is reached — the retained record. The
    mapping is deterministic (§7.2 evidence ladder): an explicit causal edge
    floors at anecdotal; corroboration lifts it to correlational; an explicit
    experiment record lifts it to experimental.
    """
    store = core.store
    effect_doc = store.get_record(effect_id)
    if effect_doc is None:
        return {"created": False, "reason": f"effect {effect_id} not found"}
    per_cause: dict[str, dict[str, Any]] = {}
    for cause_id in candidate_cause_ids:
        if store.get_record(cause_id) is None:
            per_cause[cause_id] = {"evidence_level": "none", "reason": "not found"}
            continue
        signals = _signals(store, cause_id, effect_id)
        per_cause[cause_id] = {
            "evidence_level": _level_for(signals),
            **signals,
        }
    best_id = None
    best_level = "none"
    for cause_id, entry in per_cause.items():
        if _LEVEL_ORDER[entry["evidence_level"]] > _LEVEL_ORDER[best_level]:
            best_level = entry["evidence_level"]
            best_id = cause_id
    if best_level == "none":
        return {
            "created": False,
            "reason": "no causal signal between effect and candidates",
            "evidence_level": "none",
            "per_cause": per_cause,
        }
    effect_text = _payload_text(effect_doc)[:80]
    cause_doc = store.get_record(best_id) or {}
    cause_text = _payload_text(cause_doc)[:80]
    payload: dict[str, Any] = {
        "cause": cause_text or best_id,
        "effect": effect_text or effect_id,
        "explanation": explanation
        or (
            f"deterministic causal hypothesis: {best_id} (evidence_level="
            f"{best_level})"
        ),
        "evidence_level": best_level,
    }
    if best_level == "correlational" or best_level == "experimental":
        others = [
            cid
            for cid, entry in per_cause.items()
            if cid != best_id and entry["evidence_level"] != "none"
        ]
        if others:
            payload["contributing_factors"] = others
    evidence_refs = [effect_id, best_id]
    entry = per_cause[best_id]
    evidence_refs.extend(entry.get("shared_support") or [])
    evidence_refs.extend(entry.get("experimental") or [])
    result = core.retain(
        actor,
        "causal_explanation",
        payload,
        confidence=confidence,
        evidence_refs=evidence_refs,
    )
    return {
        "created": True,
        "record_id": result["id"],
        "evidence_level": best_level,
        "best_cause": best_id,
        "per_cause": per_cause,
        "evidence_refs": evidence_refs,
    }
