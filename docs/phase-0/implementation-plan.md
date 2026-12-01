# Implementation Plan — status after Phase 1.0 slice

Dependency-ordered. Each milestone lands with tests and documentation.
Phase gates are owner-signed. Phase 1.1 and later remain **blocked**.

## M0 — Phase 0 closeout

| Step | Status |
|---|---|
| Verify standards rows | done for MCP, SDK, JSON Schema, SQLite |
| Competitor comparison | done (`competitor-comparison.md`) |
| Accept ADR-0002 | accepted for core; Windows boot-start row open |
| Finalize capability matrix | done (42 rows, evidence-linked) |
| Data-directory procedure | done (ADR-0003, `config.py`, `init`) |
| Migration/compatibility plan | done (`migration-plan.md`) |
| Owner signs Phase 0 | **pending** |

## M1 — Core skeleton — done

Envelope + JSON Schema 2020-12, UUIDv7, content hashes, revisions, authority
ladder, temporal fields, SQLite WAL + FULL, event log, unit tests.

## M2 — Relationships, retrieval, identity — done for Phase 1.0

Typed relations, one-hop traversal, FTS5 + exact tiers, local identity and
scope checks, search/get/history/relate with authorization tests.

## M3 — MCP and service — partially done

| Item | Status |
|---|---|
| MCP stdio over the core | done, 9 tools, real client test |
| Readiness state machine | done for local states |
| Windows boot-start install/uninstall | SYSTEM AtStartup task validated at cold boot (2026-12-01) |
| Diagnostics/admin CLI | status, doctor, outbox, host heartbeat |
| Contract tests against real MCP clients | MCP Python SDK client done; other clients pending |

## M4 — Reliability gates — partially done

| Item | Status |
|---|---|
| Crash/recovery at transaction | done (process kill, rollback) |
| Crash at checkpoint/index/backup | not done |
| Online backup + restore drill | not started |
| Multi-agent concurrency | outbox concurrency done; multi-process write contention not soaked |
| Cold boot / delayed volume | cold boot **proven** 2026-12-01; delayed/missing volume not tested |
| 24 h soak on real data root | not started |

## M5 — Adapters — partial

| Item | Status |
|---|---|
| Adapter descriptor + identity bootstrap | done |
| OpenCode adapter | configured; post-reboot `memory_status` verified |
| Hermes adapter | configured; post-reboot `mcp test` connected, 9 tools |
| Claude/Codex/Kiro adapters | Claude and Kiro verified post-reboot; Codex interactive session blocked by no credits |
| Real restart tests | OpenCode/Hermes/Claude/Kiro done; Codex pending account credits |

## Phase 1.1 scope (not started)

Ordered by risk:

1. Owner-present boot/service/adapter acceptance for 1.0.
2. Backup + restore drill (CM-32).
3. 24 h soak and WAL growth (CM-41).
4. Capture selection policy (CM-17) and evidence validation (CM-19).
5. Adversarial memory benchmark as a release gate (CM-35).
6. Deletion design (CM-24) — design only until privacy review.

## Deferred by v1.5

- Phase 2: authenticated remote transport, sync engine, conflict engine.
- Phase 3+: derived records, DAG staleness, reproducibility, entity merge
  review, deletion/erasure execution.
- Phase 4+: hybrid retrieval, consolidation, learning.
- Phase 5: broader adapter SDK, optional A2A.
- Phase 7: hardening, portability, third-party tunneling.

## Rollback strategy

- Every schema change is forward-migrated with a verified copy.
- Migrations run copy → verify → switch; the old copy is retained until
  health is confirmed.
- Feature flags gate any behavior that changes storage layout.
- A failed upgrade keeps the data root and reports the failure; it never
  initializes a replacement store.
