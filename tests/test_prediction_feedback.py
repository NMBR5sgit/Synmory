"""Phase 4 (P4-6, §11.7/§10.4): prediction evaluation and feedback analysis.

Covers: evaluate_prediction (evaluation stamping, append-only revisions,
authority invariance, re-evaluation/abandoned/non-hypothesis guards,
stale-id resolution), calibration (Brier by agent/model/task class,
recognition filter), and feedback_analysis (distinct-actor aggregation,
loop-suspect flag, unknown-signal reporting, zero ranking effect).
"""

import pytest

from synmory.errors import AuthorizationError, ConflictError, SchemaError
from synmory.identity import agent_actor


# --- evaluate_prediction (§11.7) ---------------------------------------------


def test_evaluate_prediction_stamps_evaluation(core, agent_a) -> None:
    h = core.retain(
        agent_a,
        "hypothesis",
        {
            "prediction": "the pipeline finishes under ten minutes",
            "expected_by": "2026-12-05T00:00:00Z",
            "task_class": "build",
        },
        confidence=0.8,
    )
    result = core.evaluate_prediction(agent_a, h["id"], outcome="hit")
    assert result["status"] == "evaluated"
    assert result["supersedes_id"] == h["id"]
    rec = core.store.get_record(result["id"])
    assert rec["payload"]["evaluation"]["outcome"] == "hit"
    assert rec["payload"]["evaluation"]["evaluated_by"] == agent_a.id
    assert rec["payload"]["status"] == "evaluated"
    # the evaluation moment is the envelope event_time (hypothesis schema)
    assert rec.get("event_time") is not None
    # never promoted by evaluation: authority and confidence unchanged
    assert rec["epistemics"]["authority"] == "agent_observed"
    assert rec["epistemics"]["confidence"] == 0.8
    # append-only: the prior revision is retained and marked superseded
    old = core.store.get_record(h["id"])
    assert old["lifecycle"] == "superseded"
    assert "evaluation" not in old["payload"]


def test_evaluate_prediction_rejects_re_evaluation(core, agent_a) -> None:
    h = core.retain(agent_a, "hypothesis", {"prediction": "the queue drains"})
    core.evaluate_prediction(agent_a, h["id"], outcome="hit")
    with pytest.raises(ConflictError):
        core.evaluate_prediction(agent_a, h["id"], outcome="miss")


def test_evaluate_prediction_rejects_unknown_outcome(core, agent_a) -> None:
    h = core.retain(agent_a, "hypothesis", {"prediction": "the queue drains"})
    with pytest.raises(SchemaError):
        core.evaluate_prediction(agent_a, h["id"], outcome="maybe")


def test_evaluate_prediction_rejects_non_hypothesis(core, agent_a) -> None:
    o = core.retain(agent_a, "observation", {"text": "the cache is warm"})
    with pytest.raises(SchemaError):
        core.evaluate_prediction(agent_a, o["id"], outcome="hit")


def test_evaluate_prediction_rejects_abandoned(core, agent_a) -> None:
    h = core.retain(
        agent_a, "hypothesis", {"prediction": "no latency spikes", "status": "open"}
    )
    core.revise(
        agent_a, h["id"], patch={"status": "abandoned"}, reason="superseded"
    )
    with pytest.raises(ConflictError):
        core.evaluate_prediction(agent_a, h["id"], outcome="hit")


def test_evaluate_prediction_resolves_stale_id_to_current_revision(
    core, agent_a
) -> None:
    """A record id may point at an older revision; the evaluation must judge
    the prediction as it currently stands and reject re-evaluation on the
    stale id, not branch from it."""
    h = core.retain(
        agent_a, "hypothesis", {"prediction": "the build passes"}, confidence=0.9
    )
    result = core.evaluate_prediction(agent_a, h["id"], outcome="partial")
    assert core.store.current_id(h["id"]) == result["id"]
    with pytest.raises(ConflictError):
        core.evaluate_prediction(agent_a, h["id"], outcome="miss")
    # no competing branch was created from the superseded revision
    assert (
        core.store.get_record(core.store.current_id(h["id"]))[
            "payload"
        ]["evaluation"]["outcome"]
        == "partial"
    )


def test_evaluate_prediction_note_and_evidence(core, agent_a) -> None:
    o = core.retain(
        agent_a, "observation", {"text": "the build passed at 12:00"}
    )
    h = core.retain(agent_a, "hypothesis", {"prediction": "the build passes"})
    result = core.evaluate_prediction(
        agent_a,
        h["id"],
        outcome="hit",
        note="ci log 4821",
        evidence_refs=[o["id"]],
    )
    rec = core.store.get_record(result["id"])
    assert rec["payload"]["evaluation"]["note"] == "ci log 4821"
    assert rec["payload"]["evaluation"]["evidence_refs"] == [o["id"]]
    assert o["id"] in rec["provenance"]["evidence_refs"]


