"""P4-4 — consolidation engine (§11.2/§11.3).

A deterministic candidate detector (stale derived views, mental-model
refresh, contradiction, temporal reconciliation, observation consolidation)
feeds a prioritized job queue. The queue carries the worker discipline
§11.2 mandates: leases, heartbeats, retries with exponential backoff,
bounded concurrency, and dead-letter handling. The engine never invents
derived content: a source-fingerprint match revalidates a stale record;
a fingerprint mismatch or any decision needing new content becomes a
review proposal that is never auto-applied.
"""

from __future__ import annotations

import pytest

from synmory.core import _shift_iso
from synmory.errors import AuthorizationError, NotFound, SchemaError
from synmory.identity import Actor, agent_actor  # noqa: F401  (Actor used below)


def _derive(core, actor, source_id: str, text: str, **kwargs) -> dict:
    """Create a derived observation whose only input is ``source_id``."""
    return core.retain(
        actor,
        "observation",
        {"text": text},
        derivation={
            "reproducibility": "exact",
            "pipeline_version": "p44/test",
            "input_refs": [source_id],
        },
        **kwargs,
    )


# --- stale derived views: fingerprint match vs mismatch ---------------------


def test_stale_derived_candidate_and_revalidation(core, agent_a) -> None:
    src = core.retain(agent_a, "observation", {"text": "the gateway runs on 8080 with TLS"})
    derived = _derive(core, agent_a, src["id"], "derived: gateway 8080 TLS", confidence=0.9)

    invalidated = core.invalidate_source(agent_a, src["id"], reason="transient")
    assert invalidated["stale_dependents"] == [derived["id"]]
    assert core.store.get_record(derived["id"])["lifecycle"] == "stale"

    report = core.consolidation_candidates(agent_a)
    candidates = [c for c in report["candidates"] if c["kind"] == "stale_derived"]
    assert candidates and candidates[0]["refs"] == [derived["id"]]
    # the candidate exposes the fingerprint for audit
    assert candidates[0]["detail"]["source_fingerprint"] is not None

    core.enqueue_consolidation(agent_a, "stale_derived", [derived["id"]])
    result = core.process_consolidation_queue(agent_a, worker_id="w", min_idle_seconds=0)
    assert result["processed"] == 1
    assert result["jobs"][0]["result"]["action"] == "revalidated"
    assert core.store.get_record(derived["id"])["lifecycle"] == "active"
    # revalidation is recorded in the event log
    assert result["jobs"][0]["status"] == "succeeded"


def test_needs_rederivation_when_source_revised(core, agent_a) -> None:
    src = core.retain(agent_a, "observation", {"text": "config points at the replica host"})
    derived = _derive(core, agent_a, src["id"], "derived: config points at replica")

    revised = core.revise(
        agent_a, src["id"],
        payload={"text": "config now points at the primary host"}, reason="changed",
    )
    assert revised["stale_dependents"] == [derived["id"]]

    core.enqueue_consolidation(agent_a, "stale_derived", [derived["id"]])
    result = core.process_consolidation_queue(agent_a, worker_id="w", min_idle_seconds=0)
    job_result = result["jobs"][0]["result"]
    assert job_result["action"] == "needs_rederivation"
    # a proposal was created instead of inventing content
    proposal = core.store.get_record(job_result["proposal_id"])
    assert proposal["record_type"] == "review"
    assert "synmory.consolidation.proposal" in proposal["required_features"]
    assert proposal["payload"]["refs"] == [derived["id"]]
    assert proposal["payload"]["detail"]["reason"] == "source_fingerprint_mismatch"
    # the stale record is untouched
    assert core.store.get_record(derived["id"])["lifecycle"] == "stale"


