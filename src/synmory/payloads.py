"""Versioned payload schemas for every record type (spec §7.2).

The shared envelope (§7.1) is one contract, but §7.2 forbids forcing all
memory types into one generic body. This module defines, for each of the 23
record types:

* the JSON Schema 2020-12 document governing the ``payload`` object;
* the subtypes that may accompany the record type;
* the allowed values for payload-level status/kind/verdict fields;
* the content keys a record must carry (its meaning-bearing field), expressed
  as an ``anyOf`` so that the canonical field names and the historical field
  names (``text``, ``statement``, ``title`` …) coexist without a breaking
  change;
* the migration behavior, which is uniformly additive: a minor envelope bump
  may add record types, subtypes, and optional fields, but never removes or
  retypes existing ones; unknown keys inside a payload are preserved.

Temporal semantics per type are documented in each schema's ``description``
and ride on the envelope's temporal fields (``event_time``, ``observed_at``,
``valid_from``, ``valid_until``); bitemporal query enforcement is P3-2.
"""

from __future__ import annotations

from typing import Any

from jsonschema import Draft202012Validator

from .errors import SchemaError
from .schema import SCHEMA_VERSION

_JSON_SCHEMA = "https://json-schema.org/draft/2020-12/schema"

# Fields the envelope injects or that every type may legitimately carry.
_COMMON_PROPS: dict[str, Any] = {
    "importance": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
    "note": {"type": ["string", "null"]},
    "tags": {"type": "array", "items": {"type": "string"}},
    # Phase 3 (P3-6, §11.4): the generalization ladder. Values are validated
    # by semantics.validate_generalization (a record without a stage is simply
    # not a generalization claim).
    "generalization_stage": {"type": ["string", "null"]},
    "validation_method": {"type": ["string", "null"]},
}

_STR = {"type": ["string", "null"]}
_INT = {"type": ["integer", "null"]}
_NUM = {"type": ["number", "null"], "minimum": 0, "maximum": 1}
_STR_LIST = {"type": "array", "items": {"type": "string"}}
_OBJ = {"type": ["object", "null"], "additionalProperties": True}


def _schema(
    description: str,
    *,
    content_keys: tuple[str, ...] | None = None,
    required: tuple[str, ...] = (),
    props: dict[str, Any] | None = None,
) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "$schema": _JSON_SCHEMA,
        "type": "object",
        "additionalProperties": True,
        "description": description,
        "properties": {**(props or {}), **_COMMON_PROPS},
    }
    if required:
        schema["required"] = list(required)
    if content_keys:
        schema["anyOf"] = [{"required": [key]} for key in content_keys]
    return schema


def _enum(values: tuple[str, ...], **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"type": ["string", "null"], "enum": list(values) + [None]}
    out.update(extra)
    return out


# Phase 3 (P3-2, §7.2): the evidence ladder for causal explanations. A causal
# claim is always weaker than an experimental demonstration; the level
# records how the cause/effect link was established.
EVIDENCE_LEVELS: tuple[str, ...] = (
    "none",
    "anecdotal",
    "correlational",
    "experimental",
)

# --- per-type schemas --------------------------------------------------------
#
# Order follows the 18 §6.1 families; the 16 §7.2 specialized payloads come
# first, then the seven cognitive families added in Phase 3.

