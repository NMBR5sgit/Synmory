"""Authority ladder and transition rules (spec 7.5).

Authority is not confidence, popularity, recency, or retrieval score.
Only an authorized human action may assign ``user_confirmed``. An agent may
observe and propose; it may not verify or promote its own content.
"""

from __future__ import annotations

from .errors import AuthorityError
from .identity import Actor

USER_CONFIRMED = "user_confirmed"
VERIFIED = "verified"
ESTABLISHED = "established"
AGENT_OBSERVED = "agent_observed"
PROPOSED = "proposed"
HYPOTHESIS = "hypothesis"
REJECTED = "rejected"
SUPERSEDED = "superseded"

LADDER = (
    USER_CONFIRMED,
    VERIFIED,
    ESTABLISHED,
    AGENT_OBSERVED,
    PROPOSED,
    HYPOTHESIS,
    REJECTED,
    SUPERSEDED,
)

# Rank is meaningful only inside the ascending evidence ladder.
RANK = {
    HYPOTHESIS: 1,
    PROPOSED: 2,
    AGENT_OBSERVED: 3,
    ESTABLISHED: 4,
    VERIFIED: 5,
    USER_CONFIRMED: 6,
}

AGENT_MAX_RANK = RANK[AGENT_OBSERVED]
HUMAN_ONLY = frozenset({ESTABLISHED, VERIFIED, USER_CONFIRMED})
TERMINAL = frozenset({REJECTED, SUPERSEDED})


def is_authority(value: str) -> bool:
    return value in LADDER


def assert_can_assign(actor: Actor, requested: str) -> None:
    """Validate that an actor may *set* a given authority value."""
    if not is_authority(requested):
        raise AuthorityError(f"unknown authority value: {requested!r}")
    if actor.kind in {"human", "system"}:
        return
    if requested in HUMAN_ONLY:
        raise AuthorityError(
            f"agents cannot assign authority {requested!r}; only an authorized "
            "human action can"
        )
    if requested in TERMINAL:
        raise AuthorityError(
            f"agents cannot assign terminal authority {requested!r}"
        )
    if RANK.get(requested, 0) > AGENT_MAX_RANK:
        raise AuthorityError(
            f"agents may assign at most 'agent_observed', not {requested!r}"
        )


def assert_can_modify(actor: Actor, current: str, requested: str | None) -> None:
    """Validate modifying an existing record.

    A user-confirmed record is never silently overwritten by an agent, even
    when the agent keeps the authority value unchanged.
    """
    if current == USER_CONFIRMED and actor.kind not in {"human", "system"}:
        raise AuthorityError(
            "user_confirmed content cannot be modified by an agent; an "
            "authorized human action is required"
        )
    if requested is not None and requested != current:
        assert_can_assign(actor, requested)
        if RANK.get(requested, 0) < RANK.get(current, 0) and actor.kind == "agent":
            raise AuthorityError(
                "agents cannot lower authority of an existing record"
            )
