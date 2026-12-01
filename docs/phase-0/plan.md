# Phase 0 Plan — Research and Workspace Assessment

Status: **in progress**. No product features are implemented during Phase 0.
Specification version: **v1.5**.

## Deliverables

| # | Deliverable | File | Status |
|---|---|---|---|
| 1 | Workspace assessment | this file | done |
| 2 | Capability matrix | `capability-matrix.md` | seeded (v1.5) |
| 3 | Current-phase assessment | below | done |
| 4 | Standards register (MCP revision + SDK) | `../../docs/standards.md` | seeded, unverified |
| 5 | Supporting standards register | `standards-research-register.md` | seeded |
| 6 | Competitor comparison | `competitor-comparison.md` | not started |
| 7 | Review disposition log | `review-disposition.md` | seeded |
| 8 | Architecture decision records | `../../docs/adr/` | 3 ADRs |
| 9 | Risk register | `risk-register.md` | seeded (v1.5) |
| 10 | Phase plan (1.0 → 1.1) | `implementation-plan.md` | seeded |
| 11 | Test plan | `test-plan.md` | seeded (v1.5) |
| 12 | Performance baseline plan | `../../docs/benchmarks.md` | targets recorded |
| 13 | Migration/compatibility plan | `implementation-plan.md` | seeded |

## Current-phase assessment

- No UAMI implementation existed before this repository was created.
- No UAMI data store, service, MCP endpoint, or adapter is running.
- Phase 0 is the only authorized phase (`OWNER_AUTHORIZATION.md`).
- There is no prior UAMI work to preserve or avoid interrupting.
- Owner decisions recorded: data root `H:\UAMI\data`; installers must
  prompt for the data directory (ADR-0003).

## Ordered work

1. Verify standards rows against primary sources; fill `docs/standards.md`
   with exact MCP revision, SDK package/version, transport behavior, date.
2. Research required topics in spec §4 (storage, security, retrieval,
   benchmarks, adapter hooks, competitor design).
3. Write the competitor comparison against Hindsight and current
   agent-memory systems.
4. Accept or revise ADR-0002 (stack) with evidence; add ADRs for the
   derivation-DAG model, retrieval contract, and service supervisor.
5. Finalize the capability matrix with a proposed location and phase for
   every requirement.
6. Finalize the implementation plan, including the Phase 1.0 falsification
   gate and Phase 1.1 scope.
7. Define the migration/compatibility and data-directory validation
   procedures.
8. Stop at the Phase 0 gate and request owner sign-off.

## Phase 0 exit criteria

- Every required deliverable exists and is internally consistent.
- Every external standard cited has a verified version and date.
- No open owner-level decision is silently assumed.
- No implementation beyond scaffolding has begun.

## What Phase 1 must prove first

Phase 1.0 is a falsification gate, not a demo. It must show that one host
with two real local agents can share a useful procedure end-to-end with
provenance, authority, crash-safe writes, boot-start service, automatic
adapter initialization, and a durable outbox tested against a mock
unavailable endpoint. If it fails, stop and rescope before Phase 1.1.