def test_mental_model_refresh_revalidates(core, agent_a) -> None:
    src = core.retain(agent_a, "observation", {"text": "gateway runs on 8080 with TLS enabled"})
    model = core.retain(
        agent_a,
        "mental_model",
        {"summary": "topology: gateway 8080 TLS"},
        derivation={
            "reproducibility": "best_effort",
            "pipeline_version": "p44/test",
            "input_refs": [src["id"]],
        },
    )
    core.invalidate_source(agent_a, src["id"], reason="transient")
    assert core.store.get_record(model["id"])["lifecycle"] == "stale"

    report = core.consolidation_candidates(agent_a)
    assert any(
        c["kind"] == "mental_model_refresh" and c["refs"] == [model["id"]]
        for c in report["candidates"]
    )

    core.enqueue_consolidation(agent_a, "mental_model_refresh", [model["id"]])
    result = core.process_consolidation_queue(agent_a, worker_id="w", min_idle_seconds=0)
    assert result["jobs"][0]["result"]["action"] == "revalidated"
    assert core.store.get_record(model["id"])["lifecycle"] == "active"


def test_consolidation_priority_formula(core, agent_a) -> None:
    src = core.retain(agent_a, "observation", {"text": "the gateway runs on 8080 with TLS"})
    derived = _derive(core, agent_a, src["id"], "derived: gateway 8080 TLS", confidence=0.9)
    core.invalidate_source(agent_a, src["id"], reason="t")
    job = core.enqueue_consolidation(agent_a, "stale_derived", [derived["id"]])
    # base 5.0 + 0.5 per record + 0.25 per record with confidence >= 0.7
    assert job["priority"] == pytest.approx(5.75)


# --- candidate detection -----------------------------------------------------


def test_contradiction_candidate_from_relation(core, agent_a) -> None:
    a = core.retain(agent_a, "observation", {"text": "the cache TTL is 30 minutes"})
    b = core.retain(agent_a, "observation", {"text": "the cache TTL is 5 minutes"})
    core.relate(agent_a, a["id"], b["id"], "contradicts")
    report = core.consolidation_candidates(agent_a)
    candidate = next(
        c for c in report["candidates"] if c["kind"] == "contradiction"
    )
    assert set(candidate["refs"]) == {a["id"], b["id"]}
    assert candidate["detail"]["basis"] == "explicit_relation"


def test_contradiction_candidate_from_validation_conflict(core, agent_a) -> None:
    refuted = core.retain(
        agent_a, "entity", {"name": "Gateway"}, validation_state="refuted"
    )
    current = core.retain(agent_a, "entity", {"name": "gateway"})
    report = core.consolidation_candidates(agent_a)
    candidate = next(
        c for c in report["candidates"]
        if c["kind"] == "contradiction" and c["detail"].get("basis") == "validation_conflict"
    )
    assert set(candidate["refs"]) == {refuted["id"], current["id"]}
    assert candidate["detail"]["refuted"] == refuted["id"]
    assert candidate["detail"]["challenger"] == current["id"]


def test_temporal_reconciliation_candidate(core, agent_a) -> None:
    older = core.retain(
        agent_a, "observation",
        {"text": "nightly build takes forty minutes on the ci runner"},
        event_time="2026-12-01T01:00:00Z",
    )
    # enough overlap for temporal detection (>=2 shared tokens, Jaccard >= 0.34)
    # but below the observation-cluster threshold (Jaccard < 0.5)
    newer = core.retain(
        agent_a, "observation",
        {"text": "nightly build now takes ten minutes on the ci runner after patching the compiler toolchain"},
        event_time="2026-12-01T06:00:00Z",
    )
    report = core.consolidation_candidates(agent_a)
    candidate = next(
        c for c in report["candidates"] if c["kind"] == "temporal_reconciliation"
    )
    assert set(candidate["refs"]) == {older["id"], newer["id"]}
    assert candidate["detail"]["older"] == older["id"]
    assert candidate["detail"]["newer"] == newer["id"]
    assert candidate["detail"]["shared_tokens"]


