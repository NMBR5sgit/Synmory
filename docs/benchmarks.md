# Benchmarks and Performance Budgets

Required by specification §17.5. Every number below was produced by
`uami bench` on the machine described here. Nothing is copied from a
competitor or inferred.

## Reference profile

| Field | Value |
|---|---|
| CPU | not captured by the harness (gap) |
| RAM | not captured by the harness (gap) |
| Disk / filesystem | local fixed NTFS (`H:` fixed drive, write probe passed) |
| OS build | Windows 11 `10.0.26300` |
| Python | 3.13.15 |
| SQLite | 3.50.4 |
| Journal | WAL, `synchronous=FULL` |
| Data root | owner-selected `UAMI_DATA_DIR` (bench used a scratch subdirectory) |
| Run date | 2026-12-01 |
| Iterations | 100 |

**Known gap:** CPU model and RAM are not recorded yet. The harness must add
them before this table is used for cross-machine comparison.

## Phase 1 baseline (measured)

Command: `python -m uami bench --data-dir <scratch> --iterations 100`

| Metric | p50 | p95 | p99 | max | Target | Result |
|---|---|---|---|---|---|---|
| `memory_retain` durable commit | 4.999 ms | **5.054 ms** | 10.977 ms | 49.987 ms | p95 < 50 ms | pass |
| `memory_context` warm exact/lexical | 23.966 ms | **24.976 ms** | 29.100 ms | 30.015 ms | p95 < 300 ms | pass |

Interpretation, stated conservatively:

- The retain budget covers the durable local commit only. Asynchronous
  semantic extraction, embedding, and consolidation do not exist in Phase
  1.0, so no such work is hidden inside this number.
- The single 49.987 ms retain sample is an outlier just under the *p95*
  target. It is not a p95 breach, but it shows the margin is real and must
  be watched as the store grows.
- Context latency is dominated by SQLite queries plus per-call telemetry
  persistence; it is far inside the 300 ms budget at this corpus size.
- These numbers are not extrapolated to larger corpora. A 24 h soak and a
  larger-corpus run are still required (`CM-41`).

## Budget rules

- A timeout must return `degraded_timeout` with empty/partial context; it
  must never imply that no relevant memory exists.
- Any relaxation of a target requires an ADR and owner-visible justification.
- Report p50/p95/p99, cold and warm behavior, and contention. Do not claim a
  target is met without executed evidence.

## Required cost telemetry (implemented)

Every `memory_context` response reports tokens estimated/returned, embedding
calls, reranker calls, model/LLM calls, and elapsed time. Counts that do not
apply are `0`, never omitted.

Every `memory_retain` response reports bytes durably written, elapsed commit
time, embedding calls, and model/LLM work **scheduled** (empty list in Phase
1.0). No model work is performed or implied.

## Not yet measured

- Cold-start first-query latency.
- Multi-writer contention beyond the 80-operation outbox concurrency test.
- 24 h soak, WAL growth, and checkpoint behavior on the production data root.
- Recall/precision against LongMemEval, LoCoMo, BEAM/AMB (later phases).
- Adversarial memory corpus (release gate, Phase 1.1+).
