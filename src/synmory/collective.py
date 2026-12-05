"""Phase 6 (P6-7, §20): advanced collective learning (deterministic).

§11.5: "The system may detect that multiple agents independently
encountered a common problem or discovered a similar procedure. It should
compare context, tools, model versions, environments, and outcome evidence
before proposing a generalized lesson. Independence must not be assumed
when agents used the same source or copied one another."

This module adds the *detection* and *proposal* layer on top of the
consolidation machinery built in P4-5:

- ``detect_common_problems`` — scans active records across namespaces for
  cross-agent clusters: identical content (copied or shared source) and
  similar content (Jaccard overlap, the same deterministic tokenization the
  consolidation engine uses). Every cluster is assessed against the §11.5
  independence rule: identical content, a shared explicit provenance
  source, or an existing relation edge means the observations are NOT
  independent. Each cluster reports the §11.5 comparison surface
  (models, frameworks, namespaces, outcome evidence per agent).
- ``propose_generalized_lesson`` — retains a **review record** carrying a
  generalized lesson over cited evidence from at least two distinct
  agents. A proposal is never a fact and never auto-applied: it is stored
  with PROPOSED authority, full evidence provenance, the independence
  verdict, and the comparison surface. Applying it requires a verdict and
  a separate, content-bearing action.

Detection is read-only; the proposal writes exactly one review record.
"""

from __future__ import annotations

from typing import Any

from .authority import PROPOSED
from .canonical import canonical_json, sha256_hex
from .core import (
    MemoryCore,
    _agent_id_of,
    _consolidation_tokens,
    _jaccard,
)
from .errors import NotFound, SchemaError

__all__ = [
    "detect_common_problems",
    "propose_generalized_lesson",
]

_OVERLAP_THRESHOLD = 0.5


def _content_key(doc: dict[str, Any]) -> str:
    """Namespace-agnostic capture identity: same type + payload = same
    content, whatever namespace it was recorded in."""
    return sha256_hex(
        canonical_json(
            {"record_type": doc.get("record_type"), "payload": doc.get("payload")}
        )
    )


def _relation_pairs(store: Any) -> set[frozenset[str]]:
    pairs: set[frozenset[str]] = set()
    for row in store.iter_relation_rows():
        if row["from_id"] != row["to_id"]:
            pairs.add(frozenset((row["from_id"], row["to_id"])))
    return pairs


def _independence_of(
    docs: list[dict[str, Any]],
    content_keys: dict[str, str],
    linked_pairs: set[frozenset[str]],
) -> dict[str, Any]:
    """§11.5 independence verdict for one cluster: a pair of agents' records
    are NOT independent witnesses when (1) their content is identical
    (copied one another or same source), (2) they share the same explicit
    provenance source, or (3) a relation edge already links them."""
    agents = sorted({_agent_id_of(d) for d in docs})
    reasons: set[str] = set()
    independent = True
    for i in range(len(agents)):
        for j in range(i + 1, len(agents)):
            docs_a = [d for d in docs if _agent_id_of(d) == agents[i]]
            docs_b = [d for d in docs if _agent_id_of(d) == agents[j]]
            for a in docs_a:
                for b in docs_b:
                    src_a = (a.get("provenance") or {}).get("source")
                    src_b = (b.get("provenance") or {}).get("source")
                    if (
                        content_keys[a["id"]] == content_keys[b["id"]]
                        or (src_a and src_a == src_b)
                        or frozenset((a["id"], b["id"])) in linked_pairs
                    ):
                        independent = False
    if not independent:
        # First-pass reason: which rule fired somewhere in the cluster.
        for d in docs:
            src = (d.get("provenance") or {}).get("source")
            if src:
                reasons.add("shared_source")
        if any(
            frozenset((docs[k]["id"], docs[m]["id"])) in linked_pairs
            for k in range(len(docs))
            for m in range(k + 1, len(docs))
        ):
            reasons.add("linked_by_relation")
        keys = {content_keys[d["id"]] for d in docs}
        if len(keys) < len(docs):
            reasons.add("identical_content")
    return {"independent": independent, "reasons": sorted(reasons)}


def _cluster_profiles(docs: list[dict[str, Any]]) -> dict[str, Any]:
    agents = sorted({_agent_id_of(d) for d in docs})
    return {
        agent: MemoryCore._agent_profile(agent, docs) for agent in agents
    }


