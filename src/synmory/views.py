"""Phase 6 (P6-6, §20): richer materialized mental models (deterministic).

§11.10: "Support precomputed answers to recurring questions ... They are
derived caches with scope, source links, freshness, and invalidation rules —
not canonical facts. ... Source changes trigger transitive stale marking and
re-derivation; freshness is determined from dependency revisions, not merely
from elapsed time."

Phase 3 already shipped ``MemoryCore.synthesize_view`` (a single-section
view with the full derivation contract). P6-6 adds:

- ``synthesize_sections_view`` — a multi-section view: each section carries
  its own scope, summary, input citations, and a **per-section source
  fingerprint** (dependency version set per §11.3), so one section can go
  stale while the rest stay fresh;
- ``view_freshness_report`` — a read-only staleness + re-derivation report:
  recomputes each section's fingerprint from current source revisions and
  reports which sections are fresh, which are stale, and which inputs
  changed (exact, from the per-input versions stored at commit time).
  Freshness comes from dependency revisions, never elapsed time.

Both build on the existing derivation machinery (acyclic DAG, canonical
evidence root, transitive stale marking), so the invalidation rules stay
exactly what §11.10 requires.
"""

from __future__ import annotations

from typing import Any

from .derivation import record_inputs

__all__ = ["synthesize_sections_view", "view_freshness_report"]

_PIPELINE_VERSION = "mental-model/2"


def _section_inputs(section: dict[str, Any]) -> list[str]:
    raw = section.get("inputs") or section.get("input_refs") or []
    if isinstance(raw, str):
        raw = [p.strip() for p in raw.split(",") if p.strip()]
    return [str(ref) for ref in raw]


def _input_part(store: Any, ref: str) -> tuple[str, str | None, int | None]:
    """Current dependency part for a reference (§11.3)."""
    row = store.get_record_row(ref)
    if row is None:
        return (ref, None, None)
    current = store.get_record(store.current_id(ref) or ref)
    if current is None:
        return (ref, None, None)
    return (
        ref,
        current["integrity"]["content_hash"],
        int(current["revision"]["number"]),
    )


def synthesize_sections_view(
    core: Any,
    actor: Any,
    question: str,
    sections: list[dict[str, Any]],
    *,
    namespace_id: str = "shared",
    scope: str | None = None,
    model: str | None = None,
    pipeline_version: str = _PIPELINE_VERSION,
    authority: str | None = None,
    confidence: float = 0.5,
    event_time: str | None = None,
    observed_at: str | None = None,
) -> dict[str, Any]:
    """§11.10: precompute a multi-section synthesis over cited evidence.

    ``sections`` is a list of ``{"title", "summary", "inputs", ...}`` dicts;
    each section gets its own source fingerprint and per-input version
    snapshot at commit time, so sections can go stale independently. The
    view is a derived cache: it carries the full derivation contract
    (input citations, acyclic DAG, canonical evidence root) over the union
    of all sections' inputs.
    """
    if not sections:
        raise ValueError("at least one section is required")
    prepared: list[dict[str, Any]] = []
    all_inputs: list[str] = []
    for idx, section in enumerate(sections):
        inputs = _section_inputs(section)
        if not inputs:
            raise ValueError(
                f"section {idx} ({section.get('title', '<untitled>')}) "
                "has no input citations"
            )
        parts = {ref: _input_part(core.store, ref) for ref in inputs}
        fingerprint = core.compute_fingerprint(inputs)
        all_inputs.extend(inputs)
        entry = {
            "title": str(section.get("title") or f"section {idx + 1}"),
            "summary": str(section.get("summary") or ""),
            "fingerprint": fingerprint,
            "input_refs": inputs,
            # Per-input version snapshot: ref -> [content_hash, revision]
            # (None when unresolvable at commit time). Makes the
            # re-derivation report exact instead of a whole-section guess.
            "input_versions": {
                ref: [part[1], part[2]] for ref, part in parts.items()
            },
        }
        if section.get("question"):
            entry["question"] = str(section["question"])
        if section.get("scope"):
            entry["scope"] = str(section["scope"])
        prepared.append(entry)

    payload: dict[str, Any] = {
        "question": question,
        "summary": question,  # content key; sections carry the substance
        "sections": prepared,
        "freshness": "derived",
    }
    if scope is not None:
        payload["scope"] = scope
    if model is not None:
        payload["model"] = model

    return core.retain(
        actor,
        "mental_model",
        payload,
        namespace_id=namespace_id,
        derivation={
            "reproducibility": "best_effort",
            "input_refs": sorted(set(all_inputs)),
            "pipeline_version": pipeline_version,
        },
        authority=authority,
        confidence=confidence,
        event_time=event_time,
        observed_at=observed_at,
    )


