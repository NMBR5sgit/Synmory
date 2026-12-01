# UAMI — Unified Agent Memory Infrastructure

Standalone, model-independent, agent-agnostic persistent memory and
collective-knowledge infrastructure for autonomous agents.

This repository is the **independent UAMI project**. It is not AgentWiki and
does not depend on AgentWiki code, data, configuration, or services.

- Target architecture: `UAMI_Master_Technical_Specification.md` v1.4
- Engineering policy: `UAMI_Master_Implementation_Prompt.md` v1.4
- Owner authorization model: [OWNER_AUTHORIZATION.md](OWNER_AUTHORIZATION.md)

## Status

**Phase 0 — Research and workspace assessment.** No product features are
implemented yet. The repository currently contains planning artifacts,
decision records, and an empty package skeleton.

Do not treat any capability as implemented until it is recorded in the
capability matrix with executed-test evidence.

## Layout

```text
.
├── OWNER_AUTHORIZATION.md      # what the agent may do without asking
├── docs/
│   ├── 00-charter.md           # binding constraints
│   ├── adr/                    # architecture decision records
│   └── phase-0/                # audit, research, plan, risk
├── src/uami/                   # implementation (skeleton only)
└── pyproject.toml
```

Application code and persistent data are separate. Runtime data lives
outside this repository under the user-selected `UAMI_DATA_DIR`.

## Non-goals

Not a transcript archive, a document wiki, a vector-search wrapper, or a
Markdown-first store. Markdown and any human-facing UI are optional
interfaces, never the canonical data model.

## Quick start (once Phase 1 lands)

Not yet available. This section will be replaced with real, tested
instructions only.
