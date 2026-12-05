# Benchmarks and Performance Budgets

Required by specification §17.5. Every number below was produced by
`synmory bench` on the machine described here. Nothing is copied from a
competitor or inferred.

## Reference profile

| Field | Value |
|---|---|
| CPU | not captured by the harness (gap) |
| RAM | not captured by the harness (gap) |
| Disk / filesystem | local fixed NTFS (`H:` fixed drive, write probe passed; `HPE MB012000JWDFD HPD4`, 12 TB **internal SATA HDD** — ADR-0004 amendment 2026-12-02 corrected the earlier "external USB" misidentification) |
| OS build | Windows 11 `10.0.26300` |
| Python | 3.13.15 |
| SQLite | 3.50.4 |
| Journal | WAL, `synchronous=FULL` |
| Data root | owner-selected `SYNMORY_DATA_DIR` (bench used a scratch subdirectory) |
| Run date | 2026-12-01 |
| Iterations | 100 |

**Known gap:** CPU model and RAM are not recorded yet. The harness must add
them before this table is used for cross-machine comparison.

## Phase 1 baseline (measured)

Command: `python -m synmory bench --data-dir <scratch> --iterations 100`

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

## 2026-12-02 re-measurement (Phase 1.1, Section 3)

Re-running the same bench on 2026-12-02 during the 24 h soak work:

| Metric | p50 | p95 | p99 | max | Target | Result |
|---|---|---|---|---|---|---|
| `memory_retain` fresh root, 100 iters | 23.22 ms | 50.65 ms | 75.37 ms | 85.84 ms | p95 < 50 ms | **miss** |
| `memory_retain` loaded root, 100 iters | 36.13 ms | 67.20 ms | 72.14 ms | 85.57 ms | p95 < 50 ms | **miss** |
| `memory_context` loaded root, 100 iters | 153.84 ms | 249.73 ms | 342.32 ms | 344.09 ms | p95 < 300 ms | pass |

**The Phase 1 baseline of 5.054 ms does not reproduce on this volume on
2026-12-02.** Instrumented cause (full measurements in ADR-0004):

- **Correction (2026-12-02, ADR-0004 amendment):** this list originally said
  `H:` was an "external USB hard disk" (`HGST TOURO Mobile`). That was wrong.
  `H:` is an **internal SATA spinning drive** (`HPE MB012000JWDFD HPD4`, 12 TB,
  `BusType=SATA`, `MediaType=HDD`); the HGST TOURO USB disk is actually
  volume `U:`. The environmental conclusion is unchanged.
- A single durable write + WAL fsync (`synchronous=FULL`) on this volume
  measures 20–60 ms; an empty durable commit costs 0 ms, so there is no hidden
  overhead — the cost is the SATA HDD's spindle/flush latency.
- The 2026-12-02 three-device identical-data benchmark
  (`docs/benchmarks/three-device-2026-12-02.md`) quantifies this: on the same
  39-record store, `H:` (SATA HDD) measures retain/search/context p95 of
  34.50 / 162.14 / 437.82 ms vs 3.54–5.02 / 18.53–25.14 / 51.58–59.91 ms on two
  internal SSDs (NVMe and SATA SSD) — both SSDs clear the §17.5 budgets.
- `memory_retain` performs two durable commits (write + telemetry); the
  telemetry commit records the true elapsed commit time (required cost metric),
  so it is intentionally kept separate.

**Decision:** per ADR-0004, the CM-41 24 h soak gate is scoped to durability;
the CM-36 latency budget is reported as an advisory on this volume and remains
validated only on local fixed media. To re-validate on the reference class,
re-run this bench on a local fixed SSD (e.g. `C:`, where `os.fsync` ≈ 2 ms).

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
