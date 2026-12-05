"""Cognitive record semantics (Phase 3, P3-4).

Engine-level rules for the cognitive record types (spec §11.6–§11.9 plus
social and creative semantics):

* **Negative knowledge (§11.6)** — state-specific completeness: tested
  failures must carry the attempted method, the error/outcome, and
  evidence; failures under conditions must carry the conditions;
  unsafe/prohibited states must carry the conditions of the prohibition;
* **Predictive memory (§11.7)** — a prediction is never promoted to fact
  without validation; calibration is tracked per agent/model/task class;
* **Self-model (§11.8)** — agent identity is separated from model identity;
  demonstrated capabilities are never inherited across models;
* **Goals (§11.9)** — concurrent tasks with explicit task IDs; the recovery
  view returns only stored state and never invents progress;
* **Social memory** — contributions, reviews, handoffs, ownership, and
  independent confirmations;
* **Creative/associative** — hypothetical authority only until the
  validation workflow acts.
"""

from __future__ import annotations

from typing import Any, Sequence

from .authority import ESTABLISHED, VERIFIED, USER_CONFIRMED
from .errors import AuthorityError, SchemaError

# §11.7: the authorities that treat a prediction as fact.
PROMOTED_AUTHORITIES = frozenset({ESTABLISHED, VERIFIED, USER_CONFIRMED})

# §11.4: the non-linear evidence progression. A record may declare where it
# sits on the ladder; moving up the ladder is what needs a fit validation
# method, so the ladder is non-linear by construction (a single authoritative
# source may jump straight to validated_finding).
GENERALIZATION_STAGES = (
    "observation",
    "candidate_pattern",
    "hypothesis",
    "experiment_corroboration",
    "validated_finding",
    "reusable_principle",
)
GENERALIZATION_RANK = {stage: i for i, stage in enumerate(GENERALIZATION_STAGES)}

# §11.4: the validation methods a record may record.
VALIDATION_METHODS = frozenset(
    {
        "synthesis",
        "repeated_observation",
        "experiment",
        "corroboration",
        "authoritative_source",
    }
)

# §11.4: the validation methods that are *fit* for each target stage. The
# method must match the kind of claim being made — synthesis cannot establish
# a validated finding the way an experiment can.
STAGE_VALIDATION = {
    "candidate_pattern": frozenset(
        {"synthesis", "repeated_observation", "authoritative_source"}
    ),
    "hypothesis": frozenset({"synthesis", "authoritative_source"}),
    "experiment_corroboration": frozenset(
        {"experiment", "corroboration", "authoritative_source"}
    ),
    "validated_finding": frozenset(
        {"experiment", "corroboration", "authoritative_source"}
    ),
    "reusable_principle": frozenset({"authoritative_source", "corroboration"}),
}

# Methods that stand on empirical trial (rather than authority) and therefore
# must cite the experiment/corroboration records that back them.
EMPIRICAL_METHODS = frozenset({"experiment", "corroboration"})