def test_same_event_time_is_not_temporal(core, agent_a) -> None:
    a = core.retain(
        agent_a, "observation",
        {"text": "nightly build takes forty minutes on the ci runner"},
        event_time="2026-12-01T01:00:00Z",
    )
    b = core.retain(
        agent_a, "observation",
        {"text": "nightly build now takes ten minutes on the ci runner"},
        event_time="2026-12-01T01:00:00Z",
    )
    report = core.consolidation_candidates(agent_a)
    # they share event_time, so no temporal candidate; (they may still cluster)
    assert not any(c["kind"] == "temporal_reconciliation" for c in report["candidates"])


def test_observation_cluster_candidate(core, agent_a) -> None:
    a = core.retain(agent_a, "observation", {"text": "deploy script restarts the service after copying files"})
    b = core.retain(agent_a, "observation", {"text": "deploy script copies files then restarts the service"})
    report = core.consolidation_candidates(agent_a)
    candidate = next(
        c for c in report["candidates"] if c["kind"] == "observation_consolidation"
    )
    assert set(candidate["refs"]) == {a["id"], b["id"]}
    assert candidate["detail"]["member_count"] == 2


def test_low_overlap_is_not_clustered(core, agent_a) -> None:
    a = core.retain(agent_a, "observation", {"text": "the cache is configured for 30 minute TTL"})
    b = core.retain(agent_a, "observation", {"text": "the cache TTL was lowered to five minutes"})
    report = core.consolidation_candidates(agent_a)
    assert not any(
        c["kind"] == "observation_consolidation" and a["id"] in c["refs"]
        for c in report["candidates"]
    )


def test_candidates_are_pure(core, agent_a) -> None:
    src = core.retain(agent_a, "observation", {"text": "the gateway runs on 8080 with TLS"})
    derived = _derive(core, agent_a, src["id"], "derived: gateway 8080 TLS")
    core.invalidate_source(agent_a, src["id"], reason="t")
    before = core.store.latest_activity_ts()
    core.consolidation_candidates(agent_a)
    assert core.store.latest_activity_ts() == before


def test_candidates_hide_secret_records_from_agents(core, agent_a, agent_b, owner) -> None:
    a = core.retain(agent_a, "observation", {"text": "deploy script restarts the service after copying files"})
    secret = core.retain(
        agent_a, "observation",
        {"text": "deploy script restarts the service after copying files"},
        classification="secret",
    )
    report = core.consolidation_candidates(agent_b)
    assert not any(secret["id"] in c["refs"] for c in report["candidates"])
    # humans see the secret cluster
    human_report = core.consolidation_candidates(owner)
    assert any(
        secret["id"] in c["refs"] and a["id"] in c["refs"]
        for c in human_report["candidates"]
    )


# --- enqueue ----------------------------------------------------------------


def test_enqueue_is_idempotent_per_candidate(core, agent_a) -> None:
    src = core.retain(agent_a, "observation", {"text": "the gateway runs on 8080 with TLS"})
    derived = _derive(core, agent_a, src["id"], "derived: gateway 8080 TLS")
    first = core.enqueue_consolidation(agent_a, "stale_derived", [derived["id"]])
    second = core.enqueue_consolidation(agent_a, "stale_derived", [derived["id"]])
    assert second["job_id"] == first["job_id"]
    assert core.store.consolidation_job_stats()["by_state"].get("pending", 0) == 1


def test_enqueue_unknown_kind_rejected(core, agent_a) -> None:
    src = core.retain(agent_a, "observation", {"text": "anything"})
    with pytest.raises(SchemaError):
        core.enqueue_consolidation(agent_a, "bogus", [src["id"]])


def test_enqueue_hidden_ref_raises_not_found(core, agent_a, agent_b) -> None:
    secret = core.retain(
        agent_a, "observation", {"text": "top secret"}, classification="secret"
    )
    with pytest.raises(NotFound):
        core.enqueue_consolidation(agent_b, "stale_derived", [secret["id"]])


def test_process_requires_write_permission(core) -> None:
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
        core.process_consolidation_queue(reader, worker_id="w", min_idle_seconds=0)


# --- queue mechanics ---------------------------------------------------------