PAYLOAD_SCHEMAS: dict[str, dict[str, Any]] = {
    # 1. Episodic
    "episodic": _schema(
        "An event, interaction, action, decision, experiment, discovery, "
        "failure, outcome, or sequence. Temporal semantics: the envelope's "
        "event_time is the happened-when and is expected on every episodic "
        "record (enforced by P3-2); observed_at/valid_* apply as usual.",
        content_keys=("title", "text", "statement", "summary", "content", "description"),
        props={
            "title": _STR,
            "text": _STR,
            "statement": _STR,
            "summary": _STR,
            "content": _STR,
            "description": _STR,
            "sequence": _INT,
            "duration": _STR,
            "outcome": _STR,
            "participants": _STR_LIST,
            "location": _STR,
            "conditions": _STR,
            "procedure_followed": _STR,
        },
    ),
    # 2. Semantic
    "semantic": _schema(
        "A fact, concept, definition, entity description, or established "
        "understanding. Temporal semantics: valid_from/valid_until bound when "
        "the claim is considered applicable; event_time is optional.",
        content_keys=(
            "text",
            "statement",
            "claim",
            "fact",
            "definition",
            "summary",
            "title",
        ),
        props={
            "text": _STR,
            "statement": _STR,
            "claim": _STR,
            "fact": _STR,
            "definition": _STR,
            "summary": _STR,
            "title": _STR,
            "qualifiers": _STR_LIST,
            "scope": _STR,
        },
    ),
    # 2b. Entity
    "entity": _schema(
        "A named, addressable thing (person, project, tool, place, system). "
        "Entity resolution is a Phase 4 concern; identity here is by name "
        "plus aliases.",
        content_keys=("name", "label", "text", "description"),
        props={
            "name": _STR,
            "label": _STR,
            "text": _STR,
            "description": _STR,
            "kind": _STR,
            "aliases": _STR_LIST,
            "properties": _OBJ,
            "identifiers": _STR_LIST,
        },
    ),
    # 4. Relational
    "relationship": _schema(
        "A first-class typed relationship record (the alternative to an "
        "indexed edge row). Temporal semantics: valid_from/valid_until bound "
        "when the relation holds; revision history is preserved like any "
        "record.",
        required=("to_id", "rel_type"),
        content_keys=("to_id",),
        props={
            "from_id": _STR,
            "to_id": _STR,
            "rel_type": _STR,
            "direction": _enum(("out", "in")),
            "scope": _STR,
            "text": _STR,
            "description": _STR,
        },
    ),
    # 3. Procedural
    "procedure": _schema(
        "A skill, workflow, method, strategy, recovery procedure, or "
        "execution policy. Temporal semantics: valid_from/valid_until bound "
        "when the procedure is current; a superseded revision is the "
        "correction.",
        content_keys=("name", "title", "text", "description", "steps"),
        props={
            "name": _STR,
            "title": _STR,
            "text": _STR,
            "description": _STR,
            "steps": {
                "type": "array",
                "items": {"type": ["string", "object"], "additionalProperties": True},
            },
            "prerequisites": _STR_LIST,
            "expected_results": _STR_LIST,
            "expected_result": _STR,
            "failure_modes": _STR_LIST,
            "validation": _STR,
            "policy": _STR,
            "scope": _STR,
        },
    ),
    # 5. Working
    "task_state": _schema(
        "Current task state, active goal context, open questions, and next "
        "actions. Bounded lifecycle: working memory is checkpointed, not "
        "kept forever (retention_class ephemeral is the norm). Temporal "
        "semantics: revision time is the checkpoint time.",
        content_keys=("task_id", "text", "summary", "state", "status"),
        props={
            "task_id": _STR,
            "goal_id": _STR,
            "state": _STR,
            "status": _STR,
            "text": _STR,
            "summary": _STR,
            "progress": _STR,
            "next_actions": _STR_LIST,
            "open_questions": _STR_LIST,
            "constraints": _STR_LIST,
            "context": _STR,
            "dependencies": _STR_LIST,
        },
    ),
    # 8. Predictive / observation
    "observation": _schema(
        "One observation or belief about the world, with an optional belief "
        "strength distinct from the envelope's authority and confidence.",
        content_keys=("text", "statement", "summary", "content", "belief"),
        props={
            "text": _STR,
            "statement": _STR,
            "summary": _STR,
            "content": _STR,
            "belief": _STR,
            "belief_strength": _NUM,
            "scope": _STR,
        },
    ),
    "hypothesis": _schema(
        "A prediction or hypothesis. Temporal semantics: expected_by bounds "
        "the anticipated outcome window; evaluated records carry event_time "
        "of the evaluation. A prediction is never a fact (authority ladder).",
        content_keys=("text", "statement", "summary", "prediction", "content"),
        props={
            "text": _STR,
            "statement": _STR,
            "summary": _STR,
            "prediction": _STR,
            "content": _STR,
            "rationale": _STR,
            "conditions": _STR_LIST,
            "expected_outcome": _STR,
            "expected_by": _STR,
            "status": _enum(("open", "evaluated", "abandoned")),
            "evaluation": _OBJ,
        },
    ),
    # 9. Causal
    "causal_explanation": _schema(
        "A cause, contributing factor, mechanism, effect, or counterfactual "
        "with an evidence level. Temporal semantics: event_time of the "
        "effect; valid_from/valid_until when the causal claim is considered "
        "applicable.",
        content_keys=("text", "explanation", "summary", "cause", "effect", "mechanism"),
        props={
            "text": _STR,
            "explanation": _STR,
            "summary": _STR,
            "cause": _STR,
            "contributing_factors": _STR_LIST,
            "mechanism": _STR,
            "effect": _STR,
            "counterfactual": _STR,
            "evidence_level": _enum(EVIDENCE_LEVELS),
        },
    ),
    # 13. Goal-oriented
    "goal": _schema(
        "An objective, subgoal, or commitment with progress, blockers, and "
        "next actions. Temporal semantics: due bounds the intended "
        "completion; valid_until is when the goal is considered active.",
        content_keys=("text", "statement", "objective", "summary", "commitment"),
        props={
            "text": _STR,
            "statement": _STR,
            "objective": _STR,
            "summary": _STR,
            "commitment": _STR,
            "status": _enum(
                ("active", "paused", "blocked", "completed", "abandoned")
            ),
            "subgoals": _STR_LIST,
            "constraints": _STR_LIST,
            "dependencies": _STR_LIST,
            "progress": _STR,
            "decisions": _STR_LIST,
            "blockers": _STR_LIST,
            "next_actions": _STR_LIST,
            "task_id": _STR,
            "due": _STR,
        },
    ),
    # 14. Preference/decision
    "decision": _schema(
        "A confirmed decision or authorized preference with scope and "
        "validity. Temporal semantics: valid_from/valid_until bound when the "
        "decision applies; superseded revisions are the correction path.",
        content_keys=("text", "statement", "summary", "option", "decision"),
        props={
            "text": _STR,
            "statement": _STR,
            "summary": _STR,
            "option": _enum(("accepted", "rejected", "deferred")),
            "decision": _STR,
            "alternatives": _STR_LIST,
            "rationale": _STR,
            "scope": _STR,
            "due": _STR,
        },
    ),
    # 11/7. Review/reflective (also the sync conflict record shape)
    "review": _schema(
        "A review, finding, verdict, or materialized synthesis — including "
        "the sync conflict record, which carries the two divergent payloads "
        "and a resolution state.",
        content_keys=(
            "text",
            "statement",
            "summary",
            "verdict",
            "findings",
            "resolution",
            "op_id",
        ),
        props={
            "text": _STR,
            "statement": _STR,
            "summary": _STR,
            "verdict": _enum(("approve", "revise", "reject")),
            "findings": _STR_LIST,
            "resolution": _STR,
            "op_id": _STR,
            "client_id": _STR,
            "agent_id": _STR,
            "seq": _INT,
            "patch": _OBJ,
            "payload": _OBJ,
            "reason": _STR,
            "base_payload_hash": _STR,
            "current_payload_hash": _STR,
        },
    ),
    # 6.3. Evidence
    "evidence": _schema(
        "Source/evidence layer: original excerpt, document reference, tool "
        "output, test result, or event payload. Never discarded merely "
        "because a summary exists (§6.3).",
        content_keys=(
            "source",
            "content",
            "excerpt",
            "title",
            "text",
            "reference",
            "citation",
        ),
        props={
            "source": _STR,
            "content": _STR,
            "excerpt": _STR,
            "title": _STR,
            "text": _STR,
            "reference": _STR,
            "citation": _STR,
            "kind": _enum(
                (
                    "excerpt",
                    "document_ref",
                    "tool_output",
                    "test_result",
                    "event_payload",
                )
            ),
            "spans": _STR_LIST,
            "hash": _STR,
        },
    ),
    # 6.3. Mental model / materialized view
    "mental_model": _schema(
        "A precomputed, scoped synthesis for recurring queries (mental model "
        "or materialized view). Not a canonical fact: freshness is determined "
        "from dependency revisions, never from elapsed time alone (§11.10). "
        "Carries a derivation block on the envelope (reproducibility, "
        "source_fingerprint).",
        content_keys=("summary", "text", "model", "description"),
        props={
            "summary": _STR,
            "text": _STR,
            "model": _STR,
            "description": _STR,
            "question": _STR,
            "scope": _STR,
            "freshness": _STR,
            "source_refs": _STR_LIST,
        },
    ),
    # 18. Multimodal references
    "artifact": _schema(
        "A pointer and metadata for an image, audio, video, diagram, source "
        "file, or other artifact. Binaries live in blob storage; the record "
        "is the reference (§6.1.18).",
        content_keys=("ref", "path", "uri", "reference", "text"),
        props={
            "ref": _STR,
            "path": _STR,
            "uri": _STR,
            "reference": _STR,
            "text": _STR,
            "kind": _enum(("image", "audio", "video", "diagram", "file", "other")),
            "size_bytes": _INT,
            "mime_type": _STR,
            "checksum": _STR,
        },
    ),
    # 7.2. Memory feedback/evaluation
    "feedback": _schema(
        "Retrieval/usefulness feedback about another record. Temporal "
        "semantics: event_time of the feedback event.",
        content_keys=("target_id", "signal", "score", "text", "feedback"),
        props={
            "target_id": _STR,
            "signal": _enum(
                ("useful", "not_useful", "irrelevant", "duplicate", "stale")
            ),
            "score": _NUM,
            "feedback": _STR,
            "text": _STR,
        },
    ),
    # 6. Self-model
    "self_model": _schema(
        "A demonstrated capability, limitation, tool proficiency, recurring "
        "failure mode, or confidence-calibration observation of an agent. "
        "Agent identity (creator/provenance) is separate from the model "
        "identity recorded here; new models do not inherit demonstrated "
        "capabilities (§11.8).",
        content_keys=("capability", "text", "summary", "note"),
        required=("capability",),
        props={
            "capability": _STR,
            "kind": _enum(
                ("capability", "limitation", "failure_mode", "calibration")
            ),
            "demonstrated": {"type": ["boolean", "null"]},
            "tool": _STR,
            "model": _STR,
            "model_version": _STR,
            "environment": _STR,
            "validation_sample": _INT,
            "uncertainty": _STR,
            "text": _STR,
            "summary": _STR,
        },
    ),
    # 7. Reflective
    "reflective": _schema(
        "A lesson, explanation, error analysis, generalization, or learning "
        "summary. Usually derived: carries a derivation block and cites "
        "source memories.",
        content_keys=("text", "statement", "lesson", "summary", "explanation", "note"),
        props={
            "text": _STR,
            "statement": _STR,
            "lesson": _STR,
            "summary": _STR,
            "explanation": _STR,
            "kind": _enum(
                (
                    "lesson",
                    "explanation",
                    "error_analysis",
                    "generalization",
                    "learning_summary",
                )
            ),
            "source_refs": _STR_LIST,
            "scope": _STR,
        },
    ),
    # 11. Social/collaborative
    "social": _schema(
        "Agent contributions, reviews, handoffs, ownership, independent "
        "confirmations, and collaboration history. Temporal semantics: "
        "event_time of the interaction.",
        content_keys=("text", "statement", "summary", "note", "contribution", "handoff"),
        props={
            "text": _STR,
            "statement": _STR,
            "summary": _STR,
            "contribution": _STR,
            "handoff": _STR,
            "kind": _enum(
                (
                    "contribution",
                    "handoff",
                    "ownership",
                    "confirmation",
                    "review_history",
                )
            ),
            "by": _STR,
            "counterpart": _STR,
            "independent": {"type": ["boolean", "null"]},
        },
    ),
    # 12. Environmental
    "environmental": _schema(
        "Tools, runtime versions, operating systems, dependencies, hardware, "
        "configuration, and conditions relevant to outcomes. Temporal "
        "semantics: valid_from/valid_until bound when the condition held.",
        content_keys=("text", "statement", "summary", "note", "name", "version"),
        props={
            "text": _STR,
            "statement": _STR,
            "summary": _STR,
            "name": _STR,
            "version": _STR,
            "kind": _enum(
                (
                    "tool",
                    "runtime",
                    "operating_system",
                    "dependency",
                    "hardware",
                    "configuration",
                    "condition",
                )
            ),
            "conditions": _STR,
        },
    ),
    # 15. Meta-memory
    "meta_memory": _schema(
        "What is known, unknown, weakly supported, stale, contradictory, "
        "unindexed, or not yet retrieved. kind is the classification and is "
        "always present.",
        required=("kind",),
        content_keys=("kind",),
        props={
            "kind": _enum(
                (
                    "known",
                    "unknown",
                    "weakly_supported",
                    "stale",
                    "contradictory",
                    "unindexed",
                    "not_retrieved",
                )
            ),
            "target_id": _STR,
            "text": _STR,
            "evidence_refs": _STR_LIST,
        },
    ),
    # 16. Negative knowledge
    "negative": _schema(
        "A tested failure or known non-solution with conditions, environment, "
        "attempted method, error/outcome, and evidence. status is always "
        "present and distinguishes not tested / tested and failed / failed "
        "under conditions / deprecated or superseded / unsafe or prohibited "
        "/ unknown outcome (§11.6).",
        required=("status",),
        content_keys=("status",),
        props={
            "status": _enum(
                (
                    "not_tested",
                    "tested_and_failed",
                    "failed_under_conditions",
                    "deprecated_or_superseded",
                    "unsafe_or_prohibited",
                    "unknown_outcome",
                )
            ),
            "method": _STR,
            "text": _STR,
            "conditions": _STR,
            "environment": _STR,
            "error": _STR,
            "outcome": _STR,
            "evidence_refs": _STR_LIST,
        },
    ),
    # 17. Creative/associative
    "creative": _schema(
        "Ideas, analogies, novel connections, candidate explanations, and "
        "unexplored possibilities. Hypothetical authority only; promotion "
        "requires the validation workflow.",
        content_keys=(
            "text",
            "statement",
            "summary",
            "idea",
            "analogy",
            "connection",
            "note",
        ),
        props={
            "text": _STR,
            "statement": _STR,
            "summary": _STR,
            "idea": _STR,
            "analogy": _STR,
            "connection": _STR,
            "kind": _enum(
                (
                    "idea",
                    "analogy",
                    "connection",
                    "candidate_explanation",
                    "possibility",
                )
            ),
            "source_refs": _STR_LIST,
        },
    ),
}