def validate_generalization(
    old_payload: dict[str, Any] | None,
    new_payload: dict[str, Any],
    *,
    requested_authority: str,
    evidence_refs: Sequence[str] | None = None,
) -> None:
    """§11.4: non-linear evidence progression with validation fit to claim type.

    A record may carry ``generalization_stage`` (observation → candidate
    pattern → hypothesis → experiment/corroboration → validated finding →
    reusable principle). Moving *up* the ladder requires a
    ``validation_method`` that is fit for the target stage; the empirical
    methods must cite the backing records; an authoritative-source jump to a
    fact-level stage requires promoted authority. Downward or sideways moves
    never require validation (the ladder is non-linear by design).

    ``evidence_refs`` are the retain/revise-level (provenance) citations; the
    payload's own ``evidence_refs`` also count.
    """
    stage = new_payload.get("generalization_stage")
    if stage is None:
        return
    if stage not in GENERALIZATION_STAGES:
        raise SchemaError(
            f"unknown generalization_stage {stage!r}; must be one of "
            f"{list(GENERALIZATION_STAGES)}"
        )
    rank = GENERALIZATION_RANK[stage]
    old_rank = GENERALIZATION_RANK.get(
        (old_payload or {}).get("generalization_stage"),
        GENERALIZATION_RANK["observation"],
    )
    if rank <= old_rank:
        return  # non-linear: downward/sideways moves need no validation

    method = new_payload.get("validation_method")
    if method not in VALIDATION_METHODS:
        raise SchemaError(
            f"advancing to generalization stage {stage!r} requires a "
            f"validation_method in {sorted(VALIDATION_METHODS)}"
        )
    if method not in STAGE_VALIDATION[stage]:
        raise SchemaError(
            f"validation_method {method!r} is not fit for claim stage "
            f"{stage!r}; use one of {sorted(STAGE_VALIDATION[stage])}"
        )
    if method in EMPIRICAL_METHODS and not (
        new_payload.get("evidence_refs") or evidence_refs
    ):
        raise SchemaError(
            f"validation_method {method!r} must cite the experiment or "
            "corroboration record(s) via evidence_refs"
        )
    if (
        method == "authoritative_source"
        and rank >= GENERALIZATION_RANK["validated_finding"]
        and requested_authority not in PROMOTED_AUTHORITIES
    ):
        raise AuthorityError(
            f"an authoritative_source promotion to {stage!r} requires promoted "
            f"authority ({sorted(PROMOTED_AUTHORITIES)})"
        )

# Creative/associative records may only carry hypothetical-level authority
# before validation (the validation workflow, then authority promotion).
CREATIVE_ALLOWED_AUTHORITIES = frozenset(
    {"proposed", "hypothesis", "agent_observed"}
)

# §11.7: evaluation outcomes for calibration tracking.
OUTCOME_VALUES = ("hit", "miss", "partial")
OUTCOME_VALUE = {"hit": 1.0, "miss": 0.0, "partial": 0.5}

# §11.6: the six negative-knowledge states.
NEGATIVE_STATES = (
    "not_tested",
    "tested_and_failed",
    "failed_under_conditions",
    "deprecated_or_superseded",
    "unsafe_or_prohibited",
    "unknown_outcome",
)

_GOAL_DONE_STATES = frozenset({"completed", "abandoned"})


def _has(payload: dict[str, Any], key: str) -> bool:
    value = payload.get(key)
    return value not in (None, "", [], {})


def validate_negative_state(
    payload: dict[str, Any],
    *,
    evidence_refs: Sequence[str] | None = None,
) -> None:
    """§11.6: state-specific completeness for negative knowledge.

    A tested failure must record what was attempted, what went wrong, and
    the evidence; a failure under conditions must record the conditions; a
    deprecated/superseded state and an unsafe/prohibited state must record
    what superseded it or the conditions of the prohibition.
    """
    status = payload.get("status")
    if status not in NEGATIVE_STATES:
        return  # validate_payload already enforces the status enum
    missing: list[str] = []

    if status in ("tested_and_failed", "failed_under_conditions"):
        if not _has(payload, "method"):
            missing.append("method")
        if not (_has(payload, "error") or _has(payload, "outcome")):
            missing.append("error|outcome")
        if not (_has(payload, "evidence_refs") or evidence_refs):
            missing.append("evidence_refs")
    if status == "failed_under_conditions" and not _has(payload, "conditions"):
        missing.append("conditions")
    if status == "deprecated_or_superseded" and not (
        _has(payload, "evidence_refs") or evidence_refs
    ):
        missing.append("evidence_refs")
    if status == "unsafe_or_prohibited" and not _has(payload, "conditions"):
        missing.append("conditions")

    if missing:
        raise SchemaError(
            f"negative record with status {status!r} is missing: "
            + ", ".join(sorted(set(missing))),
            status=status,
            missing=sorted(set(missing)),
        )


def goal_status(payload: dict[str, Any]) -> str:
    """The effective status of a goal record (§11.9)."""
    status = payload.get("status")
    return status if isinstance(status, str) and status else "active"


def is_goal_done(payload: dict[str, Any]) -> bool:
    return goal_status(payload) in _GOAL_DONE_STATES
