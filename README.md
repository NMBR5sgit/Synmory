# UAMI — Unified Agent Memory Infrastructure

Standalone, model-independent, agent-agnostic persistent memory and
collective-knowledge infrastructure for autonomous agents.

This repository is the **independent UAMI project**. It is not AgentWiki and
does not depend on AgentWiki code, data, configuration, or services.

- Target architecture: `UAMI_Master_Technical_Specification` **v1.5**
- Engineering policy: `UAMI_Master_Implementation_Prompt` **v1.5**
- Owner authorization model: [OWNER_AUTHORIZATION.md](OWNER_AUTHORIZATION.md)

## Status

**Phase 0 — Research and workspace assessment.** No product features are
implemented. The repository contains planning artifacts, decision records,
and an empty package skeleton.

Phase 1 does not begin with the full build. It begins with **Phase 1.0**, a
mandatory falsification slice: one host, two real local agents, episodic /
semantic / procedural memory, exact + lexical retrieval, provenance and
authority, local MCP stdio, boot-start service, automatic adapter init,
crash-safe writes, and a useful procedure stored by agent A and applied by
agent B. Phase 1.1 is blocked until 1.0 passes with published evidence.

Do not treat any capability as implemented until it is recorded in the
capability matrix with executed-test evidence.

## Layout

```text
.
├── OWNER_AUTHORIZATION.md      # what the agent may do without asking
├── docs/
│   ├── 00-charter.md           # binding constraints
│   ├── standards.md            # canonical MCP/SDK/contract versions
│   ├── benchmarks.md           # reference profile + measured budgets
│   ├── adr/                    # architecture decision records
│   └── phase-0/                # audit, research, plan, risk, dispositions
├── src/uami/                   # implementation (skeleton only)
└── pyproject.toml
```

Application code and persistent data are separate. This machine's data root
is `H:\UAMI\data`, and every installer must prompt its user for a data
directory instead of assuming one (ADR-0003).

## Non-goals

Not a transcript archive, a document wiki, a vector-search wrapper, or a
Markdown-first store. Markdown and any human-facing UI are optional
interfaces, never the canonical data model. UAMI does not replace an
agent's context window, does not store every conversation by default, and
does not claim consciousness.

## Quick start (once Phase 1.0 lands)

Not yet available. This section will contain real, tested instructions only.