# --- subtypes and status values ----------------------------------------------

ALLOWED_SUBTYPES: dict[str, frozenset[str | None]] = {
    "episodic": frozenset({"event", "experience", None}),
    "semantic": frozenset({"claim", "fact", None}),
    "entity": frozenset({None}),
    "relationship": frozenset({None}),
    "procedure": frozenset({"skill", None}),
    "task_state": frozenset({"checkpoint", None}),
    "observation": frozenset({"belief", None}),
    "hypothesis": frozenset({"prediction", "hypothesis", None}),
    "causal_explanation": frozenset({"explanation", None}),
    "goal": frozenset({"commitment", None}),
    "decision": frozenset({"preference", None}),
    # Phase 4 (P4-3, §11.1): merge_proposal review records are the review
    # surface for cross-boundary entity merges (never auto-applied).
    "review": frozenset({"finding", "principle", "evaluation", "merge_proposal", None}),
    "evidence": frozenset({"source", None}),
    "mental_model": frozenset({"synthesis", None}),
    "artifact": frozenset({"reference", None}),
    "feedback": frozenset({"evaluation", None}),
    "self_model": frozenset(
        {"capability", "limitation", "failure_mode", "calibration", None}
    ),
    "reflective": frozenset(
        {"lesson", "explanation", "error_analysis", "generalization", "learning_summary", None}
    ),
    "social": frozenset({"contribution", "handoff", "ownership", "confirmation", None}),
    "environmental": frozenset(
        {"tool", "runtime", "operating_system", "dependency", "hardware", "configuration", "condition", None}
    ),
    "meta_memory": frozenset(
        {"known", "unknown", "weakly_supported", "stale", "contradictory", "unindexed", "not_retrieved", None}
    ),
    "negative": frozenset(
        {
            "not_tested",
            "tested_and_failed",
            "failed_under_conditions",
            "deprecated_or_superseded",
            "unsafe_or_prohibited",
            "unknown_outcome",
            None,
        }
    ),
    "creative": frozenset(
        {"idea", "analogy", "connection", "candidate_explanation", "possibility", None}
    ),
}

