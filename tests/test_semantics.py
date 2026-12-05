"""Phase 3 (P3-4): cognitive record semantics tests.

Spec §11.6 (negative knowledge: completeness of tested failures, failures
under conditions, unsafe/prohibited states, deprecated/superseded evidence),
§11.7 (predictive memory: never promote a prediction to fact without
validation; calibration by agent/model/task class), §11.8 (self-model: agent
identity separate from model identity; no capability inheritance),
§11.9 (goals: concurrent tasks, recovery without inventing progress), plus
social confirmations and creative hypothetical authority.
"""

from __future__ import annotations

import pytest

from synmory.core import MemoryCore
from synmory.errors import AuthorityError, SchemaError
from synmory.identity import agent_actor, human_actor
from synmory.semantics import (
    CREATIVE_ALLOWED_AUTHORITIES,
    NEGATIVE_STATES,
    OUTCOME_VALUE,
    PROMOTED_AUTHORITIES,
)


@pytest.fixture()
def core(tmp_path):
    instance = MemoryCore.open(tmp_path)
    try:
        yield instance
    finally:
        instance.close()


@pytest.fixture()
def actor():
    return agent_actor("agent:p34", namespaces=frozenset({"shared"}))


@pytest.fixture()
def human():
    return human_actor("human:p34")


def _hypothesis(core, actor, *, text="it will work", **kw):
    return core.retain(
        actor, "hypothesis", {"text": text, **kw.pop("payload_extra", {})}, **kw
    )["id"]


# --- constants ---------------------------------------------------------------


def test_semantics_constants() -> None:
    assert PROMOTED_AUTHORITIES == frozenset(
        {"established", "verified", "user_confirmed"}
    )
    assert CREATIVE_ALLOWED_AUTHORITIES == frozenset(
        {"proposed", "hypothesis", "agent_observed"}
    )
    assert OUTCOME_VALUE == {"hit": 1.0, "miss": 0.0, "partial": 0.5}
    assert NEGATIVE_STATES == (
        "not_tested",
        "tested_and_failed",
        "failed_under_conditions",
        "deprecated_or_superseded",
        "unsafe_or_prohibited",
        "unknown_outcome",
    )


# --- §11.6: negative knowledge completeness ----------------------------------


def test_negative_tested_and_failed_requires_method_error_evidence(core, actor):
    for payload in (
        {"status": "tested_and_failed"},
        {"status": "tested_and_failed", "method": "grep"},
        {"status": "tested_and_failed", "method": "grep", "error": "boom"},
    ):
        with pytest.raises(SchemaError):
            core.retain(actor, "negative", payload, namespace_id="shared")


def test_negative_tested_and_failed_complete_ok(core, actor):
    doc = core.retain(
        actor,
        "negative",
        {"status": "tested_and_failed", "method": "grep", "error": "boom"},
        namespace_id="shared",
        evidence_refs=["ref://log/1"],
    )["record"]
    assert doc["payload"]["status"] == "tested_and_failed"
    assert doc["provenance"]["evidence_refs"] == ["ref://log/1"]


def test_negative_failed_under_conditions_requires_conditions(core, actor):
    with pytest.raises(SchemaError):
        core.retain(
            actor,
            "negative",
            {
                "status": "failed_under_conditions",
                "method": "retry",
                "error": "timeout",
            },
            namespace_id="shared",
            evidence_refs=["ref://2"],
        )
    result = core.retain(
        actor,
        "negative",
        {
            "status": "failed_under_conditions",
            "method": "retry",
            "error": "timeout",
            "conditions": "high load",
            "evidence_refs": ["ref://3"],
        },
        namespace_id="shared",
    )
    assert result["status"] == "stored"


def test_negative_unsafe_or_prohibited_requires_conditions(core, actor):
    with pytest.raises(SchemaError):
        core.retain(
            actor,
            "negative",
            {"status": "unsafe_or_prohibited", "text": "no"},
            namespace_id="shared",
        )
    result = core.retain(
        actor,
        "negative",
        {
            "status": "unsafe_or_prohibited",
            "text": "no",
            "conditions": "legal review",
        },
        namespace_id="shared",
    )
    assert result["status"] == "stored"


