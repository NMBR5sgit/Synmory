# Benchmarks and Performance Budgets

Required by specification §17.5. No measurements have been taken yet.
Nothing in this file is a claimed result.

## Status

- Reference profile: **not yet defined**
- Baseline: **not yet measured**
- All targets below are provisional engineering goals from spec §17.5.

## Reference hardware/software profile (to be filled)

| Field | Value |
|---|---|
| CPU | — |
| RAM | — |
| Disk / filesystem | — |
| OS build | — |
| Python version | — |
| SQLite version | — |
| Data root | — |

## Phase 1 provisional budgets

| Metric | Target | Observed | Date | Config |
|---|---|---|---|---|
| `memory_retain` p95 (durable local commit, excluding async semantic work) | < 50 ms | — | — | — |
| Warm `memory_context` p95 (exact/lexical path) | < 300 ms | — | — | — |
| Context hard deadline | 2 s → explicit `degraded_timeout` | — | — | — |
| `memory_retain` p50/p95/p99 | report all | — | — | — |
| `memory_context` p50/p95/p99, cold and warm | report all | — | — | — |

A timeout MUST return `degraded_timeout` with empty/partial context; it must
never imply that no relevant memory exists. Any relaxation of a target
requires an ADR and owner-visible justification.

## Required cost telemetry

Every `memory_context` response reports: tokens estimated/returned,
embedding calls, reranker calls, model/LLM calls, elapsed time.
Counts not applicable are zero, not omitted.

Every `memory_retain` response reports: bytes durably written, elapsed
commit time, embedding calls, model/LLM work **scheduled** (not completed).

## Evaluation suites (later phases)

LongMemEval, LoCoMo, BEAM/AMB or successors, plus internal and adversarial
corpora. Record dataset version, license, model, prompts, extraction
settings, retrieval configuration, judge, and hardware. Never compare
incompatible runs. Never present a competitor's published number as ours.