STATUS_VALUES: dict[str, tuple[str, ...]] = {
    "goal": ("active", "paused", "blocked", "completed", "abandoned"),
    "hypothesis": ("open", "evaluated", "abandoned"),
    "decision": ("accepted", "rejected", "deferred"),
    "review": ("approve", "revise", "reject"),
    "feedback": ("useful", "not_useful", "irrelevant", "duplicate", "stale"),
    "negative": (
        "not_tested",
        "tested_and_failed",
        "failed_under_conditions",
        "deprecated_or_superseded",
        "unsafe_or_prohibited",
        "unknown_outcome",
    ),
    "meta_memory": (
        "known",
        "unknown",
        "weakly_supported",
        "stale",
        "contradictory",
        "unindexed",
        "not_retrieved",
    ),
    "self_model": ("capability", "limitation", "failure_mode", "calibration"),
    "reflective": (
        "lesson",
        "explanation",
        "error_analysis",
        "generalization",
        "learning_summary",
    ),
    "social": ("contribution", "handoff", "ownership", "confirmation", "review_history"),
    "environmental": (
        "tool",
        "runtime",
        "operating_system",
        "dependency",
        "hardware",
        "configuration",
        "condition",
    ),
    "creative": (
        "idea",
        "analogy",
        "connection",
        "candidate_explanation",
        "possibility",
    ),
}

