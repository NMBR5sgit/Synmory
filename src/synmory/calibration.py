"""Phase 6 (P6-4, §20): capability calibration (deterministic).

§11.7 requires tracking prediction calibration by agent/model/task class
"where sufficient evidence exists"; §11.8 requires separating agent identity
from model identity and states: "New models do not automatically inherit
demonstrated capabilities from prior models."

This module unifies the two existing primitives into one capability summary
for a single actor:

- ``MemoryCore.self_model_summary`` — demonstrated capabilities, limitations,
  failure modes, and calibration observations with model attribution;
- ``MemoryCore.calibration_report`` — Brier score by agent/model/task class,
  over evaluated predictions only (a group exists only where evidence exists).

The unified view enforces the model/version boundary at the summary level:
when a ``model`` is requested, capabilities demonstrated under any other model
are excluded and listed (never silently inherited), and capabilities without
model attribution are reported separately (never inherited either).
"""

from __future__ import annotations

from typing import Any

from .canonical import now_iso

KINDS = ("capability", "limitation", "failure_mode", "calibration")

__all__ = ["KINDS", "capability_summary"]


def _split_group_key(key: str) -> dict[str, str]:
    # "agent=X|model=Y|task_class=Z" — parts are split on the first '=' so
    # values may contain '='.
    return dict(part.split("=", 1) for part in key.split("|"))


def capability_summary(
    core: Any, actor_id: str, *, model: str | None = None
) -> dict[str, Any]:
    """§11.7 + §11.8: unified capability and calibration summary.

    ``model=None`` reports everything the actor has demonstrated across all
    models; ``model=<m>`` reports only what was demonstrated under <m>, with
    the rest explicitly excluded by the model/version boundary.
    """
    full = core.self_model_summary(actor_id)
    if model is None:
        scoped = full
    else:
        scoped = core.self_model_summary(actor_id, model=model)

    capabilities = scoped["capabilities"]
    by_kind = {kind: 0 for kind in KINDS}
    for cap in capabilities:
        kind = cap.get("kind") or "capability"
        by_kind[kind] = by_kind.get(kind, 0) + 1

    models_seen = sorted(
        {c["model"] for c in full["capabilities"] if c["model"] is not None}
    )
    unattributed = [c["id"] for c in full["capabilities"] if c["model"] is None]
    excluded = (
        [
            c
            for c in full["capabilities"]
            if c["model"] is not None and c["model"] != model
        ]
        if model is not None
        else []
    )

    # §11.7: calibration groups where evidence exists, scoped to this actor
    # (and the requested model when given).
    cal = core.calibration_report()
    groups: dict[str, dict[str, Any]] = {}
    for key, group in cal["groups"].items():
        parts = _split_group_key(key)
        if parts.get("agent") != actor_id:
            continue
        if model is not None and parts.get("model") != model:
            continue
        groups[key] = group

    if model is None:
        boundary_reason = (
            "no model filter: all demonstrated capabilities are shown; "
            "models seen: " + (", ".join(models_seen) if models_seen else "none")
        )
    else:
        boundary_reason = (
            f"only capabilities demonstrated under model={model} are included; "
            f"{len(excluded)} record(s) demonstrated under other models are "
            "excluded and never inherited; "
            f"{len(unattributed)} record(s) without model attribution are "
            "reported separately and never inherited either (§11.8)"
        )

    return {
        "actor_id": actor_id,
        "model": model,
        "generated_at": now_iso(),
        "self_model": {
            "capabilities": capabilities,
            "by_kind": by_kind,
            "unattributed": unattributed,
            "models_seen": models_seen,
        },
        "model_boundary": {
            "inherited_from_prior_models": False,
            "excluded_capabilities": [c["id"] for c in excluded],
            "unattributed": unattributed if model is not None else [],
            "reason": boundary_reason,
        },
        "calibration": {
            "groups": groups,
            "group_count": len(groups),
            "calibrated_groups": sum(
                1 for g in groups.values() if g.get("calibrated")
            ),
        },
    }
