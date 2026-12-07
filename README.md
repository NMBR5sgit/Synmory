# Synmory

![Synmory](docs/brand/synmory-banner.png)

**One shared memory. Every agent learns instantly.**

Synmory is a standalone, model-independent, agent-agnostic persistent memory
and collective-knowledge infrastructure for autonomous agents.

- Target architecture and engineering policy: see `docs/00-charter.md`
- Owner authorization model: [OWNER_AUTHORIZATION.md](OWNER_AUTHORIZATION.md)

## Status

**The roadmap is closed: Phases 1.1 through 7 all complete (close-out
2026-12-04, see `PROGRESS.md` and `docs/phase-7-report.md`).** Full suite
849 passed; readiness gate 21/21 (including the adversarial suite, 14/14
probes); agent-to-agent demos 19/19 ×2. The 24 h soak (CM-41) **passed**:
24.0 h clean, 21,348 records, 0 errors, 23/23 hourly crash + concurrency
bursts recovered, WAL within budget. Backup/restore verified across drives.
Cold boot with no interactive login is proven: the SYSTEM
`Synmory Memory Host` task starts at boot and writes a fresh `ONLINE_READY`
heartbeat.

Implemented and test-evidenced: one canonical SQLite store (WAL +
`synchronous=FULL`), UUIDv7 records, append-only revisions, provenance,
authority ladder with human-only `user_confirmed`, typed relationships,
exact + FTS5 lexical retrieval, permission-safe retrieval reasons,
actor-bound opaque handles, cost telemetry, a durable outbox with atomic
sequence and corruption quarantine, a 12-state availability machine, MCP
stdio, CLI, and a heartbeat supervisor.

**Not yet proven:** an interactive Codex session calling `memory_status`
(blocked by no Codex credits on this account) and a physical power-loss test
(distinct from the clean reboot and the in-soak crash bursts). See
`docs/phase-1.0-report.md` and `docs/phase-7-report.md`.

## Evidence

- `python -m pytest` → **849 passed**
- `python scripts/acceptance/post_reboot_check.py` → **all 13 checks passed**
  after a real reboot; SYSTEM host started at boot
- `python scripts/acceptance/readiness_gate.py` → `"all_passed": true`
  (21/21 checks incl. the adversarial suite; failed recovery keeps
  `ready: false` and refuses writes)
- `python -m synmory demo --data-dir <root>` → agent A stores a procedure,
  agent B retrieves and applies it, `"passed": true` (19/19 checks; also run
  against a real machine-registered store)
- `python -m synmory bench --iterations 100` → retain p95 **5.054 ms**,
  context p95 **24.976 ms** (targets 50 ms / 300 ms)

Details: `PROGRESS.md`, `docs/benchmarks.md` (reference profile, measured
budgets, and the published P7-1 full + loaded benchmark runs),
`docs/phase-0/test-plan.md`.

## Quick start (Windows, Linux, macOS — local only)

> **AI agents:** if a human asked you to "install Synmory", follow
> [AGENTS.md](AGENTS.md) — it tells you exactly how to detect what is
> already installed and add only your own adapter.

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
├── AGENTS.md                   # install protocol for AI agents
├── PROGRESS.md                 # power-loss-safe resume checklist
├── ARCHITECTURE.md             # implemented design
├── adapters/                   # MCP adapter descriptors and limits
├── agent-plugin/               # Agent Plugins 1.0 package (open standard)
├── .claude-plugin/             # Claude marketplace manifest (repo root = marketplace)
├── plugins/                    # host-native packages: claude-code/, synmory/ (Gemini)
├── docs/
│   ├── 00-charter.md           # binding constraints
│   ├── brand/                  # brand assets (banner, logo)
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
