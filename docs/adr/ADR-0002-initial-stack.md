# ADR-0002 — Initial stack candidate (pending validation)

- Status: **Proposed** — not binding until Phase 0 research confirms it
- Date: 2026-12-01
- Phase: 0
- Supersedes: none

## Context

Phase 1 needs a local-first, single-host canonical memory service with an
MCP interface, transactional storage, full-text search, crash recovery,
and a Windows boot-start supervisor. The specification forbids assuming
SQLite is right for every medium and forbids heavyweight infrastructure
without evidence.

## Candidate decision (to validate)

- **Language/runtime:** Python 3.12+ (available: 3.15, 3.14, 3.13, 3.12).
  Rationale: fast delivery, mature SQLite and MCP libraries, easy Windows
  service packaging.
- **Canonical store:** SQLite with WAL on a verified local filesystem,
  one write-owning service process, explicit `synchronous` policy.
- **Lexical search:** SQLite FTS5 (BM25-capable) as the first retrieval
  tier.
- **Transport:** MCP stdio for local agents in Phase 1; authenticated
  Streamable HTTP only in Phase 2, behind a transport adapter.
- **Service host:** Windows service (or documented equivalent supervisor)
  with automatic start and bounded restart.
- **Data root:** owner-selected `UAMI_DATA_DIR`, separate from binaries.

## Evidence required before acceptance

1. Verified MCP spec revision and Python SDK version (register rows 1–4).
2. SQLite WAL behavior on the actual chosen filesystem (local NTFS).
3. Measured `synchronous=FULL` vs `NORMAL` durability/latency trade-off.
4. Confirmation that Windows service auto-start works with no login.
5. Confirmation that FTS5 is available in the target Python build.
6. A storage abstraction that keeps a future PostgreSQL backend possible.

## Alternatives considered

- **PostgreSQL from day one** — deferred: operational weight not justified
  for a single-host local-first start; keep the interface open.
- **Markdown/files as canonical** — rejected: not machine-native, weak
  transactional guarantees, poor concurrent-write behavior.
- **Embedded document DB (e.g. LMDB-based)** — no FTS5/BM25 equivalent
  without extra components; higher integration cost.
- **Vector DB first** — rejected: embeddings are optional and selective,
  not a foundation.

## Consequences if accepted

- Fast local iteration and simple backup story.
- Must enforce single-writer ownership and monitor WAL growth.
- Must refuse unsupported network filesystems rather than downgrade.
- Must keep storage behind an interface to allow a later backend.