def test_evaluate_prediction_requires_write(core) -> None:
    from synmory.identity import Actor

    writer = agent_actor("agent:writer", framework="pytest", model="deterministic")
    h = core.retain(writer, "hypothesis", {"prediction": "x"})
    reader = Actor(
        id="agent:reader",
        kind="agent",
        agent_id="agent:reader",
        display_name="agent:reader",
        framework="pytest",
        model="deterministic",
        namespaces=frozenset({"shared"}),
        permissions=frozenset({"memory.read", "memory.search"}),
    )
    with pytest.raises(AuthorizationError):
        core.evaluate_prediction(reader, h["id"], outcome="hit")


# --- calibration (§11.7) -------------------------------------------------------


def test_calibration_brier_by_agent_model_task_class(
    core, agent_a, agent_b
) -> None:
    # agent_a / build: conf 0.8 hit, conf 0.4 miss, conf 0.5 partial
    h1 = core.retain(
        agent_a,
        "hypothesis",
        {"prediction": "p1", "task_class": "build"},
        confidence=0.8,
    )
    h2 = core.retain(
        agent_a,
        "hypothesis",
        {"prediction": "p2", "task_class": "build"},
        confidence=0.4,
    )
    h3 = core.retain(
        agent_a,
        "hypothesis",
        {"prediction": "p3", "task_class": "build"},
        confidence=0.5,
    )
    core.evaluate_prediction(agent_a, h1["id"], outcome="hit")
    core.evaluate_prediction(agent_a, h2["id"], outcome="miss")
    core.evaluate_prediction(agent_a, h3["id"], outcome="partial")
    # agent_b / deploy: conf 0.9 hit
    h4 = core.retain(
        agent_b,
        "hypothesis",
        {"prediction": "p4", "task_class": "deploy"},
        confidence=0.9,
    )
    core.evaluate_prediction(agent_b, h4["id"], outcome="hit")

    cal = core.calibration_report()
    assert cal["group_count"] == 2
    ga = cal["groups"]["agent=agent:alpha|model=deterministic|task_class=build"]
    assert ga["count"] == 3
    assert ga["hits"] == 1 and ga["misses"] == 1 and ga["partials"] == 1
    # ((0.8-1)^2 + (0.4-0)^2 + (0.5-0.5)^2) / 3 = (0.04 + 0.16 + 0) / 3
    assert ga["brier_score"] == pytest.approx((0.04 + 0.16 + 0.0) / 3, abs=1e-6)
    assert ga["mean_confidence"] == pytest.approx((0.8 + 0.4 + 0.5) / 3)
    assert ga["calibrated"] is True
    gb = cal["groups"]["agent=agent:beta|model=deterministic|task_class=deploy"]
    assert gb["count"] == 1
    assert gb["brier_score"] == pytest.approx(0.01)
    assert gb["calibrated"] is True


def test_calibration_flagged_uncalibrated_group(core, agent_a) -> None:
    # conf 0.9 that misses twice: brier = 2 * 0.81 / 2 = 0.81
    for i in range(2):
        h = core.retain(
            agent_a,
            "hypothesis",
            {"prediction": f"p{i}", "task_class": "deploy"},
            confidence=0.9,
        )
        core.evaluate_prediction(agent_a, h["id"], outcome="miss")
    cal = core.calibration_report()
    g = cal["groups"]["agent=agent:alpha|model=deterministic|task_class=deploy"]
    assert g["count"] == 2
    assert g["brier_score"] == pytest.approx(0.81)
    assert g["calibrated"] is False


def test_calibration_excludes_unrecognized_and_unassessed(core, agent_a) -> None:
    core.retain(
        agent_a, "hypothesis", {"prediction": "still open"}, confidence=0.9
    )
    h = core.retain(
        agent_a, "hypothesis", {"prediction": "bad evaluation"}, confidence=0.9
    )
    core.revise(agent_a, h["id"], patch={"evaluation": {"outcome": "maybe"}})
    cal = core.calibration_report()
    assert cal["group_count"] == 0


def test_calibration_reflects_evaluation_on_read(core, agent_a) -> None:
    h = core.retain(
        agent_a,
        "hypothesis",
        {"prediction": "p", "task_class": "build"},
        confidence=0.7,
    )
    assert core.calibration_report()["group_count"] == 0
    core.evaluate_prediction(agent_a, h["id"], outcome="hit")
    cal = core.calibration_report()
    assert cal["group_count"] == 1
    g = next(iter(cal["groups"].values()))
    assert g["count"] == 1
    # ((0.7-1)^2) / 1 = 0.09
    assert g["brier_score"] == pytest.approx(0.09)


# --- feedback_analysis (§10.4) -------------------------------------------------


def _feedback_n(core, actor, record_id: str, signal: str, n: int) -> None:
    for _ in range(n):
        core.retrieval_feedback(actor, record_id, signal)


