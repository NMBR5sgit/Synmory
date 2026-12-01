# Test Plan (working draft)

A capability is not complete until a test has actually run and its result
is recorded. This file will grow into concrete commands per suite.

## Suites

| Suite | Purpose | Gate |
|---|---|---|
| Unit | Domain logic, schemas, IDs, authority, temporal rules | every commit |
| Property-based | IDs, revisions, relationship invariants, sync idempotency | every commit |
| Integration | Transactions, storage, MCP initialize/tools-call | every commit |
| Contract | MCP tool schemas, OpenAPI, JSON Schema | before release |
| Authorization/privacy | Scope isolation across read/search/graph/summary/count | before release |
| Concurrency | Multi-agent writes, busy handling, checkpoint behavior | before release |
| Crash/recovery | Kill during write/checkpoint/index/consolidation/backup | before release |
| Offline/sync | Durable outbox, reconnect, duplicate replay, revocation | Phase 2 |
| Migration/backup | Upgrade/restore preserves counts, hashes, history | before release |
| Startup lifecycle | Cold boot, service failure, agent restart, host unavailable | Phase 1 gate |
| Storage soak | ≥24h on the real data root and medium | Phase 1 gate |
| Benchmark | LongMemEval/LoCoMo/internal corpora | Phase 4/7 |
| Performance | p50/p95/p99 latency, resource use | before release |

## Mandatory invariants

- No lost committed writes under tested crash and power-loss conditions.
- Queued remote writes survive client restart and power loss.
- No false acknowledgement when the local spool cannot be durable.
- No duplicate memory from retries.
- No agent self-promotion to `user_confirmed`.
- No restricted-data leakage through derived outputs.
- No hidden fallback database.
- No data loss on upgrade or uninstall.
- No silent worker failure.
- No instruction execution from retrieved content.

## Evidence format

Each result records: environment, versions, workload, duration, command,
and outcome. Failures preserve logs and get a regression test.
