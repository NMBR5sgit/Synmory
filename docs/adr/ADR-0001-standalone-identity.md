# ADR-0001 — UAMI is a standalone project

- Status: **Accepted**
- Date: 2026-12-01
- Phase: 0
- Supersedes: none

## Context

Earlier documents described an evolution of a separate existing project.
The v1.4 specification and implementation prompt replace that direction:
UAMI must have its own repository, codebase, configuration namespace
(`UAMI_DATA_DIR`), data environment, tests, release history, and roadmap.

## Decision

UAMI is implemented as an independent project in this repository.
No other project's source, repository structure, schemas, storage paths,
workflows, data, or running services are part of the UAMI implementation.

Reference material from other projects may be consulted only when
explicitly supplied. Any idea adopted must be recorded as a UAMI decision
with rationale; nothing is inherited by default.

## Alternatives considered

1. Evolve the earlier project in place — rejected: contradicts the v1.4
   project boundary and would mix identities, data, and workflows.
2. Fork the earlier project and rename — rejected: inherits assumptions,
   schema debt, and coupling the specification forbids.
3. Clean standalone implementation — chosen.

## Consequences

- Clean data model and naming from day one.
- No migration burden from unrelated schemas.
- All prior-project knowledge must be re-justified before use.
- Cross-project comparison must be explicit and owner-authorized.

## Compliance

Charter §Identity and §Hard boundaries; specification §0.1.