def test_negative_deprecated_or_superseded_requires_evidence(core, actor):
    with pytest.raises(SchemaError):
        core.retain(
            actor,
            "negative",
            {"status": "deprecated_or_superseded", "text": "old"},
            namespace_id="shared",
        )
    result = core.retain(
        actor,
        "negative",
        {"status": "deprecated_or_superseded", "text": "old"},
        namespace_id="shared",
        evidence_refs=["ref://new-version"],
    )
    assert result["status"] == "stored"


def test_negative_light_states_need_nothing_extra(core, actor):
    for status in ("not_tested", "unknown_outcome"):
        result = core.retain(
            actor,
            "negative",
            {"status": status, "text": "note"},
            namespace_id="shared",
        )
        assert result["status"] == "stored"


def test_negative_revise_state_change_revalidates(core, actor):
    rec_id = core.retain(
        actor,
        "negative",
        {"status": "not_tested", "text": "candidate"},
        namespace_id="shared",
    )["id"]
    # State change to a strict state must carry the strict fields.
    with pytest.raises(SchemaError):
        core.revise(
            actor,
            rec_id,
            patch={"status": "tested_and_failed", "method": "grep"},
        )
    result = core.revise(
        actor,
        rec_id,
        patch={
            "status": "tested_and_failed",
            "method": "grep",
            "error": "boom",
            "evidence_refs": ["ref://4"],
        },
    )
    assert result["record"]["payload"]["status"] == "tested_and_failed"


# --- §11.7: predictions never promoted without validation --------------------


@pytest.mark.parametrize("authority", ["established", "verified", "user_confirmed"])
def test_hypothesis_promotion_without_evidence_rejected(core, human, authority):
    with pytest.raises(AuthorityError):
        core.retain(
            human,
            "hypothesis",
            {"text": "it will work"},
            namespace_id="shared",
            authority=authority,
        )


def test_hypothesis_promotion_with_evaluation_or_evidence_ok(core, human):
    r1 = core.retain(
        human,
        "hypothesis",
        {"text": "it will work", "evaluation": {"outcome": "hit"}},
        namespace_id="shared",
        authority="established",
    )
    r2 = core.retain(
        human,
        "hypothesis",
        {"text": "it will work"},
        namespace_id="shared",
        authority="established",
        evidence_refs=["ref://validation/1"],
    )
    assert r1["status"] == "stored"
    assert r2["status"] == "stored"


def test_revise_promotion_without_validation_rejected(core, actor, human):
    rec_id = _hypothesis(core, actor)
    with pytest.raises(AuthorityError):
        core.revise(human, rec_id, authority="established")
    # An evaluation arriving via the patch counts as validation.
    result = core.revise(
        human,
        rec_id,
        authority="established",
        patch={"evaluation": {"outcome": "hit"}},
    )
    assert result["record"]["epistemics"]["authority"] == "established"
    assert result["record"]["payload"]["evaluation"]["outcome"] == "hit"


def test_revise_promotion_after_validation_state_ok(core, actor, human):
    rec_id = core.retain(
        actor,
        "hypothesis",
        {"text": "validated claim"},
        namespace_id="shared",
        validation_state="validated",
    )["id"]
    result = core.revise(human, rec_id, authority="established")
    assert result["record"]["epistemics"]["authority"] == "established"


def test_calibration_report_brier_and_groups(core) -> None:
    agent = agent_actor("agent:cal", model="m1", namespaces=frozenset({"shared"}))
    for text, confidence, outcome, cls in (
        ("p1", 0.8, "hit", "math"),
        ("p2", 0.3, "miss", "math"),
        ("p3", 0.6, "partial", "math"),
    ):
        core.retain(
            agent,
            "hypothesis",
            {"text": text, "task_class": cls, "evaluation": {"outcome": outcome}},
            namespace_id="shared",
            confidence=confidence,
        )
    report = core.calibration_report()
    key = "agent=agent:cal|model=m1|task_class=math"
    assert report["group_count"] == 1
    group = report["groups"][key]
    assert group["count"] == 3
    assert group["hits"] == 1
    assert group["misses"] == 1
    assert group["partials"] == 1
    assert group["mean_confidence"] == pytest.approx(0.566667, abs=1e-6)
    # ((0.8-1)^2 + (0.3-0)^2 + (0.6-0.5)^2) / 3 = 0.14/3
    assert group["brier_score"] == pytest.approx(0.046667, abs=1e-6)
    assert group["calibrated"] is True