def test_feedback_analysis_signal_aggregation(
    core, agent_a, agent_b
) -> None:
    r1 = core.retain(
        agent_a, "semantic", {"text": "the gateway runs on port 8080"}
    )
    r2 = core.retain(
        agent_a, "semantic", {"text": "the worker pool uses twenty threads"}
    )
    _feedback_n(core, agent_a, r1["id"], "used", 4)
    core.retrieval_feedback(agent_a, r1["id"], "relevant")
    core.retrieval_feedback(agent_b, r1["id"], "used")
    core.retrieval_feedback(agent_a, r2["id"], "irrelevant")
    core.retrieval_feedback(agent_b, r2["id"], "helped")

    fa = core.feedback_analysis()
    assert fa["status"] == "ok"
    assert fa["affects_ranking"] is False
    assert fa["total_rows"] == 8
    assert fa["unknown_signals"] == []
    assert fa["signals"]["used"] == {
        "count": 5,
        "distinct_actors": 2,
        "distinct_records": 1,
        "distinct_actor_ratio": pytest.approx(round(2 / 5, 6)),
    }
    assert fa["signals"]["relevant"] == {
        "count": 1,
        "distinct_actors": 1,
        "distinct_records": 1,
        "distinct_actor_ratio": 1.0,
    }
    rec1 = fa["records"][r1["id"]]
    assert rec1["signals"] == {"used": 5, "relevant": 1}
    assert rec1["total"] == 6
    assert rec1["distinct_actors"] == 2
    assert rec1["loop_suspect"] is False


def test_feedback_analysis_loop_suspect_flag(core, agent_a, agent_b) -> None:
    r1 = core.retain(
        agent_a, "semantic", {"text": "the batch job runs at 02:00"}
    )
    _feedback_n(core, agent_b, r1["id"], "used", 6)
    fa = core.feedback_analysis()
    entry = fa["records"][r1["id"]]
    assert entry["total"] == 6
    assert entry["distinct_actors"] == 1
    assert entry["loop_suspect"] is True

    # below the volume threshold: not flagged even for a single actor
    r2 = core.retain(
        agent_a, "semantic", {"text": "the queue drains nightly"}
    )
    _feedback_n(core, agent_a, r2["id"], "used", 4)
    fa2 = core.feedback_analysis()
    assert fa2["records"][r2["id"]]["loop_suspect"] is False

    # two distinct actors: healthy, not flagged
    r3 = core.retain(
        agent_a, "semantic", {"text": "the cache evicts on idle"}
    )
    _feedback_n(core, agent_a, r3["id"], "used", 3)
    _feedback_n(core, agent_b, r3["id"], "used", 3)
    fa3 = core.feedback_analysis()
    assert fa3["records"][r3["id"]]["loop_suspect"] is False


def test_feedback_analysis_reports_unknown_signals(core, agent_a) -> None:
    r = core.retain(
        agent_a, "semantic", {"text": "the database is at eighty percent"}
    )
    core.retrieval_feedback(agent_a, r["id"], "used")
    # a store-level bypass (bypassing core validation) must surface as unknown
    core.store.insert_feedback(
        {
            "feedback_id": "fb-unknown-1",
            "record_id": r["id"],
            "actor_id": agent_a.id,
            "signal": "vibes",
            "detail": None,
            "created_at": "2026-12-02T12:00:00Z",
        }
    )
    fa = core.feedback_analysis()
    assert fa["unknown_signals"] == ["vibes"]
    assert fa["signals"]["vibes"]["count"] == 1


def test_feedback_analysis_zero_ranking_effect(core, agent_a) -> None:
    r1 = core.retain(
        agent_a, "semantic", {"text": "the gateway runs on port 8080"}
    )
    r2 = core.retain(
        agent_a, "semantic", {"text": "the gateway runs on port 9090"}
    )
    before = core.search(agent_a, "gateway port", limit=5)["results"]
    ids_before = [hit["record"]["id"] for hit in before]
    scores_before = [hit["score"] for hit in before]
    assert len(ids_before) >= 2

    # heavy feedback on the top result must not move it
    _feedback_n(core, agent_a, r1["id"], "used", 8)
    _feedback_n(core, agent_a, r1["id"], "helped", 4)

    after = core.search(agent_a, "gateway port", limit=5)["results"]
    assert [hit["record"]["id"] for hit in after] == ids_before
    assert [hit["score"] for hit in after] == scores_before
    fa = core.feedback_analysis()
    assert fa["affects_ranking"] is False


# --- revise event_time (P4-6 enabler) ------------------------------------------


def test_revise_preserves_event_time_by_default(core, agent_a) -> None:
    o = core.retain(
        agent_a,
        "observation",
        {"text": "the deploy shipped"},
        event_time="2026-11-01T10:00:00Z",
    )
    result = core.revise(
        agent_a, o["id"], patch={"note": "extra detail"}, reason="clarify"
    )
    rec = core.store.get_record(result["id"])
    assert rec["event_time"] == "2026-11-01T10:00:00Z"

    result2 = core.revise(
        agent_a,
        o["id"],
        patch={"note": "more detail"},
        reason="clarify again",
        event_time="2026-11-02T09:00:00Z",
    )
    rec2 = core.store.get_record(result2["id"])
    assert rec2["event_time"] == "2026-11-02T09:00:00Z"