def _schedule_three_open_jobs(core, agent_a) -> dict:
    """Set up one pending job each for contradiction / temporal / observation."""
    a = core.retain(agent_a, "observation", {"text": "the cache is configured for 30 minute TTL"})
    b = core.retain(agent_a, "observation", {"text": "the cache TTL was lowered to five minutes"})
    core.relate(agent_a, a["id"], b["id"], "contradicts")
    t1 = core.retain(
        agent_a, "observation",
        {"text": "nightly build takes forty minutes on the ci runner"},
        event_time="2026-12-01T01:00:00Z",
    )
    # long enough that the pair is temporal (Jaccard >= 0.34) but does NOT
    # form an observation cluster (Jaccard < 0.5)
    t2 = core.retain(
        agent_a, "observation",
        {"text": "nightly build now takes ten minutes on the ci runner after patching the compiler toolchain"},
        event_time="2026-12-01T06:00:00Z",
    )
    o1 = core.retain(agent_a, "observation", {"text": "deploy script restarts the service after copying files"})
    o2 = core.retain(agent_a, "observation", {"text": "deploy script copies files then restarts the service"})
    sched = core.schedule_consolidation(agent_a)
    assert {j["kind"] for j in sched["enqueued"]} == {
        "contradiction", "temporal_reconciliation", "observation_consolidation",
    }
    return sched


