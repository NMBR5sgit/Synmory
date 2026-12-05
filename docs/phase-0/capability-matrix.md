# Capability Matrix

Status legend: `complete` = implemented and test-evidenced · `partial` =
some behavior exists, evidence limited · `missing` = not implemented ·
`deferred` = explicitly out of the authorized phase.

Evidence refers to the test file that actually ran. All 99 tests passed on
2026-12-01 (Python 3.13.15, SQLite 3.50.4).

Summary: **20 complete · 9 partial · 13 missing/deferred (later phase)**.

| ID | Requirement | Location | Status | Evidence | Risk | Phase |
|---|---|---|---|---|---|---|
| CM-01 | Shared record envelope | `src/synmory/schema.py` | complete | `tests/test_schema.py` | model churn | 1.0 |
| CM-02 | UUIDv7 record + operation IDs | `src/synmory/ids.py` | complete | `tests/test_ids.py` | ordering bugs | 1.0 |
| CM-03 | Per-client monotonic sequence | `src/synmory/outbox.py` | complete | `tests/test_outbox.py` (80 threads) | duplicate/lost ops | 1.0 |
| CM-04 | Schema compatibility contract | `schema.py` | complete | `test_schema.py` (major/feature rejection, optionals preserved) | silent misinterpretation | 1.0 |
| CM-05 | Append-only revisions | `core.py`, `storage.py` | complete | `test_core.py`, `test_crash.py` | history loss | 1.0 |
| CM-06 | Provenance / attribution | `core.py`, envelope | complete | `test_core.py`, e2e provenance check | forged origin | 1.0 |
| CM-07 | Authority ladder enforcement | `authority.py` | complete | `test_authority.py`, `test_core.py` | escalation | 1.0 |
| CM-08 | Typed relationships + ≤1-hop authorized traversal | `core.py`, `storage.py` | complete | `test_core.py` | leakage via edges | 1.0 |
| CM-09 | Temporal semantics | envelope fields | partial | fields stored and returned; no bitemporal query helpers | bitemporal errors | 1.0/3 |
| CM-10 | Canonical store (SQLite WAL + FULL) | `storage.py` | complete | `test_core.py`, `test_crash.py`, `test_multiprocess.py`, ADR-0002 | corruption | 1.0 |
| CM-11 | Local MCP stdio server | `mcp_server.py` | complete | `test_mcp.py` (real subprocess) | protocol drift | 1.0 |
| CM-12 | MCP tool contract (13 logical tools) | `docs/contracts/mcp.md` | partial | 9 tools implemented and tested; 4 documented as absent | tool sprawl | 1.0+ |
| CM-13 | Exact + lexical retrieval | `retrieval.py` | complete | `test_retrieval.py`, bench | poor recall | 1.0 |
| CM-14 | Permission-safe retrieval reason | `retrieval.py` | complete | `test_retrieval.py` (private record absent) | metadata leak | 1.0 |
| CM-15 | Opaque, actor-bound expansion handles | `retrieval.py` | complete | `test_retrieval.py` (binding, expiry, opacity) | auth bypass | 1.0 |
| CM-16 | Operation cost telemetry | `retrieval.py`, `core.py` | complete | `test_retrieval.py` | unmeasured cost | 1.0 |
| CM-17 | Automatic capture pipeline | — | missing | retain is explicit only | over-capture | 1.1 |
| CM-18 | Identity, scopes, RBAC/ABAC | `identity.py` | partial | local actor model + namespace/scope checks; no remote auth or policy engine | leakage | 1.0/2 |
| CM-19 | Evidence validation workflow | evidence refs only | partial | refs stored; no validation event workflow | ungrounded claims | 1.1 |
| CM-20 | Immutable derived records + acyclic DAG | — | missing | not implemented | circular lineage | 3 |
| CM-21 | Transitive stale invalidation | — | missing | not implemented | stale-as-current | 3 |
| CM-22 | Reproducibility metadata | — | missing | not implemented | unreproducible claims | 3 |
| CM-23 | Entity merge review proposals | — | missing | not implemented | poisoning | 3 |
| CM-24 | Deletion tombstones + erasure + backup replay | — | missing | not implemented; docs state this plainly | privacy breach | 1.1/3 |
| CM-25 | Boot-start service + readiness | `service.py`, `scripts/service` | complete | SYSTEM AtStartup task ran at cold boot (last run 13:23:17 after boot 13:22:49); SYSTEM-owned host `ONLINE_READY`; readiness gate 7/7 | boot dependency | 1.0 |
| CM-26 | Automatic adapter initialization | `cli.py`, `adapters/` | partial | descriptors for 6 labels; OpenCode/Hermes/Claude/Kiro reconnected after reboot; **Codex interactive session blocked by no credits** | false auto-start | 1.0 |
| CM-27 | Durable outbox + mock offline endpoint | `outbox.py` | complete | `test_outbox.py`, `demo.py` | lost writes | 1.0 |
| CM-28 | Expanded availability machine (12 states) | `service.py` | partial | all states defined; only local transitions exercised | masked failures | 2 |
| CM-29 | Authenticated remote transport + TLS | — | deferred | no listener by design | exposure | 2 |
| CM-30 | Incremental sync + conflict handling | — | deferred | outbox only | divergence | 2 |
| CM-31 | Admin/diagnostics | `cli.py`, heartbeat | partial | status/doctor/outbox/host health; no watchdog | silent worker death | 1.1 |
| CM-32 | Backup/restore + restore drill | — | missing | manual procedure documented only | unverified backups | 1.1 |
| CM-33 | Test suite | `tests/` | complete | 99 passed in 10.64 s | unproven claims | 1.0 |
| CM-34 | Phase 1.0 end-to-end slice | `demo.py`, `test_e2e.py` | partial | memory/retrieval/authority/outbox legs pass; readiness 7/7; cold boot 13/13; Codex interactive restart blocked by credits | unvalidated assumptions | 1.0 |
| CM-35 | Adversarial memory benchmark | — | missing | release gate, later phase | poisoning/leak | 1.1+ |
| CM-36 | Provisional performance budgets | `bench.py`, `docs/benchmarks.md` | complete | 100-iteration baseline within targets | unmeasured claims | 1.0 |
| CM-37 | OpenAPI contract | — | deferred | Phase 2 | drift | 2 |
| CM-38 | JSON Schema contracts | `schemas/` | complete | exported + equality-tested | incompatible change | 1.0 |
| CM-39 | Threat model | `docs/security/threat-model.md` | complete | written with residual gaps | unassessed risk | 1.0 |
| CM-40 | Startup lifecycle acceptance | `tests/test_crash.py`, `test_service.py` | partial | process kill/reopen proven; cold boot proven 2026-12-01; machine-level power loss not run | release gate | 1.0 |
| CM-41 | 24 h storage soak + crash/concurrency | — | missing | concurrency tested, soak not run | untested durability | 1.1 |
| CM-42 | Advanced impact analysis | — | deferred | explicitly deferred by v1.5 | scope creep | 3+ |

A row moves to `complete` only when the linked test has actually run and its
result is recorded. Nothing above is inferred from design intent.