def view_freshness_report(core: Any, record_id: str) -> dict[str, Any]:
    """§11.10: staleness + re-derivation report for a mental-model view.

    Recomputes each section's source fingerprint from current dependency
    revisions and compares it to the stored one. A section is fresh iff its
    fingerprint matches; per-input changes are reported exactly from the
    commit-time version snapshot. Unresolvable inputs are listed but do not
    by themselves make a section stale when they were already unresolvable
    at commit time (same (ref, None, None) part as the stored fingerprint).

    Legacy single-section views (no ``payload.sections``) are treated as one
    implicit section over their derivation inputs; their per-input versions
    were not stored, so a stale legacy view lists all inputs as
    potentially-changed.
    """
    current_id = core.store.current_id(record_id) or record_id
    doc = core.store.get_record(current_id)
    if doc is None:
        return {"record_id": record_id, "found": False}
    if doc["record_type"] != "mental_model":
        return {
            "record_id": record_id,
            "found": True,
            "ok": False,
            "error": f"record is {doc['record_type']}, not mental_model",
        }

    derivation = doc.get("derivation") or {}
    stored_view_fp = derivation.get("source_fingerprint")
    sections_payload = (doc.get("payload") or {}).get("sections")

    section_reports: list[dict[str, Any]] = []
    if sections_payload:
        for entry in sections_payload:
            inputs = entry.get("input_refs") or []
            current_fp = core.compute_fingerprint(inputs)
            stored_versions = entry.get("input_versions") or {}
            changed: list[str] = []
            unresolvable: list[str] = []
            for ref in inputs:
                part = _input_part(core.store, ref)
                if part[1] is None:
                    unresolvable.append(ref)
                stored = stored_versions.get(ref)
                if stored is None:
                    changed.append(ref)
                    continue
                if part[1] != stored[0] or part[2] != stored[1]:
                    changed.append(ref)
            section_reports.append(
                {
                    "title": entry.get("title"),
                    "stored_fingerprint": entry.get("fingerprint"),
                    "current_fingerprint": current_fp,
                    "fresh": current_fp == entry.get("fingerprint"),
                    "input_count": len(inputs),
                    "unresolvable_inputs": unresolvable,
                    "changed_inputs": changed,
                }
            )
    else:
        # Legacy view: one implicit section over the derivation inputs.
        inputs = record_inputs(doc)
        current_fp = core.compute_fingerprint(inputs)
        fresh = current_fp == stored_view_fp
        section_reports.append(
            {
                "title": "view",
                "stored_fingerprint": stored_view_fp,
                "current_fingerprint": current_fp,
                "fresh": fresh,
                "input_count": len(inputs),
                "unresolvable_inputs": [
                    ref for ref in inputs if _input_part(core.store, ref)[1] is None
                ],
                "changed_inputs": [] if fresh else list(inputs),
                "best_effort_changes": not fresh,
            }
        )

    stale = [s["title"] for s in section_reports if not s["fresh"]]
    return {
        "record_id": record_id,
        "found": True,
        "ok": True,
        "current_id": current_id,
        "revision": int(doc["revision"]["number"]),
        "lifecycle": doc.get("lifecycle"),
        "sections": section_reports,
        "section_count": len(section_reports),
        "fresh": not stale,
        "stale_sections": stale,
        "rederivation_needed": stale,
    }
