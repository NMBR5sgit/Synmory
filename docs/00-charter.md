# UAMI Project Charter

Binding constraints for this repository. Derived from
`UAMI_Master_Technical_Specification.md` v1.4 and
`UAMI_Master_Implementation_Prompt.md` v1.4.

## Identity

UAMI is a **standalone** project. It has its own repository, codebase,
configuration namespace (`UAMI_DATA_DIR`), data environment, tests, release
history, and roadmap. It is not a rename, branch, continuation, or
replacement of any other project.

## Hard boundaries

1. **No AgentWiki coupling.** AgentWiki source, repository structure,
   schemas, storage paths, workflows, data, and services are out of scope.
   Reference material may be used only when separately supplied and only
   as ideas, with any adoption recorded as a UAMI decision.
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
   the authorized remote phase.
9. **No silent fallback.** Never create or switch to an empty store; fail
   visibly and preserve data.
10. **No mandatory heavyweight dependency.** No required GPU, embedding
    model, vector database, cloud provider, or LLM provider.
11. **Boot-start and agent-start are mandatory** for the host service,
    MCP server, and every supported adapter.
12. **Honest reporting.** A capability is complete only with executed-test
    evidence.

## Data boundary

- Canonical persistent data lives under the owner-selected `UAMI_DATA_DIR`.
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
