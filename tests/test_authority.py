from __future__ import annotations

import pytest

from synmory import authority
from synmory.errors import AuthorityError
from synmory.identity import agent_actor, human_actor


@pytest.fixture()
def agent():
    return agent_actor("agent:alpha")


@pytest.fixture()
def human():
    return human_actor("human:owner")


@pytest.mark.parametrize(
    "value",
    ["user_confirmed", "verified", "established", "rejected", "superseded"],
)
def test_agents_cannot_assign_elevated_or_terminal_authority(agent, value: str) -> None:
    with pytest.raises(AuthorityError):
        authority.assert_can_assign(agent, value)


@pytest.mark.parametrize(
    "value", ["agent_observed", "proposed", "hypothesis"]
)
def test_agents_may_assign_observation_level_authority(agent, value: str) -> None:
    authority.assert_can_assign(agent, value)


def test_humans_may_assign_user_confirmed(human) -> None:
    authority.assert_can_assign(human, authority.USER_CONFIRMED)


def test_unknown_authority_is_rejected(human) -> None:
    with pytest.raises(AuthorityError):
        authority.assert_can_assign(human, "vibes")


def test_agent_cannot_modify_user_confirmed(agent) -> None:
    with pytest.raises(AuthorityError):
        authority.assert_can_modify(agent, authority.USER_CONFIRMED, None)


def test_agent_cannot_lower_authority(agent) -> None:
    with pytest.raises(AuthorityError):
        authority.assert_can_modify(agent, "agent_observed", "hypothesis")


def test_human_can_modify_user_confirmed(human) -> None:
    authority.assert_can_modify(human, authority.USER_CONFIRMED, "user_confirmed")


def test_rank_order() -> None:
    assert authority.RANK["hypothesis"] < authority.RANK["proposed"]
    assert authority.RANK["proposed"] < authority.RANK["agent_observed"]
    assert authority.RANK["agent_observed"] < authority.RANK["established"]
    assert authority.RANK["established"] < authority.RANK["verified"]
    assert authority.RANK["verified"] < authority.RANK["user_confirmed"]