def detect_common_problems(
    core: Any,
    *,
    min_agents: int = 2,
    overlap_threshold: float = _OVERLAP_THRESHOLD,
    limit: int = 50,
) -> dict[str, Any]:
    """§11.5: cross-agent common-problem / similar-procedure detection.

    Read-only: clusters active records across namespaces by identical
    content or deterministic Jaccard overlap, then applies the §11.5
    independence rule and the §11.5 comparison surface per agent.
    """
    docs: list[dict[str, Any]] = []
    for doc in core.store.iter_live_docs():
        if doc.get("lifecycle") == "active":
            docs.append(doc)

    content_keys = {d["id"]: _content_key(d) for d in docs}
    tokens = {d["id"]: _consolidation_tokens(d) for d in docs}
    linked = _relation_pairs(core.store)

    # Single union-find over both signals: identical content OR overlap.
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        root = x
        while parent.get(root, root) != root:
            root = parent.get(root, root)
        while parent.get(x, x) != x:
            parent[x], x = root, root
        return root

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for i in range(len(docs)):
        for j in range(i + 1, len(docs)):
            a, b = docs[i], docs[j]
            if (
                content_keys[a["id"]] == content_keys[b["id"]]
                or _jaccard(tokens[a["id"]], tokens[b["id"]]) >= overlap_threshold
            ):
                union(a["id"], b["id"])

    clusters: dict[str, list[dict[str, Any]]] = {}
    for d in docs:
        clusters.setdefault(find(d["id"]), []).append(d)

    clusters_out: list[dict[str, Any]] = []
    for members in sorted(
        clusters.values(), key=lambda m: min(x["id"] for x in m)
    ):
        agents = sorted({_agent_id_of(d) for d in members})
        if len(agents) < min_agents:
            continue
        verdict = _independence_of(members, content_keys, linked)
        keys = {content_keys[d["id"]] for d in members}
        clusters_out.append(
            {
                "cluster_id": min(d["id"] for d in members),
                "record_ids": sorted(d["id"] for d in members),
                "agents": agents,
                "agent_count": len(agents),
                "record_count": len(members),
                "basis": (
                    "identical_content"
                    if len(keys) == 1
                    else "similar_content"
                ),
                "independent": verdict["independent"],
                "independence_reasons": verdict["reasons"],
                "agent_profiles": _cluster_profiles(members),
            }
        )
        if len(clusters_out) >= limit:
            break
    return {
        "cluster_count": len(clusters_out),
        "min_agents": min_agents,
        "overlap_threshold": overlap_threshold,
        "clusters": clusters_out,
    }


def propose_generalized_lesson(
    core: Any,
    actor: Any,
    lesson_text: str,
    evidence_refs: list[str],
    *,
    conditions: list[str] | None = None,
    expected_outcome: str | None = None,
    confidence: float = 0.5,
) -> dict[str, Any]:
    """§11.5: propose a generalized lesson as a review record.

    The lesson is NEVER auto-applied: the record is a pending review with
    PROPOSED authority over cited evidence from at least two distinct
    agents. It carries the §11.5 comparison surface (per-agent models,
    frameworks, namespaces, outcome evidence) and the independence verdict
    — a lesson proposed over non-independent evidence is still proposed,
    but the record says so explicitly.
    """
    docs: list[dict[str, Any]] = []
    for ref in evidence_refs:
        current_id = core.store.current_id(ref) or ref
        doc = core.store.get_record(current_id)
        if doc is None:
            raise NotFound(f"evidence record not found: {ref}")
        docs.append(doc)
    agents = sorted({_agent_id_of(d) for d in docs})
    if len(agents) < 2:
        raise SchemaError(
            "a generalized lesson requires evidence from at least two "
            f"distinct agents, got {len(agents)}: {', '.join(agents) or 'none'}"
        )
    content_keys = {d["id"]: _content_key(d) for d in docs}
    verdict = _independence_of(docs, content_keys, _relation_pairs(core.store))

    detail: dict[str, Any] = {
        "agents": agents,
        "agent_count": len(agents),
        "independent": verdict["independent"],
        "independence_reasons": verdict["reasons"],
        "comparison": _cluster_profiles(docs),
    }
    if conditions:
        detail["conditions"] = list(conditions)
    if expected_outcome is not None:
        detail["expected_outcome"] = expected_outcome

    rec = core.retain(
        actor,
        "review",
        {
            "text": lesson_text,
            "consolidation_kind": "generalized_lesson",
            "refs": [str(r) for r in evidence_refs],
            "detail": detail,
        },
        namespace_id=docs[0]["namespace_id"],
        authority=PROPOSED,
        confidence=confidence,
        evidence_refs=[str(r) for r in evidence_refs],
    )
    return {
        "created": True,
        "record_id": rec["id"],
        "status": "pending_review",
        "applied": False,
        "agents": agents,
        "independent": verdict["independent"],
        "independence_reasons": verdict["reasons"],
        "authority": PROPOSED,
    }
