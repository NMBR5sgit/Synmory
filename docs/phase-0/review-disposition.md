# Independent Review Disposition Log

Required by implementation prompt §4.1. Every external review finding gets
exactly one disposition: `accepted`, `accepted_with_modification`,
`deferred`, or `rejected`. A reviewer proposal is never treated as verified
fact.

## Source classification

| Class | Meaning |
|---|---|
| **Source-supported** | Verifiable against the current spec or primary standard |
| **Engineering judgment** | A design proposal; requires trade-off analysis |
| **Needs research** | Depends on current standards or implementation evidence |

## Log

The entries below are **owner-supplied specification changes** (v1.4 → v1.5),
not third-party reviews. They are recorded here because they change
normative requirements and must be traceable.

| ID | Finding | Class | Disposition | Rationale | Reflected in |
|---|---|---|---|---|---|
| IR-001 | UAMI must be a standalone project, not an AgentWiki continuation | source-supported | accepted | v1.5 §0.1 | ADR-0001, charter |
| IR-002 | Use UUIDv7 + per-client monotonic sequence | engineering judgment | accepted | RFC 9562 ordering; causal order needs sequence, not timestamps | ADR-0002, §12.4 tests |
| IR-003 | Add schema compatibility contract (semver, `required_features`, preserve unknown optionals, reject unknown majors) | engineering judgment | accepted | Prevents silent misinterpretation across mixed versions | ADR-0002, matrix |
| IR-004 | Derived records immutable; acyclic derivation DAG; transitive stale invalidation; reproducibility metadata | engineering judgment | accepted | Preserves lineage and prevents summary self-citation | matrix, risk register |
| IR-005 | Cross-boundary entity merges require a review proposal, never automatic | engineering judgment | accepted | Prevents merge-based poisoning | risk register, security tests |
| IR-006 | Retrieval must return permission-safe `retrieval_reason`, opaque scoped expansion handles, and cost telemetry | engineering judgment | accepted | Explainability without leaking restricted metadata | matrix, test plan |
| IR-007 | Expand availability state machine to separate auth/policy/schema/conflict/local-corruption blocks | engineering judgment | accepted | Distinct remediation paths; avoids false "offline" | matrix (Phase 2) |
| IR-008 | Add Phase 1.0 falsification slice before full Phase 1 | engineering judgment | accepted | Validates core assumptions before broad build-out | plan, implementation plan |
| IR-009 | Adversarial memory benchmark is a release gate | engineering judgment | accepted | Security is a first-class acceptance criterion | test plan, risk register |
| IR-010 | Deletion must reconcile tombstones, cryptographic erasure, derived invalidation, and backup replay | source-supported | accepted | Privacy obligations vs. retained history | matrix, risk register |
| IR-011 | Adopt provisional Phase 1 performance budgets | engineering judgment | accepted | Forces measurable baselines without invented claims | benchmarks.md |
| IR-012 | Defer third-party tunneling and A2A to later authorized phases | source-supported | accepted | Reduces Phase 2 attack surface | plan, matrix |
| IR-013 | Defer advanced impact analysis to Phase 3+ | engineering judgment | accepted | Keeps Phase 1 scope demonstrable | plan, matrix |

## Pending

No external AI or human review has been supplied yet. When one arrives, add
one row per finding with evidence and disposition before acting on it.