def test_calibration_excludes_unevaluated_and_splits_groups(core) -> None:
    agent = agent_actor("agent:cal2", model="m1", namespaces=frozenset({"shared"}))
    _hypothesis(core, agent, text="never evaluated")  # excluded
    core.retain(
        agent,
        "hypothesis",
        {"text": "evaluated", "task_class": "math", "evaluation": {"outcome": "hit"}},
        namespace_id="shared",
        confidence=1.0,
    )
    other = agent_actor("agent:cal3", model="m2", namespaces=frozenset({"shared"}))
    core.retain(
        other,
        "hypothesis",
        {"text": "other model", "evaluation": {"outcome": "miss"}},
        namespace_id="shared",
        confidence=0.9,
    )
    report = core.calibration_report()
    assert report["group_count"] == 2
    g1 = report["groups"]["agent=agent:cal2|model=m1|task_class=math"]
    assert g1["count"] == 1
    assert g1["brier_score"] == 0.0
    g2 = report["groups"]["agent=agent:cal3|model=m2|task_class="]
    assert g2["count"] == 1
    assert g2["brier_score"] == pytest.approx(0.81, abs=1e-6)


# --- §11.8: self-model, model identity separation -----------------------------


def _capability(core, actor, *, capability, model=None, **payload_kw):
    payload = {
        "capability": capability,
        "kind": "capability",
        "demonstrated": True,
        **payload_kw,
    }
    if model is not None:
        payload["model"] = model
    return core.retain(
        actor, "self_model", payload, namespace_id="shared"
    )["id"]


def test_self_model_summary_model_filter(core, actor):
    m1 = _capability(core, actor, capability="c1", model="m1")
    m2 = _capability(core, actor, capability="c2", model="m2")
    unattr = _capability(core, actor, capability="c3")  # no model attribution

    summary = core.self_model_summary(actor.id, model="m1")
    assert [c["id"] for c in summary["capabilities"]] == [m1]
    # Unattributed records are never silently included — reported separately
    # whenever a model filter is active.
    assert summary["unattributed"] == [unattr]

    summary = core.self_model_summary(actor.id, model="m3")
    assert summary["capabilities"] == []
    assert summary["unattributed"] == [unattr]

    summary = core.self_model_summary(actor.id)
    assert {c["id"] for c in summary["capabilities"]} == {m1, m2, unattr}
    assert summary["unattributed"] == []


def test_self_model_summary_owner_isolation(core, actor):
    _capability(core, actor, capability="c1", model="m1")
    summary = core.self_model_summary("agent:other", model="m1")
    assert summary["capabilities"] == []
    assert summary["unattributed"] == []


# --- §11.9: goals and recovery without invented progress -----------------------


def test_active_tasks_groups_by_task_id_and_returns_stored_state(core, actor):
    for text, progress in (("g1", "30%"), ("g2", "50%")):
        core.retain(
            actor,
            "goal",
            {
                "text": text,
                "task_id": "t1",
                "objective": "ship it",
                "progress": progress,
                "blockers": ["wait on data"],
                "next_actions": ["collect data"],
                "due": "2026-12-31",
            },
            namespace_id="shared",
        )
    report = core.active_tasks()
    assert report["count"] == 1
    task = report["tasks"][0]
    assert task["task_id"] == "t1"
    assert task["objective"] == "ship it"
    assert task["status"] == "active"
    assert task["records"] == sorted(task["records"]) and len(task["records"]) == 2
    assert task["blockers"] == ["wait on data"]
    assert task["next_actions"] == ["collect data"]
    assert task["due"] == "2026-12-31"
    # Progress is stored verbatim per record — nothing synthesized.
    docs = [core.store.get_record(r)["payload"] for r in task["records"]]
    assert {d["progress"] for d in docs} == {"30%", "50%"}


