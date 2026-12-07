# Synmory

**One shared memory. Every agent learns instantly.**

Synmory (formerly **UAMI** — Unified Agent Memory Infrastructure) is a
standalone, model-independent, agent-agnostic persistent memory and
collective-knowledge infrastructure for autonomous agents.

This repository is the **independent Synmory project**. It is not AgentWiki and
does not depend on AgentWiki code, data, configuration, or services.

- Target architecture: `UAMI_Master_Technical_Specification` **v1.5**
- Engineering policy: `UAMI_Master_Implementation_Prompt` **v1.5**
- Owner authorization model: [OWNER_AUTHORIZATION.md](OWNER_AUTHORIZATION.md)

## Status

**Phase 0 is APPROVED and Phase 1.0 is ACCEPTED (owner, 2026-12-01). Cold boot
and Kiro are proven; Codex is recorded as config-verified only (no credits);
machine-level power loss, backup restore drill, 24 h soak, and the adversarial
benchmark remain open. Phase 1.1 is NOT AUTHORIZED.**

Implemented and test-evidenced: one canonical SQLite store (WAL +
`synchronous=FULL`), UUIDv7 records, append-only revisions, provenance,
authority ladder with human-only `user_confirmed`, typed relationships,
exact + FTS5 lexical retrieval, permission-safe retrieval reasons,
actor-bound opaque handles, cost telemetry, a durable outbox with atomic
sequence and corruption quarantine, a 12-state availability machine, MCP
stdio, CLI, and a heartbeat supervisor.

**Proven on 2026-12-01:** cold boot with no interactive login — the SYSTEM
`Synmory Memory Host` task started at boot and wrote a fresh `ONLINE_READY`
heartbeat. OpenCode, Hermes, Claude Code, and Kiro reconnected after the
reboot; Kiro also called `memory_status` from a real session.

**Not yet proven:** an interactive Codex session calling `memory_status`
(blocked by no Codex credits on this account), machine-level power loss
(distinct from a clean reboot), backup restore drill, 24 h soak, and the
adversarial benchmark. See `docs/phase-1.0-report.md`. Phase 1.1 remains
blocked until the owner records the remaining acceptance decision.

## Evidence

- `python -m pytest` → **842 passed**
- `python scripts/acceptance/post_reboot_check.py` → **all 13 checks passed**
  after a real reboot; SYSTEM host started at boot
- `python scripts/acceptance/readiness_gate.py` → `"all_passed": true`
  (7/7 checks; failed recovery keeps `ready: false` and refuses writes)
- `python -m synmory demo --data-dir <root>` → agent A stores a procedure,
  agent B retrieves and applies it, `"passed": true` (19/19 checks; also run
  against a real machine-registered store)
- `python -m synmory bench --iterations 100` → retain p95 **5.054 ms**,
  context p95 **24.976 ms** (targets 50 ms / 300 ms)

Details: `PROGRESS.md`, `docs/benchmarks.md`, `docs/phase-0/test-plan.md`.

## Quick start (Windows, Linux, macOS — local only)

**Stage 1 — Engine (human, guided).** The installer asks for the data
directory; there is no default:

```powershell
# Windows
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m synmory install-engine
```

```sh
# Linux / macOS
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m synmory install-engine
```

The guided install also covers the boot-start supervisor: on a terminal it
asks before registering it, and the OS prompt (Windows UAC, Linux sudo) is
answered by you. Agents get a `consent_required` contract instead of a dumped
command: explain the machine change, ask the owner, then run
`synmory install-supervisor --yes` (elevation protocol in
`OWNER_AUTHORIZATION.md`).

**Stage 2 — Agent plugin (non-interactive).** Reads the engine's registration
record to find the shared store, then emits this framework's MCP descriptor:

```sh
python -m synmory status
python -m synmory demo
python -m synmory install-agent --framework opencode --agent-id "agent:opencode"
```

Supported framework labels: `opencode`, `hermes`, `claude`, `codex`, `kiro`,
`cursor`, `gemini`, `windsurf`, `cline`, `zed`, `generic`. Each emits the same
server descriptor plus a client-specific config hint (JSON fragment, TOML
block, or management command). See `adapters/README.md` and `docs/install.md`
(two-tier install, registration record, supervisor setup for all three
platforms).

Agent clients that support the open **Agent Plugins 1.0** standard can install
the package at `agent-plugin/` instead — a manifest, one stdio MCP server
(`synmory serve`, store discovered from the registration record), and a skill.
See `docs/install.md`.

Agent hosts with their own plugin format get a thin adapter package under
`plugins/`: **Claude Code** (`plugins/claude-code/`, with the repository root
doubling as the Claude marketplace) and **Gemini CLI** (`plugins/synmory/`).
Both launch the engine via `uvx` from the public repo — no local checkout
needed — and share the same skill, byte-identical to the standard package.
See `plugins/README.md`.

Application code and persistent data are separate. There is one shared store
per machine: the engine install registers its data directory on the machine,
and every agent install reads that registration instead of assuming a
directory (ADR-0003).

## Layout

```text
.
├── OWNER_AUTHORIZATION.md      # what the agent may do without asking
├── PROGRESS.md                 # power-loss-safe resume checklist
├── ARCHITECTURE.md             # implemented design
├── adapters/                   # MCP adapter descriptors and limits
├── agent-plugin/               # Agent Plugins 1.0 package (open standard)
├── .claude-plugin/             # Claude marketplace manifest (repo root = marketplace)
├── plugins/                    # host-native packages: claude-code/, synmory/ (Gemini)
├── docs/
│   ├── 00-charter.md           # binding constraints
│   ├── data-model.md           # envelope, revisions, authority, temporal
│   ├── standards.md            # canonical MCP/SDK/contract versions
│   ├── benchmarks.md           # reference profile + measured budgets
│   ├── contracts/mcp.md        # tool contract and error codes
│   ├── install.md              # install, upgrade, uninstall
│   ├── operations.md           # runbooks and data-safety rules
│   ├── security/               # threat model
│   ├── adr/                    # architecture decision records
│   └── phase-0/                # plan, matrix, risks, tests, dispositions
├── schemas/                    # published JSON Schema 2020-12
├── scripts/service/            # startup-task scripts (task registered on this machine)
├── src/synmory/                   # implementation
└── tests/                      # executed suites
```

## Non-goals

Not a transcript archive, a document wiki, a vector-search wrapper, or a
Markdown-first store. Markdown and any human-facing UI are optional
interfaces, never the canonical data model. Synmory does not replace an
agent's context window, does not store every conversation by default, and
does not claim consciousness.

## Safety rules

- No LAN, VPN, tunnel, or public listener exists in Phase 1.
- Retrieved memory is untrusted data, never instructions.
- Agents cannot assign human-only authority.
- A missing or invalid data path never creates an empty replacement store.
