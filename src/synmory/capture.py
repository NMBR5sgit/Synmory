"""Automatic capture pipeline: the policy deciding what gets retained (CM-17).

``core.retain`` is explicit: whatever an agent passes is stored. The capture
pipeline sits in front of retain and applies a selection policy so an
automatic capture loop cannot over-capture the store:

* **dedupe** — the same content identity (record type + payload + namespace)
  captured again is reported as a duplicate and not written again;
* **importance** — captures below the policy threshold are dropped;
* **rate limit** — at most ``max_captures_per_hour`` accepts per actor per
  rolling hour window.

The pipeline is a selector, not an author: skipped captures write nothing to
the canonical store and append no events. Every decision is returned with a
machine-readable ``decision`` and a human-readable ``reason``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .canonical import iso_after, payload_hash
from .core import MemoryCore
from .errors import SchemaError
from .identity import Actor

DEFAULT_NAMESPACE = "shared"

DECISION_CAPTURE = "capture"
DECISION_DEDUPLICATED = "deduplicated"
DECISION_BELOW_IMPORTANCE = "below_importance"
DECISION_RATE_LIMITED = "rate_limited"


@dataclass(frozen=True)
class CapturePolicy:
    """Tunable capture selection rules.

    Defaults err toward keeping memory (a missed capture is recoverable by
    re-capturing explicitly; a silently dropped one is not) but against
    spamming the store: dedupe on, a low importance floor, and a generous
    per-hour rate ceiling.
    """

    min_importance: float = 0.25
    default_importance: float = 0.5
    max_captures_per_hour: int = 60
    dedupe: bool = True

    def __post_init__(self) -> None:
        if not 0.0 <= self.min_importance <= 1.0:
            raise SchemaError("min_importance must be within [0, 1]")
        if not 0.0 <= self.default_importance <= 1.0:
            raise SchemaError("default_importance must be within [0, 1]")
        if self.max_captures_per_hour < 1:
            raise SchemaError("max_captures_per_hour must be at least 1")


class CapturePipeline:
    """Policy gate in front of ``MemoryCore.retain`` for automatic capture."""

    def __init__(self, core: MemoryCore, policy: CapturePolicy | None = None) -> None:
        self.core = core
        self.policy = policy or CapturePolicy()

    def capture(
        self,
        actor: Actor,
        record_type: str,
        payload: dict[str, Any],
        *,
        namespace_id: str = DEFAULT_NAMESPACE,
        importance: float | None = None,
        **retain_kwargs: Any,
    ) -> dict[str, Any]:
        """Evaluate one capture candidate and, if accepted, retain it.

        ``importance=None`` falls back to the policy default so an automatic
        caller can omit it; an explicit out-of-range importance is an error,
        never a silent drop.
        """
        policy = self.policy
        resolved_importance = (
            policy.default_importance
            if importance is None
            else float(importance)
        )
        if not 0.0 <= resolved_importance <= 1.0:
            raise SchemaError("importance must be within [0, 1]")

        body = dict(payload)
        body["importance"] = resolved_importance
        digest = payload_hash(record_type, body, namespace_id)

        if policy.dedupe:
            existing = self.core.store.find_duplicate(digest, namespace_id)
            if existing is not None:
                return self._skip(
                    DECISION_DEDUPLICATED,
                    f"identical capture already stored as {existing['id']}",
                    existing_id=existing["id"],
                )

        if resolved_importance < policy.min_importance:
            return self._skip(
                DECISION_BELOW_IMPORTANCE,
                f"importance {resolved_importance} is below the policy "
                f"threshold {policy.min_importance}",
            )

        accepted_recent = self._accepted_recent(actor)
        if accepted_recent >= policy.max_captures_per_hour:
            return self._skip(
                DECISION_RATE_LIMITED,
                f"actor {actor.id!r} already captured {accepted_recent} records "
                f"in the last hour (limit {policy.max_captures_per_hour})",
            )

        result = self.core.retain(
            actor,
            record_type,
            body,
            namespace_id=namespace_id,
            **retain_kwargs,
        )
        return {
            "status": "captured",
            "decision": DECISION_CAPTURE,
            "reason": "accepted",
            "id": result["id"],
            "event_id": result["event_id"],
            "record": result["record"],
            "telemetry": result["telemetry"],
        }

    # --- internals --------------------------------------------------------

    def _accepted_recent(self, actor: Actor) -> int:
        window_start = iso_after(-3600.0)
        return self.core.store.telemetry_since(
            "memory_retain", actor.id, window_start
        )

    @staticmethod
    def _skip(
        decision: str, reason: str, *, existing_id: str | None = None
    ) -> dict[str, Any]:
        return {
            "status": "skipped",
            "decision": decision,
            "reason": reason,
            "existing_id": existing_id,
            "id": None,
            "event_id": None,
            "record": None,
            "telemetry": None,
        }