# The seven record types added by Phase 3 for the cognitive §6.1 families
# that had no dedicated type before. Records of these types declare
# synmory.cognitive.families in required_features so older consumers
# quarantine instead of misinterpret.
COGNITIVE_RECORD_TYPES = frozenset(
    {
        "self_model",
        "reflective",
        "social",
        "environmental",
        "meta_memory",
        "negative",
        "creative",
    }
)

# --- validation ---------------------------------------------------------------


def content_keys(record_type: str) -> tuple[str, ...]:
    """The content keys a payload of this type must carry at least one of."""
    schema = PAYLOAD_SCHEMAS.get(record_type)
    if schema is None:
        return ()
    any_of = schema.get("anyOf") or []
    return tuple(
        clause["required"][0] for clause in any_of if "required" in clause
    )


def validate_payload(
    record_type: str, subtype: str | None, payload: dict[str, Any]
) -> None:
    """Validate one payload against its type's schema. Raises SchemaError."""
    if record_type not in PAYLOAD_SCHEMAS:
        raise SchemaError(f"unknown record_type {record_type!r}")
    if not isinstance(payload, dict):
        raise SchemaError("payload must be a JSON object")

    allowed = ALLOWED_SUBTYPES.get(record_type, frozenset({None}))
    if subtype is not None and subtype not in allowed:
        raise SchemaError(
            f"record type {record_type!r} does not allow subtype {subtype!r}; "
            f"allowed: {sorted(name for name in allowed if name is not None)}",
            record_type=record_type,
            subtype=subtype,
        )

    keys = content_keys(record_type)
    if keys and not any(key in payload for key in keys):
        raise SchemaError(
            f"payload for record type {record_type!r} carries no content; "
            f"expected one of: {', '.join(keys)}",
            record_type=record_type,
            accepted_content_keys=list(keys),
        )

    errors = sorted(
        Draft202012Validator(PAYLOAD_SCHEMAS[record_type]).iter_errors(payload),
        key=lambda err: list(err.absolute_path),
    )
    if errors:
        first = errors[0]
        location = ".".join(str(part) for part in first.absolute_path) or "<payload>"
        raise SchemaError(
            f"payload invalid for record type {record_type!r} at {location}: "
            f"{first.message}",
            record_type=record_type,
            path=location,
        )


# --- export -------------------------------------------------------------------


def payload_schema_doc(record_type: str) -> dict[str, Any]:
    """The published interchange document for one payload schema."""
    doc = dict(PAYLOAD_SCHEMAS[record_type])
    doc["$id"] = (
        f"https://schemas.synmory.dev/synmory/payload/{record_type}/"
        f"{SCHEMA_VERSION}.json"
    )
    return doc


def all_payload_schema_docs() -> dict[str, dict[str, Any]]:
    return {name: payload_schema_doc(name) for name in sorted(PAYLOAD_SCHEMAS)}
