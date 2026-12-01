# Standards Register (canonical)

Required by specification §13.2. This is the single authoritative record of
the MCP revision, SDK version, transport behavior, and verification date.
Re-verify at every phase gate and before any protocol-related upgrade.

**Status: Phase 0 — all rows unverified.** Do not code against a row until
its `Verified on` and `Source` fields are filled from the primary source.

## MCP

| Field | Value |
|---|---|
| Specification revision | **UNVERIFIED** (candidate: `2026-07-28`) |
| Verification date | — |
| Primary source | https://modelcontextprotocol.io/specification/ |
| Python SDK package | **TBD** (verify official package name) |
| Python SDK version | **UNVERIFIED** |
| Transport (Phase 1) | stdio |
| Transport (Phase 2) | Streamable HTTP |
| Authorization (Phase 2) | OAuth 2.1 per current MCP requirements |
| Known incompatibility | Do not assume older HTTP+SSE session behavior |

## Other contracts

| Contract | Candidate | Status | Notes |
|---|---|---|---|
| JSON Schema | 2020-12 | unverified | published interchange schemas |
| OpenAPI | 3.2.1 (claimed) | unverified | Phase 2; confirm tooling first |
| A2A | v1.0.0 (claimed) | deferred | requires documented use case |
| W3C PROV-O | current TR | unverified | export mapping only |
| SQLite | bundled with runtime | unverified | record exact version at Phase 1 |
| Windows service host | Managed service or supervisor | unverified | boot-start, no login |

## Re-verification policy

- At each phase gate: re-open the official source and update this file.
- Never silently keep a stale pin when a newer stable revision exists.
- Record the compatibility rationale for the selected revision.
- A protocol change without an updated row here is a release blocker.
