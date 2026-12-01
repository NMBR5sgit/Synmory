# Capability Matrix

Status legend: `complete` = implemented and test-evidenced · `partial` =
some behavior exists · `missing` = not implemented · `unknown` = not yet
assessed · `conflicting` = design conflict.

Because this is a new standalone project, every product requirement is
currently `missing`. Evidence column records only what actually exists.

| # | Requirement | Proposed location | Status | Evidence | Risk | Action | Phase |
|---|---|---|---|---|---|---|---|
| 1 | Shared record envelope | `src/uami/core/records` | missing | repo scaffold only | data-model churn | ADR + JSON Schema 2020-12 | 1 |
| 2 | Typed relationships | `src/uami/core/relations` | missing | — | traversal semantics | define vocabulary + direction | 1 |
| 3 | Temporal semantics | `src/uami/core/temporal` | missing | — | bitemporal correctness | define time fields | 1 |
| 4 | Authority ladder | `src/uami/core/authority` | missing | — | escalation | core-enforced, human-only `user_confirmed` | 1 |
| 5 | Provenance + revisions | `src/uami/core/history` | missing | — | history loss | append-only revisions | 1 |
| 6 | Identity, scopes, RBAC/ABAC | `src/uami/identity` | missing | — | leakage | core-enforced authorization | 1 |
| 7 | Canonical store | `src/uami/storage` | missing | — | corruption | backend ADR + durability config | 1 |
| 8 | Hybrid retrieval | `src/uami/retrieval` | missing | — | poor recall | progressive tiers | 1/4 |
| 9 | MCP stdio server | `src/uami/mcp` | missing | — | protocol drift | adapter behind contract | 1 |
| 10 | MCP tool contract | `docs/contracts/mcp` | missing | — | tool sprawl | 13 logical tools | 1 |
| 11 | Capture pipeline | `src/uami/capture` | missing | — | over-capture | deterministic filter first | 1 |
| 12 | Consolidation/learning | `src/uami/learning` | missing | — | ungrounded claims | evidence-linked, async | 3 |
| 13 | Windows boot service | `src/uami/service` | missing | — | boot dependency | managed service + recovery | 1 |
| 14 | Agent adapters | `adapters/` | missing | — | false auto-start claims | per-framework tested hooks | 1/5 |
| 15 | Offline outbox + sync | `src/uami/sync` | missing | — | data loss offline | durable spool, idempotency | 2 |
| 16 | Remote auth/TLS | `src/uami/remote` | missing | — | exposure | loopback-only until Phase 2 | 2 |
| 17 | Admin/diagnostics | `src/uami/admin` | missing | — | silent worker death | heartbeats + readiness | 1 |
| 18 | Backup/restore | `src/uami/backup` | missing | — | unverified backups | online backup + restore drill | 1 |
| 19 | Test suite | `tests/` | missing | — | unproven claims | unit→integration→soak | 1+ |
| 20 | Benchmarks | `bench/` | missing | — | fabricated numbers | reproducible harness | 4/7 |
| 21 | OpenAPI contract | `docs/contracts/openapi` | missing | — | drift | versioned spec | 2 |
| 22 | JSON Schema contracts | `schemas/` | missing | — | incompatible change | versioned schemas | 1 |
| 23 | Threat model | `docs/security/` | missing | — | unassessed risk | STRIDE-style + tests | 1 |
| 24 | Startup acceptance tests | `tests/startup/` | missing | — | release gate | cold boot + agent restart | 1 |
| 25 | 24h storage soak | `scripts/soak` | missing | — | untested durability | run on real data root | 1 |

This matrix is updated as work lands. A row moves to `complete` only when
the linked test has actually been run and its result recorded.