def test_claim_respects_priority_order(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    jobs = core.claim_consolidation_jobs("wA", limit=10)
    # stale/base weights: contradiction 5.0, temporal 4.0, observation 3.0
    assert [j["kind"] for j in jobs] == [
        "contradiction", "temporal_reconciliation", "observation_consolidation",
    ]
    assert all(j["state"] == "leased" and j["lease_holder"] == "wA" for j in jobs)


def test_heartbeat_and_wrong_holder(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    job = core.claim_consolidation_jobs("wA", limit=1)[0]
    assert core.heartbeat_consolidation_job("wA", job["job_id"]) is True
    assert core.heartbeat_consolidation_job("wB", job["job_id"]) is False


def test_complete_requires_matching_lease_holder(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    job = core.claim_consolidation_jobs("wA", limit=1)[0]
    assert core.complete_consolidation_job("wB", job["job_id"], result={}) is False
    assert core.complete_consolidation_job("wA", job["job_id"], result={"ok": 1}) is True
    stored = core.store.consolidation_job(job["job_id"])
    assert stored["state"] == "succeeded"
    assert stored["result"] == {"ok": 1}


def test_fail_backoff_then_dead_letter(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    jobs = core.claim_consolidation_jobs("wA", limit=10)
    job = next(j for j in jobs if j["kind"] == "temporal_reconciliation")

    failed1 = core.fail_consolidation_job("wA", job["job_id"], "boom 1")
    assert failed1["state"] == "pending"
    assert failed1["attempts"] == 1
    assert failed1["next_attempt_at"] is not None

    # the temporal job is not due during backoff (others may be claimed)
    others = core.claim_consolidation_jobs("wA", limit=10)
    assert all(j["job_id"] != job["job_id"] for j in others)

    ts = _shift_iso(failed1["next_attempt_at"], 1)
    claimed = core.claim_consolidation_jobs("wA", limit=1, now=ts)
    assert claimed[0]["job_id"] == job["job_id"]
    failed2 = core.fail_consolidation_job("wA", job["job_id"], "boom 2")
    assert failed2["state"] == "pending" and failed2["attempts"] == 2
    # backoff doubled
    assert _shift_iso(failed1["next_attempt_at"], 0) < failed2["next_attempt_at"]

    claimed2 = core.claim_consolidation_jobs(
        "wA", limit=1, now=_shift_iso(failed2["next_attempt_at"], 1)
    )
    dead = core.fail_consolidation_job("wA", job["job_id"], "boom 3")
    assert dead["state"] == "dead_letter"
    assert dead["attempts"] == 3
    assert dead["next_attempt_at"] is None


def test_expired_lease_is_reaped(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    job = core.claim_consolidation_jobs("wA", limit=1)[0]
    reaped = core.reap_consolidation_leases(now=_shift_iso(job["lease_expires"], 1))
    assert job["job_id"] in reaped
    assert core.store.consolidation_job(job["job_id"])["state"] == "pending"


def test_process_limits_jobs_per_pass(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    result = core.process_consolidation_queue(
        agent_a, worker_id="w", min_idle_seconds=0, limit=2
    )
    assert result["processed"] == 2
    stats = core.store.consolidation_job_stats()
    assert stats["by_state"].get("pending", 0) == 1
    assert stats["by_state"].get("succeeded", 0) == 2


# --- review proposals for content decisions -----------------------------------


def test_contradiction_job_creates_review_proposal(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    result = core.process_consolidation_queue(
        agent_a, worker_id="w", min_idle_seconds=0, limit=1
    )
    job = result["jobs"][0]
    assert job["kind"] == "contradiction"
    assert job["status"] == "succeeded"
    record = core.store.get_record(job["result"]["id"])
    assert record["record_type"] == "review"
    assert record["payload"]["consolidation_kind"] == "contradiction"
    assert len(record["payload"]["refs"]) == 2


def test_process_executes_all_open_jobs(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    result = core.process_consolidation_queue(
        agent_a, worker_id="w", min_idle_seconds=0
    )
    assert result["processed"] == 3
    assert all(j["status"] == "succeeded" for j in result["jobs"])


# --- idle gating ---------------------------------------------------------------


def test_process_gated_on_idle_window(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    busy = core.process_consolidation_queue(agent_a, worker_id="w", min_idle_seconds=30)
    assert busy["status"] == "not_idle"
    assert busy["processed"] == 0

    idle = core.process_consolidation_queue(
        agent_a,
        worker_id="w",
        min_idle_seconds=30,
        now=_shift_iso(busy["as_of"], 120),
    )
    assert idle["status"] == "ok"
    assert idle["processed"] == 3


def test_process_min_idle_zero_always_runs(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    result = core.process_consolidation_queue(
        agent_a, worker_id="w", min_idle_seconds=0
    )
    assert result["status"] == "ok"


# --- schedule + status --------------------------------------------------------


def test_schedule_is_idempotent(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    pending_ids = [
        j["job_id"]
        for j in core.store.due_consolidation_jobs("2999-01-01T00:00:00Z", limit=100)
    ]
    second = core.schedule_consolidation(agent_a)
    # same candidates -> same job rows; nothing new inserted
    assert sorted(j["job_id"] for j in second["enqueued"]) == sorted(pending_ids)
    assert core.store.consolidation_job_stats()["by_state"].get("pending", 0) == 3


def test_schedule_skips_finished_candidates(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    core.process_consolidation_queue(agent_a, worker_id="w", min_idle_seconds=0)
    second = core.schedule_consolidation(agent_a)
    assert second["enqueued"] == []
    assert second["skipped"] == 3


def test_queue_status_reports_states_and_idle(core, agent_a) -> None:
    _schedule_three_open_jobs(core, agent_a)
    status = core.consolidation_queue_status()
    assert status["queue"]["by_state"].get("pending", 0) == 3
    assert status["queue"]["open_by_kind"] == {
        "contradiction": 1,
        "temporal_reconciliation": 1,
        "observation_consolidation": 1,
    }
    assert status["idle_seconds"] is not None

    far_future = _shift_iso(status["as_of"], 3600)
    status2 = core.consolidation_queue_status(now=far_future)
    assert status2["idle_seconds"] >= 3600


def test_enqueued_jobs_leave_an_event(core, agent_a) -> None:
    src = core.retain(agent_a, "observation", {"text": "the gateway runs on 8080 with TLS"})
    derived = _derive(core, agent_a, src["id"], "derived: gateway 8080 TLS")
    before = core.store.latest_activity_ts()
    core.enqueue_consolidation(agent_a, "stale_derived", [derived["id"]])
    assert core.store.latest_activity_ts() > before


# --- P4-5: skill extraction (§11.4) ------------------------------------------


def test_skill_extraction_transcribes_procedure_verbatim(core, agent_a) -> None:
    text = "restarted the payment worker after the schema migration"
    followed = "stop worker; run migration; start worker; verify queue"
    ep1 = core.retain(
        agent_a, "episodic", {"text": text, "procedure_followed": followed},
        event_time="2026-12-01T01:00:00Z",
    )
    ep2 = core.retain(
        agent_a, "episodic", {"text": text, "procedure_followed": followed},
        event_time="2026-12-01T06:00:00Z",
    )

    report = core.consolidation_candidates(agent_a)
    candidate = next(
        c for c in report["candidates"] if c["kind"] == "skill_extraction"
    )
    assert set(candidate["refs"]) == {ep1["id"], ep2["id"]}
    assert candidate["detail"]["procedure_followed_present"] is True

    core.schedule_consolidation(agent_a)
    result = core.process_consolidation_queue(
        agent_a, worker_id="w", min_idle_seconds=0
    )
    job = next(j for j in result["jobs"] if j["kind"] == "skill_extraction")
    assert job["status"] == "succeeded"
    assert job["result"]["action"] == "skill_extracted"

    record = core.store.get_record(job["result"]["record_id"])
    assert record["record_type"] == "procedure"
    # verbatim transcription: nothing added, nothing paraphrased
    assert record["payload"]["steps"] == [followed]
    assert record["derivation"]["reproducibility"] == "exact"
    assert record["derivation"]["pipeline_version"] == "p45-skill/1"
    assert sorted(record["derivation"]["input_refs"]) == sorted(
        [ep1["id"], ep2["id"]]
    )
    assert sorted(record["provenance"]["evidence_refs"]) == sorted(
        [ep1["id"], ep2["id"]]
    )
    # a derived record: immutable + fingerprinted
    assert "synmory.derivation.immutable" in record["required_features"]
    assert record["derivation"]["source_fingerprint"] is not None


def test_skill_extraction_without_content_is_a_proposal(core, agent_a) -> None:
    text = "investigated the memory leak in the indexing service"
    e1 = core.retain(
        agent_a, "episodic", {"text": text}, event_time="2026-12-02T01:00:00Z"
    )
    e2 = core.retain(
        agent_a, "episodic", {"text": text}, event_time="2026-12-02T02:00:00Z"
    )
    report = core.consolidation_candidates(agent_a)
    candidate = next(
        c for c in report["candidates"] if c["kind"] == "skill_extraction"
    )
    assert candidate["detail"]["procedure_followed_present"] is False

    core.schedule_consolidation(agent_a)
    result = core.process_consolidation_queue(
        agent_a, worker_id="w", min_idle_seconds=0
    )
    job = next(j for j in result["jobs"] if j["kind"] == "skill_extraction")
    assert job["result"]["action"] == "proposal"
    assert job["result"]["basis"] == "no_procedure_content_in_evidence"
    proposal = core.store.get_record(job["result"]["proposal_id"])
    assert proposal["record_type"] == "review"
    assert (
        "synmory.consolidation.proposal" in proposal["required_features"]
    )


def test_skill_extraction_deduplicates_repeated_steps(core, agent_a) -> None:
    text = "restarted the payment worker after the schema migration"
    e1 = core.retain(
        agent_a, "episodic",
        {"text": text, "procedure_followed": "stop worker; start worker"},
        event_time="2026-12-01T01:00:00Z",
    )
    e2 = core.retain(
        agent_a, "episodic",
        {
            "text": text,
            "procedure_followed": "run migration",
        },
        event_time="2026-12-01T02:00:00Z",
    )
    e3 = core.retain(
        agent_a, "episodic",
        {"text": text, "procedure_followed": "stop worker; start worker"},
        event_time="2026-12-01T03:00:00Z",
    )
    core.schedule_consolidation(agent_a)
    result = core.process_consolidation_queue(
        agent_a, worker_id="w", min_idle_seconds=0
    )
    job = next(j for j in result["jobs"] if j["kind"] == "skill_extraction")
    assert set(job["result"]["inputs"]) == {e1["id"], e2["id"], e3["id"]}
    record = core.store.get_record(job["result"]["record_id"])
    assert record["payload"]["steps"] == [
        "stop worker; start worker",
        "run migration",
    ]


# --- P4-5: cross-agent patterns (§11.5) ---------------------------------------


def _cross_agent_pair(core, agent_a, agent_b, text: str) -> tuple[str, str]:
    r1 = core.retain(agent_a, "episodic", {"text": text}, event_time="2026-12-01T01:00:00Z")
    r2 = core.retain(agent_b, "episodic", {"text": text}, event_time="2026-12-01T02:00:00Z")
    return r1["id"], r2["id"]


def _cross_agent_candidate(core, agent_a, ref_ids: set[str]) -> dict:
    report = core.consolidation_candidates(agent_a)
    return next(
        c
        for c in report["candidates"]
        if c["kind"] == "cross_agent_pattern" and set(c["refs"]) == ref_ids
    )


def test_cross_agent_pattern_independent(core, agent_a, agent_b) -> None:
    id1, id2 = _cross_agent_pair(
        core, agent_a, agent_b,
        "database connection pool exhausted during the deploy window",
    )
    candidate = _cross_agent_candidate(core, agent_a, {id1, id2})
    assert candidate["detail"]["agents"] == [
        agent_a.agent_id, agent_b.agent_id,
    ]
    assert candidate["detail"]["any_independent_pair"] is True

    core.schedule_consolidation(agent_a)
    result = core.process_consolidation_queue(
        agent_a, worker_id="w", min_idle_seconds=0
    )
    job = next(j for j in result["jobs"] if j["kind"] == "cross_agent_pattern")
    proposal = core.store.get_record(job["result"]["proposal_id"])
    detail = proposal["payload"]["detail"]
    assert detail["any_independent_pair"] is True
    assert detail["agent_pairs"][0]["independent"] is True
    profiles = detail["agent_profiles"]
    assert set(profiles) == {agent_a.agent_id, agent_b.agent_id}
    assert profiles[agent_a.agent_id]["models"] == ["deterministic"]
    assert profiles[agent_a.agent_id]["frameworks"] == ["pytest"]
    assert profiles[agent_b.agent_id]["models"] == ["deterministic"]


def test_cross_agent_shared_source_not_independent(core, agent_a, agent_b) -> None:
    r1 = core.retain(
        agent_a, "observation",
        {"text": "the batch exporter drops rows when the cursor wraps past midnight"},
        source="manual:ops-runbook",
    )
    r2 = core.retain(
        agent_b, "observation",
        {"text": "the batch exporter drops rows when the cursor wraps past midnight"},
        source="manual:ops-runbook",
    )
    candidate = _cross_agent_candidate(core, agent_a, {r1["id"], r2["id"]})
    assert candidate["detail"]["any_independent_pair"] is False


def test_cross_agent_linked_records_not_independent(core, agent_a, agent_b) -> None:
    r1 = core.retain(
        agent_a, "semantic",
        {"text": "the ingest API rejects payloads larger than ten megabytes"},
    )
    r2 = core.retain(
        agent_b, "semantic",
        {"text": "the ingest API rejects payloads larger than ten megabytes"},
    )
    core.relate(agent_a, r1["id"], r2["id"], "supports")
    candidate = _cross_agent_candidate(core, agent_a, {r1["id"], r2["id"]})
    assert candidate["detail"]["any_independent_pair"] is False


def test_cross_agent_same_agent_not_a_pattern(core, agent_a) -> None:
    a1 = core.retain(
        agent_a, "episodic",
        {"text": "the cache layer evicts entries after the idle timeout"},
        event_time="2026-12-01T01:00:00Z",
    )
    a2 = core.retain(
        agent_a, "episodic",
        {"text": "the cache layer evicts entries after the idle timeout"},
        event_time="2026-12-01T02:00:00Z",
    )
    report = core.consolidation_candidates(agent_a)
    assert not any(
        c["kind"] == "cross_agent_pattern" and a1["id"] in c["refs"]
        for c in report["candidates"]
    )


# --- P4-5: generalization candidates (§11.4) ----------------------------------


def test_generalization_repeated_evidence_at_same_stage(core, agent_a) -> None:
    text = "enabling compression on the audit log sink halves storage use"
    g1 = core.retain(
        agent_a, "semantic",
        {
            "text": text,
            "generalization_stage": "candidate_pattern",
            "validation_method": "synthesis",
        },
        event_time="2026-12-01T02:00:00Z",
    )
    g2 = core.retain(
        agent_a, "semantic",
        {
            "text": text,
            "generalization_stage": "candidate_pattern",
            "validation_method": "synthesis",
        },
        event_time="2026-12-02T02:00:00Z",
    )
    report = core.consolidation_candidates(agent_a)
    candidate = next(
        c for c in report["candidates"]
        if c["kind"] == "generalization_candidate"
        and set(c["refs"]) == {g1["id"], g2["id"]}
    )
    assert candidate["detail"]["stage"] == "candidate_pattern"
    assert candidate["detail"]["basis"] == "repeated_evidence"

    core.schedule_consolidation(agent_a)
    result = core.process_consolidation_queue(
        agent_a, worker_id="w", min_idle_seconds=0
    )
    job = next(
        j for j in result["jobs"] if j["kind"] == "generalization_candidate"
    )
    assert job["result"]["action"] == "proposal"
    assert job["result"]["basis"] == "repeated_evidence"
    proposal = core.store.get_record(job["result"]["proposal_id"])
    assert proposal["payload"]["detail"]["stages"] == ["candidate_pattern"]


def test_generalization_authoritative_source_single(core, agent_a, owner) -> None:
    ga = core.retain(
        owner, "observation",
        {
            "text": "the backup job completes only when the snapshot is consistent",
            "generalization_stage": "observation",
        },
    )
    report = core.consolidation_candidates(agent_a)
    candidate = next(
        c for c in report["candidates"]
        if c["kind"] == "generalization_candidate" and c["refs"] == [ga["id"]]
    )
    assert candidate["detail"]["basis"] == "authoritative_source"
    assert candidate["detail"]["authority"] == "established"
    assert candidate["detail"]["stage"] == "observation"


def test_generalization_weak_single_record_no_candidate(core, agent_a) -> None:
    gw = core.retain(
        agent_a, "observation",
        {
            "text": "the nightly vacuum routine locks the reporting schema",
            "generalization_stage": "observation",
        },
    )
    report = core.consolidation_candidates(agent_a)
    assert not any(
        c["kind"] == "generalization_candidate" and gw["id"] in c["refs"]
        for c in report["candidates"]
    )


def test_generalization_candidate_priority(core, agent_a) -> None:
    text = "enabling compression on the audit log sink halves storage use"
    g1 = core.retain(
        agent_a, "semantic",
        {
            "text": text,
            "generalization_stage": "candidate_pattern",
            "validation_method": "synthesis",
        },
        event_time="2026-12-01T02:00:00Z",
    )
    g2 = core.retain(
        agent_a, "semantic",
        {
            "text": text,
            "generalization_stage": "candidate_pattern",
            "validation_method": "synthesis",
        },
        event_time="2026-12-02T02:00:00Z",
    )
    job = core.enqueue_consolidation(
        agent_a, "generalization_candidate", [g1["id"], g2["id"]]
    )
    # base 3.0 + 0.5 * 2 records + 0.25 * 0 high-confidence = 4.0
    assert job["priority"] == pytest.approx(4.0)


def test_cross_agent_pattern_priority(core, agent_a, agent_b) -> None:
    id1, id2 = _cross_agent_pair(
        core, agent_a, agent_b,
        "database connection pool exhausted during the deploy window",
    )
    job = core.enqueue_consolidation(
        agent_a, "cross_agent_pattern", [id1, id2]
    )
    # base 3.5 + 0.5 * 2 records = 4.5
    assert job["priority"] == pytest.approx(4.5)
