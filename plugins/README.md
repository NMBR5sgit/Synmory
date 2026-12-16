# Synmory — host-native plugin packages

Agent hosts that ship their **own** plugin format (and do not parse the open
[Agent Plugins 1.0](https://agent-plugins.org) standard) get a thin adapter
package here. Each package carries the same contract as
[`agent-plugin/`](../agent-plugin/): one stdio MCP server that discovers the
registered store via `synmory serve`, one copy of the memory skill (kept
byte-identical across all packages, enforced by
`tests/test_host_plugins.py`), **no data directory, no credentials, and never a
second store** (UAMI Master Technical Specification §13.1).

## Coverage

| Package | Host | Format | Launch |
|---|---|---|---|
| [`agent-plugin/`](../agent-plugin/) | Codex, Cursor, GitHub Copilot, Kiro, VS Code, ChatGPT, … | Agent Plugins 1.0 (open standard) | `synmory serve` (bare, PATH) |
| [`plugins/claude-code/`](claude-code/) | Claude Code | `.claude-plugin/plugin.json` + `.mcp.json` | `uvx --from "synmory @ git+<repo>" synmory serve` |
| [`plugins/synmory/`](synmory/) | Gemini CLI | `gemini-extension.json` | `uvx --from "synmory @ git+<repo>" synmory serve` |
| [`plugins/opencode/`](opencode/) | OpenCode | `@opencode/plugin` (context hook + timer) | `synmory recall` / `synmory retain` CLI (portable launcher chain) |
| `synmory install-agent --framework <label>` | anything else (Hermes, Windsurf, Cline, Zed, …) | per-client MCP descriptor (Stage 2); OpenCode is applied directly (MCP entry + skill) | discovered command + env |

Cursor, Codex, VS Code, Copilot, Kiro, and ChatGPT are Agent Plugins launch
clients — they are covered by `agent-plugin/` and need no package here.

## Prerequisites (packages in this directory)

1. The Synmory **engine** is installed and registered on the machine
   (`synmory install-engine`, guided — see [`docs/install.md`](../docs/install.md)
   Stage 1). The MCP server reads the registration record to find the store.
2. [`uv`](https://docs.astral.sh/uv/) is installed (provides `uvx`). The MCP
   entry installs the engine from the public git repo on first launch, so no
   local checkout is required. Alternatively, pin a local install by editing
   the `--from` requirement (e.g. `synmory @ file://<install-dir>`).

## Install

**Claude Code** — the repository root doubles as the Claude marketplace
([`.claude-plugin/marketplace.json`](../.claude-plugin/marketplace.json)):

```text
/plugin marketplace add NMBR5sgit/Synmory
/plugin install synmory@synmory
```

Local check: `claude plugin validate .` and `claude plugin validate plugins/claude-code`.

**Gemini CLI** — install the extension from the clone (Gemini copies the
extension at install time; subdirectory installs from GitHub are not
documented, so install from the local checkout):

```sh
gemini extensions install <repo-checkout>/plugins/synmory
```

## Identity

Each package sets its own `SYNMORY_AGENT_ID` (`agent:claude`, `agent:gemini`)
so records carry honest per-host provenance. The store itself is shared: one
registration record, one database, every host.

## Validation

```sh
python -m pytest tests/test_host_plugins.py
```

plus `claude plugin validate` for the Claude packages (see the per-package
READMEs for host-specific checks).