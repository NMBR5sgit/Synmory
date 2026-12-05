"""P6-4: capability calibration (§11.7/§11.8).

§11.7: track calibration by agent/model/task class where sufficient evidence
exists. §11.8: separate agent identity from model identity; new models do not
inherit demonstrated capabilities from prior models.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.calibration import capability_summary
from synmory.identity import agent_actor


def _capability(core, actor, *, capability, kind="capability", model=None):
    payload: dict = {"capability": capability, "kind": kind, "demonstrated": True}
    if model is not None:
        payload["model"] = model
    return core.retain(actor, "self_model", payload, namespace_id="shared")["id"]


def _eval(core, actor, *, prediction, conf, outcome, task_class="build"):
    h = core.retain(
        actor,
        "hypothesis",
        {"prediction": prediction, "task_class": task_class},
        namespace_id="shared",
        confidence=conf,
    )
    core.evaluate_prediction(actor, h["id"], outcome=outcome)
    return h["id"]


def test_capability_summary_combines_self_model_and_calibration(
    core, agent_a, agent_b
) -> None:
    _capability(core, agent_a, capability="reviews code", model="deterministic")
    _capability(
        core, agent_a, capability="slow at long merges",
        kind="limitation", model="deterministic",
    )
    _eval(core, agent_a, prediction="p1", conf=0.9, outcome="hit")
    _eval(core, agent_b, prediction="p2", conf=0.2, outcome="miss")

    report = capability_summary(core, "agent:alpha")
    assert report["actor_id"] == "agent:alpha"
    assert report["model"] is None
    assert report["self_model"]["by_kind"]["capability"] == 1
    assert report["self_model"]["by_kind"]["limitation"] == 1
    assert report["self_model"]["by_kind"]["failure_mode"] == 0
    # calibration is scoped to this actor — agent:beta's group is excluded
    assert report["calibration"]["group_count"] == 1
    key = "agent=agent:alpha|model=deterministic|task_class=build"
    assert key in report["calibration"]["groups"]
    assert report["calibration"]["groups"][key]["brier_score"] == pytest.approx(
        0.01
    )
    assert report["model_boundary"]["inherited_from_prior_models"] is False
    assert report["model_boundary"]["excluded_capabilities"] == []


def test_capability_summary_model_boundary(core) -> None:
    actor = agent_actor("agent:cap1", framework="pytest", model="m1")
    m1 = _capability(core, actor, capability="c1", model="m1")
    m2 = _capability(core, actor, capability="c2", model="m2")
    unattr = _capability(core, actor, capability="c3")  # no model attribution

    report = capability_summary(core, "agent:cap1", model="m1")
    assert [c["id"] for c in report["self_model"]["capabilities"]] == [m1]
    boundary = report["model_boundary"]
    # the other model's capability is excluded and listed, never inherited
    assert boundary["excluded_capabilities"] == [m2]
    # unattributed records are reported separately, never inherited either
    assert boundary["unattributed"] == [unattr]
    assert boundary["inherited_from_prior_models"] is False
    assert "m2" in boundary["reason"] or "model=m1" in boundary["reason"]


def test_capability_summary_no_filter_includes_all_models(core) -> None:
    actor = agent_actor("agent:cap2", framework="pytest", model="m1")
    m1 = _capability(core, actor, capability="c1", model="m1")
    m2 = _capability(core, actor, capability="c2", model="m2")
    unattr = _capability(core, actor, capability="c3")

    report = capability_summary(core, "agent:cap2")
    ids = {c["id"] for c in report["self_model"]["capabilities"]}
    assert ids == {m1, m2, unattr}
    assert report["self_model"]["models_seen"] == ["m1", "m2"]
    assert report["self_model"]["unattributed"] == [unattr]
    assert report["model_boundary"]["excluded_capabilities"] == []
    assert "models seen" in report["model_boundary"]["reason"]


def test_capability_summary_calibration_scoped_by_model(core) -> None:
    actor = agent_actor("agent:cap3", framework="pytest", model="m1")
    _eval(core, actor, prediction="m1-hit", conf=0.9, outcome="hit", task_class="build")
    m2 = agent_actor("agent:cap3", framework="pytest", model="m2")
    _eval(core, m2, prediction="m2-miss", conf=0.2, outcome="miss", task_class="deploy")

    full = capability_summary(core, "agent:cap3")
    assert full["calibration"]["group_count"] == 2

    scoped = capability_summary(core, "agent:cap3", model="m2")
    assert scoped["calibration"]["group_count"] == 1
    key = "agent=agent:cap3|model=m2|task_class=deploy"
    assert key in scoped["calibration"]["groups"]
    # conf 0.2 that misses: (0.2 - 0)^2 = 0.04
    assert scoped["calibration"]["groups"][key]["brier_score"] == pytest.approx(
        0.04
    )
    # self-model capabilities scope too (no capability demonstrated under m2)
    assert scoped["self_model"]["capabilities"] == []


def test_capability_summary_empty_actor(core) -> None:
    report = capability_summary(core, "agent:nobody")
    assert report["self_model"]["capabilities"] == []
    assert report["self_model"]["models_seen"] == []
    assert report["calibration"]["group_count"] == 0
    assert report["calibration"]["calibrated_groups"] == 0
    assert report["model_boundary"]["inherited_from_prior_models"] is False


def test_calibrated_groups_count(core, agent_a) -> None:
    _eval(core, agent_a, prediction="good", conf=0.9, outcome="hit")
    _eval(core, agent_a, prediction="bad1", conf=0.9, outcome="miss")
    _eval(core, agent_a, prediction="bad2", conf=0.9, outcome="miss")
    report = capability_summary(core, "agent:alpha")
    group = report["calibration"]["groups"][
        "agent=agent:alpha|model=deterministic|task_class=build"
    ]
    # brier = (0.01 + 0.81 + 0.81) / 3 = 0.5433... > 0.25 → not calibrated
    assert group["calibrated"] is False
    assert report["calibration"]["group_count"] == 1
    assert report["calibration"]["calibrated_groups"] == 0


def test_cli_capability_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from synmory import cli
    from synmory.core import MemoryCore

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    agent = agent_actor("agent:cli", framework="pytest", model="deterministic")
    _capability(core, agent, capability="writes tests", model="deterministic")
    _eval(core, agent, prediction="p", conf=0.8, outcome="hit")
    core.close()
    rc = cli.main(
        [
            "capability", "summary", "--data-dir", str(root),
            "--actor-id", "agent:cli", "--model", "deterministic",
        ]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["model_boundary"]["inherited_from_prior_models"] is False
    assert body["calibration"]["group_count"] == 1
    assert len(body["self_model"]["capabilities"]) == 1


def test_cli_capability_report(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from synmory import cli
    from synmory.core import MemoryCore

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    agent = agent_actor("agent:cli", framework="pytest")
    _eval(core, agent, prediction="p", conf=0.5, outcome="hit")
    core.close()
    rc = cli.main(["capability", "report", "--data-dir", str(root)])
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["group_count"] == 1
