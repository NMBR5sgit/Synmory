# Synmory Project Charter

Binding constraints for this repository. Derived from the UAMI Master
Technical Specification **v1.5** and Master Implementation Prompt **v1.5**.

## Identity

Synmory is a **standalone** project. It has its own repository, codebase,
configuration namespace (`SYNMORY_DATA_DIR`), data environment, tests, release
history, and roadmap. It is not a rename, branch, continuation, or
replacement of any other project.

**Naming.** Synmory was previously named **UAMI** (Unified Agent Memory
Infrastructure). The 2026-12-01 change was branding only. The 2026-12-02
identity migration completed the rename: the `synmory` package and CLI, the
MCP server `synmory`, `SYNMORY_*` environment variables, `synmory.db`, and
the "Synmory Memory Host" startup task are the current identity. Transitional
test-installation details remain: the `H:\UAMI\data` data root, the
repository folder name, and the specification artifact names above.
Historical documents keep UAMI where they record what happened.

## Hard boundaries

1. **No AgentWiki coupling.** AgentWiki source, repository structure,
   schemas, storage paths, workflows, data, and services are out of scope.
   Reference material may be used only when separately supplied and only
   as ideas, with any adoption recorded as a Synmory decision.
2. **One authoritative logical memory environment.** No per-agent
   authoritative databases. Clients are thin.
3. **Remote by service, never by shared database files.** Remote clients
   never open canonical database files.
4. **Evidence before assertion.** Memory type, authority, confidence,
   importance, freshness, and relevance are separate values.
5. **History is not disposable.** Updates append revisions or superseding
   records; rejected and superseded records remain retrievable.
6. **No authority escalation.** Only an authorized human action may set
   `user_confirmed`.
7. **Retrieved memory is untrusted data.** Never privileged instruction.
8. **Local-first Phase 1.** No LAN, VPN, tunnel, or public exposure before
   the authorized remote phase. Third-party tunneling is deferred to
   Phase 7; A2A requires a documented use case in a later phase.
9. **No silent fallback.** Never create or switch to an empty store; fail
   visibly and preserve data.
10. **No mandatory heavyweight dependency.** No required GPU, embedding
    model, vector database, cloud provider, or LLM provider.
11. **Boot-start and agent-start are mandatory** for the host service,
    MCP server, and every supported adapter.
12. **Honest reporting.** A capability is complete only with executed-test
    evidence. Independent reviews are dispositioned, never obeyed blindly.

## Data-model invariants (v1.5)

- Record and operation IDs use **UUIDv7** (RFC 9562); each client carries a
  durable monotonic sequence for causal ordering. UUIDv7 timestamps are not
  a substitute for causal order, and clock rollback must not reuse a
  sequence.
- Published schemas follow semver. Minor versions are additive; consumers
  preserve unknown optional fields and unknown relationship types;
  records declare non-optional capabilities in `required_features`;
  unsupported required features and unknown major versions fail safely.
- **Committed derived records are immutable.** Corrections create new
  revisions with explicit lineage. The derivation dependency graph is
  acyclic, retains a path to canonical evidence, and propagates stale
  invalidation transitively. Each derived record records reproducibility
  (`exact`, `best_effort`, `lost`).
- Entity merges crossing agent, namespace, scope, or authority boundaries
  require an auditable `merge_proposal` review; they are never automatic.
- Deletion reconciles tombstones, cryptographic erasure where available,
  derived-record invalidation, and deletion replay against restored
  backups. Never claim complete erasure while recoverable copies remain.

## Data boundary

- Canonical persistent data lives under the owner-selected `SYNMORY_DATA_DIR`.
- Application binaries and data are separate.
- SQLite WAL must never live on SMB/NFS or another unsupported filesystem.
- Temporary caches may live outside the root only where platform
  conventions require it, and must never become authoritative stores.

## Engineering defaults

- Prefer the simplest design that meets reliability requirements.
- Deterministic code first; models only where they add measurable value.
- Add dependencies only with a recorded justification.
- Small reviewable increments; tests with each feature.
- Every design change gets an ADR with alternatives and compatibility
  impact.
- Provisional performance budgets are measured, reported, or relaxed by ADR
  — never silently dropped.
