# Implementation Plan (draft)

Dependency-ordered. Each milestone lands with tests and documentation.
Phase gates are owner-signed; nothing here authorizes starting a later
phase.

## M0 — Phase 0 closeout

1. Verify standards register rows against primary sources.
2. Write competitor comparison (Hindsight and current agent-memory systems).
3. Accept/adjust ADR-0002 after evidence.
4. Finalize capability matrix with proposed locations.
5. Define data-directory selection and validation procedure.
6. Produce migration/compatibility plan and Phase 1 checklist.
7. Owner signs the Phase 0 gate.

## M1 — Core skeleton

1. `records` envelope + JSON Schema 2020-12 package.
2. ID generation, content hashes, revision model.
3. Authority ladder + human-only `user_confirmed` enforcement.
4. Temporal fields and validity intervals.
5. Storage interface + SQLite adapter (WAL, busy timeout, transactions).
6. Event/history append log.
7. Unit + property tests.

## M2 — Relationships, retrieval, identity

1. Typed relationship records and traversal.
2. FTS5 index + incremental update + rebuild.
3. Identity, scopes, RBAC/ABAC at the core.
4. Search/get/history/relate operations with authorization tests.

## M3 — MCP and service

1. MCP stdio server over the core (13 logical tools, versioned schemas).
2. Service host with readiness state machine.
3. Windows boot-start install/uninstall/upgrade scripts.
4. Diagnostics and admin CLI.
5. Contract tests against real MCP clients.

## M4 — Reliability gates

1. Crash/recovery tests at transaction, checkpoint, index, backup.
2. Online backup + restore drill.
3. Concurrency tests (multi-agent).
4. Startup lifecycle acceptance (cold boot, failure, delayed volume).
5. 24h storage soak on the real data root.

## M5 — Adapters (Phase 1 subset)

1. Adapter interface + identity bootstrap + durable client state.
2. First adapters using native startup hooks; real restart tests.
3. Document framework limitations and fallbacks honestly.

## Deferred

- Phase 2: authenticated remote transport, sync engine, outbox.
- Phase 3+: expanded cognitive memory, learning engine, benchmarks.

## Rollback strategy

- Every schema change is forward-migrated with a verified backup.
- Migrations run copy → verify → switch; the old copy is retained until
  health is confirmed.
- Feature flags gate any behavior that changes storage layout.
