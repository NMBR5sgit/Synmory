# Phase 0 Plan — Research and Workspace Assessment

Status: **in progress**. No product features are implemented during Phase 0.

## Deliverables

| # | Deliverable | File | Status |
|---|---|---|---|
| 1 | Workspace assessment | this file + `capability-matrix.md` | in progress |
| 2 | Capability matrix | `capability-matrix.md` | seeded |
| 3 | Current-phase assessment | below | done |
| 4 | Standards research register | `standards-research-register.md` | seeded |
| 5 | Competitor comparison | `competitor-comparison.md` | not started |
| 6 | Architecture decision records | `../adr/` | seeded |
| 7 | Risk register | `risk-register.md` | seeded |
| 8 | Phase plan | `implementation-plan.md` | not started |
| 9 | Migration/compatibility plan | `implementation-plan.md` | not started |

## Current-phase assessment

- No UAMI implementation existed before this repository was created.
- No UAMI data store, service, MCP endpoint, or adapter is running.
- Phase 0 is the only authorized phase (`OWNER_AUTHORIZATION.md`).
- There is no prior UAMI work to preserve or avoid interrupting.

## Ordered work

1. Verify the 15 research references in the register; record exact
   versions and dates.
2. Research the required topics in spec §4 (MCP, storage, security,
   retrieval, benchmarks, adapter hooks).
3. Write the competitor comparison against Hindsight and current
   agent-memory systems.
4. Decide and record ADRs: language/runtime, storage backend, schema
   strategy, MCP transport layering, identity/authz model, sync design,
   packaging.
5. Produce the capability matrix with a proposed location for every
   unimplemented requirement.
6. Produce the implementation plan (dependency ordered, with milestones,
   tests, rollback) and test plan.
7. Define the migration/compatibility plan and the data-directory
   selection procedure.
8. Stop at the Phase 0 gate and request owner sign-off.

## Phase 0 exit criteria

- Every required deliverable exists and is internally consistent.
- Every external standard cited has a verified version and date.
- No open owner-level decision is silently assumed.
- No implementation beyond scaffolding has begun.