def test_active_tasks_excludes_done_goals(core, actor):
    for status in ("completed", "abandoned"):
        core.retain(
            actor,
            "goal",
            {"text": f"done-{status}", "task_id": f"t-{status}", "status": status},
            namespace_id="shared",
        )
    for status in ("paused", "blocked", None):
        core.retain(
            actor,
            "goal",
            {
                "text": f"open-{status}",
                "task_id": f"t-{status}",
                **({"status": status} if status else {}),
            },
            namespace_id="shared",
        )
    report = core.active_tasks()
    assert report["count"] == 3
    task_ids = {t["task_id"] for t in report["tasks"]}
    assert task_ids == {"t-paused", "t-blocked", "t-None"}
    by_id = {t["task_id"]: t for t in report["tasks"]}
    assert by_id["t-paused"]["status"] == "paused"
    assert by_id["t-None"]["status"] == "active"  # stored default, not invented


def test_active_tasks_namespace_filter(core, actor):
    multi = agent_actor("agent:ns", namespaces=frozenset({"shared", "work"}))
    core.retain(
        multi,
        "goal",
        {"text": "shared goal", "task_id": "t-s"},
        namespace_id="shared",
    )
    core.retain(
        multi,
        "goal",
        {"text": "work goal", "task_id": "t-w"},
        namespace_id="work",
    )
    assert core.active_tasks()["count"] == 2
    report = core.active_tasks(namespace_id="work")
    assert report["count"] == 1
    assert report["tasks"][0]["task_id"] == "t-w"


# --- social: independent confirmations ----------------------------------------


def test_confirmations_of_counts_distinct_actors(core, actor):
    target = core.retain(
        actor, "semantic", {"text": "the claim"}, namespace_id="shared"
    )["id"]
    a1 = agent_actor("agent:ca", namespaces=frozenset({"shared"}))
    a2 = agent_actor("agent:cb", namespaces=frozenset({"shared"}))
    for who in (a1, a2, a1):
        core.retain(
            who,
            "social",
            {"text": "confirmed", "kind": "confirmation"},
            namespace_id="shared",
            evidence_refs=[target],
        )
    # A non-confirmation social record pointing at the target must not count.
    core.retain(
        a1,
        "social",
        {"text": "review", "kind": "review_history"},
        namespace_id="shared",
        evidence_refs=[target],
    )
    report = core.confirmations_of(target)
    assert report["count"] == 3
    assert report["distinct_actors"] == 2
    assert {c["by"] for c in report["confirmations"]} == {
        "agent:ca",
        "agent:cb",
    }


# --- §11.7/D-07: creative hypothetical authority only --------------------------


def test_creative_default_human_authority_rejected(core, human):
    # Human retains default to 'established' — hypothetical records must not.
    with pytest.raises(AuthorityError):
        core.retain(human, "creative", {"text": "an idea"}, namespace_id="shared")


@pytest.mark.parametrize("authority", ["proposed", "hypothesis", "agent_observed"])
def test_creative_hypothetical_authorities_ok(core, actor, authority):
    result = core.retain(
        actor, "creative", {"text": "an idea"}, namespace_id="shared",
        authority=authority,
    )
    assert result["status"] == "stored"
    assert result["record"]["epistemics"]["authority"] == authority


def test_creative_promotion_requires_validation_workflow(core, actor, human):
    rec_id = core.retain(
        actor, "creative", {"text": "an idea"}, namespace_id="shared"
    )["id"]
    with pytest.raises(AuthorityError):
        core.revise(human, rec_id, authority="established")
    validated = core.retain(
        actor,
        "creative",
        {"text": "a validated idea"},
        namespace_id="shared",
        validation_state="validated",
    )["id"]
    result = core.revise(human, validated, authority="established")
    assert result["record"]["epistemics"]["authority"] == "established"
