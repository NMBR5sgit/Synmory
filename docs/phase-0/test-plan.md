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

## Executed evidence — Phase 1.0 (2026-12-01)

Environment: Windows 11 `10.0.26300`, Python 3.13.15, SQLite 3.50.4,
`mcp 2.3.0`, `pytest 9.2.0`, `jsonschema 4.26.0`, WAL +
`synchronous=FULL`.

Command: `python -m pytest`
Result: **99 passed in 10.64 s**.

| Suite | File | What ran |
|---|---|---|
| UUIDv7 | `test_ids.py` | version/variant, uniqueness, monotonicity, clock stall and rollback |
| Schema | `test_schema.py` | round trip, tamper detection, major/feature rejection, unknown field preservation, published schema equality |
| Authority | `test_authority.py` | agent ceiling, human-only confirmation, no lowering, terminal states |
| Config | `test_config.py` | no fallback, absolute path, write probe, layout |
| Core | `test_core.py` | retain/get/revise/history, idempotency, conflicts, relations, namespace and private isolation, ungranted-namespace write denial |
| Retrieval | `test_retrieval.py` | three tiers, budget, deadline degradation, handle binding/expiry/opacity, periodic purge, reason safety |
| Outbox | `test_outbox.py` | atomic commit, reopen, corrupt-tail quarantine, counter mismatch, idempotent ack, 80-thread concurrency |
| Crash | `test_crash.py` | abrupt interpreter kill keeps acknowledged write; uncommitted write rolls back; reopen preserves history/relations |
| Multi-process | `test_multiprocess.py` | three OS processes commit 30 records to one WAL store; chain and FTS stay consistent |
| Service | `test_service.py` | readiness after recovery, 12 states, corruption blocks readiness, heartbeat, stop file |
| MCP | `test_mcp.py` | real stdio subprocess: initialize, tools/list (9), retain, search, handle expansion, status, structured error |
| E2E | `test_e2e.py` | agent A procedure → agent B retrieval/application, 19 checks |
| Performance | `test_perf.py` | retain p95 < 50 ms, context p95 < 300 ms (20 iterations) |
| Adapters | `test_adapter_cli.py` | 6 framework descriptors; OpenCode/Kiro JSON fragments, Codex TOML parses, Claude/Hermes commands |
| Readiness gate | `scripts/acceptance/readiness_gate.py` | corrupt scratch outbox + real MCP stdio client: retain refused `service_not_ready`, status `ready: false`, `SYNC_BLOCKED_LOCAL_CORRUPTION` (7/7) |
| Cold boot | `scripts/acceptance/post_reboot_check.py` | 13/13 after a real reboot; SYSTEM task ran at boot; fresh `ONLINE_READY` host; OpenCode/Hermes/Claude/Kiro reconnected |
| Benchmark | `synmory bench --iterations 100` | recorded in `docs/benchmarks.md` |

### Not yet executed (do not count as passing)

- Machine-level power loss (clean cold boot is proven).
- Interactive Codex session call (`memory_status`); blocked by no Codex credits.
- Backup restore drill.
- 24 h soak.
- Adversarial memory corpus.

