"""Derivation DAG, immutability, and freshness rules (§6.3, §11.3).

Phase 3 (P3-3): evidence-grounded consolidation.

A *derived record* is any record that carries a ``derivation`` block on the
envelope: reproducibility, pipeline/model versions, input references, and a
source fingerprint. Records of the derived *layers* (observations,
abstractions, procedures, mental models, materialized views — §11.3)
normally carry the block; a hand-written record of those types without it is
an atomic memory, not a derived record.

Rules implemented here and enforced from ``core.MemoryCore``:

* **immutability** — a committed derived record is corrected by a new
  revision that links ``derived_from`` to the prior derived revision and to
  the canonical evidence; the derivation block itself is preserved;
* **acyclic derivation DAG** — dependency edges (``derived_from`` always;
  ``supports`` / ``generalizes`` / ``specializes`` when used as derivation
  dependencies) must not form a cycle. Ordinary semantic cycles are allowed;
* **canonical evidence root** — a derived record must retain a traceable
  path to at least one canonical (non-derived) evidence record. A chain of
  derived summaries with no canonical root is rejected;
* **source fingerprint** — the ``source_fingerprint`` is computed over the
  inputs' content hashes and revision numbers at commit time;
* **transitive stale marking** — when a source revision is superseded,
  deleted, or materially changed, every derived record depending on it,
  directly or transitively, is marked stale and queued for re-derivation.
"""

from __future__ import annotations

from typing import Any

from .canonical import canonical_json, sha256_hex

# §6.3 layers: source/evidence → atomic memory → consolidated observation →
# abstraction/principle → procedure/skill → mental model/materialized view.
# The record types that normally sit in the derived layers. A record of one
# of these types WITHOUT a derivation block is still an atomic memory.
DERIVED_LAYER_TYPES = frozenset(
    {
        "observation",
        "mental_model",
        "procedure",
        "reflective",
        "causal_explanation",
    }
)

# §11.3: reproducibility values for derived records.
REPRODUCIBILITY_VALUES = ("exact", "best_effort", "lost")

# rel_type that always establishes a derivation dependency (from → to).
DERIVED_FROM = "derived_from"

# rel_types that establish a derivation dependency only when the source
# record actually uses the target as an input (derivation.input_refs).
# "This rule does not prohibit legitimate cycles in ordinary semantic
# relationships that are not derivation dependencies." (§11.3)
CONDITIONAL_DEPENDENCY_TYPES = frozenset({"supports", "generalizes", "specializes"})


def is_derived(doc: dict[str, Any]) -> bool:
    """A record is derived iff it carries a derivation block on the envelope."""
    return doc.get("derivation") is not None


def record_inputs(doc: dict[str, Any]) -> list[str]:
    """Every input reference of a record: ``derivation.input_refs`` plus the
    targets of inline ``derived_from`` relationships."""
    inputs: list[str] = []
    derivation = doc.get("derivation") or {}
    inputs.extend(str(ref) for ref in (derivation.get("input_refs") or []))
    for rel in doc.get("relationships") or []:
        if rel.get("rel_type") == DERIVED_FROM:
            target = rel.get("target_id")
            if target:
                inputs.append(str(target))
    return inputs


def compute_source_fingerprint(
    parts: list[tuple[str, str | None, int | None]],
) -> str:
    """Dependency version set fingerprint (§11.3).

    ``parts`` holds one tuple per input: ``(reference, content hash,
    revision number)``. Unresolvable inputs (external document references,
    deleted records) contribute ``None`` values, so the fingerprint changes
    when a source is re-stored after deletion.
    """
    ordered = sorted(
        parts, key=lambda part: (part[0], part[1] or "", part[2] or 0)
    )
    return sha256_hex(canonical_json(ordered))


def find_cycle(adjacency: dict[str, set[str]]) -> list[str] | None:
    """Return one cycle in the directed graph, or ``None`` when acyclic."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {node: WHITE for node in adjacency}
    stack: list[str] = []

    for start in sorted(adjacency):
        if color[start] != WHITE:
            continue
        color[start] = GRAY
        stack.append(start)
        frames = [(start, iter(sorted(adjacency.get(start, ()))))]
        while frames:
            node, neighbours = frames[-1]
            descended = False
            for nxt in neighbours:
                state = color.get(nxt, WHITE)
                if state == GRAY:
                    return stack[stack.index(nxt):] + [nxt]
                if state == WHITE:
                    color[nxt] = GRAY
                    stack.append(nxt)
                    frames.append((nxt, iter(sorted(adjacency.get(nxt, ())))))
                    descended = True
                    break
            if not descended:
                color[node] = BLACK
                stack.pop()
                frames.pop()
    return None
