# Capability Matrix

Status legend: `complete` = implemented and test-evidenced · `partial` =
some behavior exists · `missing` = not implemented · `unknown` = not yet
assessed · `conflicting` = design conflict.

New standalone project: every product requirement is currently `missing`.
Evidence records only what actually exists.

| ID | Requirement | Proposed location | Status | Evidence | Risk | Action | Phase |
|---|---|---|---|---|---|---|---|
| CM-01 | Shared record envelope | `src/uami/core/records` | missing | scaffold only | model churn | JSON Schema 2020-12 | 1.0 |
| CM-02 | UUIDv7 record + operation IDs | `src/uami/core/ids` | missing | — | ordering bugs | RFC 9562 generator + tests | 1.0 |
| CM-03 | Per-client monotonic sequence | `src/uami/sync/sequence` | missing | — | duplicate/lost ops | durable counter, atomic commit | 1.0/2 |
| CM-04 | Schema compatibility contract | `schemas/`, `src/uami/core/schema` | missing | — | silent misinterpretation | semver + `required_features` | 1.0 |
| CM-05 | Append-only revisions | `src/uami/core/history` | missing | — | history loss | immutable revisions | 1.0 |
| CM-06 | Provenance / attribution | `src/uami/core/provenance` | missing | — | forged origin | signed actor + operation | 1.0 |
| CM-07 | Authority ladder enforcement | `src/uami/core/authority` | missing | — | escalation | human-only `user_confirmed` | 1.0 |
| CM-08 | Typed relationships + ≤1-hop authorized traversal | `src/uami/core/relations` | missing | — | leakage via edges | vocabulary + authz on traversal | 1.0 |
| CM-09 | Temporal semantics | `src/uami/core/temporal` | missing | — | bitemporal errors | event/record/validity fields | 1.0 |
| CM-10 | Canonical store (SQLite WAL candidate) | `src/uami/storage` | missing | — | corruption | backend ADR + durability config | 1.0 |
| CM-11 | Local MCP stdio server | `src/uami/mcp` | missing | — | protocol drift | transport adapter | 1.0 |
| CM-12 | MCP tool contract (13 logical tools) | `docs/contracts/mcp` | missing | — | tool sprawl | versioned schemas | 1.0 |
| CM-13 | Exact + lexical retrieval | `src/uami/retrieval` | missing | — | poor recall | FTS5/BM25 first tier | 1.0 |
| CM-14 | Permission-safe retrieval reason | `src/uami/retrieval/reason` | missing | — | metadata leak | neutral explanation object | 1.0 |
| CM-15 | Opaque authorization-bound expansion handles | `src/uami/retrieval/handles` | missing | — | auth bypass | scoped, expiring, resolvable via `memory_get` | 1.0 |
| CM-16 | Operation cost telemetry | `src/uami/telemetry` | missing | — | unmeasured cost | tokens/embeddings/rerank/LLM/time | 1.0 |
| CM-17 | Capture pipeline (selective) | `src/uami/capture` | missing | — | over-capture | deterministic filter | 1.1 |
| CM-18 | Identity, scopes, RBAC/ABAC | `src/uami/identity` | missing | — | leakage | core-enforced authz | 1.1 |
| CM-19 | Evidence validation | `src/uami/core/validation` | missing | — | ungrounded claims | validation events | 1.1 |
| CM-20 | Immutable derived records + acyclic derivation DAG | `src/uami/learning/dag` | missing | — | circular lineage | DAG check + canonical-root path | 3 |
| CM-21 | Transitive stale invalidation | `src/uami/learning/staleness` | missing | — | stale-as-current | dependency fingerprints | 3 |
| CM-22 | Reproducibility metadata (`exact`/`best_effort`/`lost`) | `src/uami/learning/repro` | missing | — | unreproducible claims | pipeline/model/input refs | 3 |
| CM-23 | Entity merge review proposals | `src/uami/learning/entity` | missing | — | poisoning | cross-boundary merge blocked | 3 |
| CM-24 | Deletion tombstones + erasure + backup replay | `src/uami/privacy` | missing | — | privacy breach | deletion ledger | 1.1/3 |
| CM-25 | Windows boot-start service + readiness | `src/uami/service` | missing | — | boot dependency | managed service, not-ready until recovered | 1.0 |
| CM-26 | Automatic adapter initialization | `adapters/` | missing | — | false auto-start | per-framework restart tests | 1.0 |
| CM-27 | Durable outbox (tested with mock offline endpoint) | `src/uami/sync/outbox` | missing | — | lost writes | atomic seq+entry+hash | 1.0 |
| CM-28 | Expanded availability state machine (12 states) | `src/uami/sync/state` | missing | — | masked failures | distinct blocked states | 2 |
| CM-29 | Authenticated remote transport + TLS | `src/uami/remote` | missing | — | exposure | loopback-only until Phase 2 | 2 |
| CM-30 | Incremental sync + conflict handling | `src/uami/sync` | missing | — | divergence | checkpoints, no global LWW | 2 |
| CM-31 | Admin/diagnostics | `src/uami/admin` | missing | — | silent worker death | heartbeats + readiness | 1.1 |
| CM-32 | Backup/restore + restore drill | `src/uami/backup` | missing | — | unverified backups | online backup API | 1.1 |
| CM-33 | Test suite | `tests/` | missing | — | unproven claims | unit→integration→soak | 1.0+ |
| CM-34 | Phase 1.0 end-to-end falsification slice | `tests/e2e` | missing | — | unvalidated assumptions | published transcript | 1.0 |
| CM-35 | Adversarial memory security benchmark (release gate) | `bench/adversarial` | missing | — | poisoning/leak | attacker corpus + regression | 1.1+ |
| CM-36 | Provisional performance budgets | `docs/benchmarks.md` | missing | targets only | unmeasured claims | reference profile + baseline | 1.0 |
| CM-37 | OpenAPI contract | `docs/contracts/openapi` | missing | — | drift | versioned spec | 2 |
| CM-38 | JSON Schema contracts | `schemas/` | missing | — | incompatible change | versioned schemas | 1.0 |
| CM-39 | Threat model | `docs/security/` | missing | — | unassessed risk | STRIDE-style + tests | 1.0 |
| CM-40 | Startup lifecycle acceptance tests | `tests/startup/` | missing | — | release gate | cold boot + agent restart | 1.0 |
| CM-41 | 24 h storage soak + crash/concurrency | `scripts/soak` | missing | — | untested durability | run on real data root | 1.1 |
| CM-42 | Advanced impact analysis | `src/uami/impact` | missing | — | scope creep | explicitly deferred | 3+ |

A row moves to `complete` only when the linked test has actually been run
and its result recorded. Advanced impact analysis is deferred by v1.5.
