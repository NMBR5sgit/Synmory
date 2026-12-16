# Adapters

Phase 1.0 ships one transport: MCP over stdio. Each agent framework launches
the Synmory server (MCP server name `synmory`) as a child process.

## Generate a descriptor

```powershell
python -m synmory install-agent `
  --framework opencode `
  --agent-id "agent:opencode" `
  --namespaces shared `
  --write adapters/opencode/synmory.json
```

`install-agent` is the non-interactive agent install: it reads the engine's
machine registration record to find the shared store (no `--data-dir` needed,
never prompts) and records what it discovered in the descriptor's `engine`
block. `agent-bootstrap --data-dir <dir>` remains available as an explicit
override.

Supported framework labels: `opencode`, `hermes`, `claude`, `codex`, `kiro`,
`cursor`, `gemini`, `windsurf`, `cline`, `zed`, `generic`. The label only
changes the emitted hints; the server descriptor is the same. Each descriptor
also carries a `client_hint` with the target config path and a ready-to-merge
fragment (JSON), TOML block, or management command.

## Descriptor shape

```json
{
  "schema": "synmory.adapter.v1",
  "client": "opencode",
  "server": {
    "name": "synmory",
    "transport": "stdio",
    "command": ["<python>", "-m", "synmory", "serve", "--data-dir", "<root>"],
    "cwd": "<install dir>",
    "environment": {
      "SYNMORY_DATA_DIR": "<root>",
      "SYNMORY_AGENT_ID": "agent:opencode",
      "SYNMORY_AGENT_FRAMEWORK": "opencode",
      "SYNMORY_NAMESPACES": "shared"
    }
  },
  "verification": {
    "status": "pending",
    "reason": "requires a real client restart on this machine"
  }
}
```

## Verification status (honest)

All configs below point at one machine's venv and data root. They were backed
up before editing to a timestamped directory under that machine's backup
root.

| Framework | Config location | Configured | Connection/restart evidence |
|---|---|---|---|
| OpenCode | `~/.config/opencode/opencode.json` → `mcp.servers.synmory` (+ `skills/synmory/SKILL.md`) | yes | **post-reboot**: 9 tools live; `memory_status` returned `agent:opencode`, `ONLINE_READY`, new boot id |
| Hermes | `~/AppData/Local/hermes/config.yaml` → `mcp_servers.synmory` | yes | **post-reboot**: `hermes mcp test synmory` → Connected (1452 ms), 9 tools |
| Claude Code | `~/.claude.json` (user scope) | yes | **post-reboot**: `claude mcp get synmory` → `Status: Connected` |
| Codex | `~/.codex/config.toml` → `[mcp_servers.synmory]` | yes | TOML parses; `codex mcp list --json` shows `enabled: true`; **interactive session blocked: no Codex credits** |
| Kiro | `~/.kiro/settings/mcp.json` → `mcpServers.synmory` | yes | **post-reboot interactive**: `memory_status` returned `agent:kiro`, `ONLINE_READY`; MCP log shows connect + tool call |
| Generic MCP client | client-specific | descriptor only | **not verified** |

Config acceptance is not the same as an interactive session proof. Do not mark
Codex or Kiro complete until each agent calls `memory_status` and the result
is recorded in the operator's local acceptance log.

## Apply a descriptor

```powershell
python -m synmory install-agent --framework <label> --agent-id "agent:<label>"
```

- **Every skill-capable host** (`opencode`, `claude`, `gemini`, `cursor`,
  `codex`): the command also installs the Synmory skill into that host's
  user-level skills directory. The emitted server command is portable (no
  machine paths, no pinned data dir). Use `--no-apply` to only emit the
  descriptor, `--skills-dir` to choose the destination. See `docs/install.md`.
- **OpenCode**: additionally merges `mcp.servers.synmory` into
  `opencode.json`, preserving other settings and backing up any file it
  changes.
- **Kiro**: merge `client_hint.merge` into the JSON file at
  `client_hint.config_path`.
- **Codex**: append `client_hint.toml` to `~/.codex/config.toml`.
- **Hermes / Claude**: run `client_hint.command`. Hermes prompts to enable
  tools; answer `Y`. Preserve each client's other servers and settings.

## Agent Plugins package (open standard)

Agent clients that support the open **Agent Plugins 1.0** standard (Codex,
Cursor, GitHub Copilot, Kiro, VS Code, …) can install the conformant package
at `agent-plugin/` instead of a descriptor: one manifest, one stdio MCP server
(`synmory serve`, store discovered from the machine registration record), and
one skill. See `docs/install.md` and `agent-plugin/README.md`; the package is
validated by `tests/test_agent_plugin.py`.

Hosts with their own plugin format (Claude Code, Gemini CLI) have thin
adapter packages under `plugins/` — same contract, `uvx`-launched engine,
shared skill. See `plugins/README.md`; validated by
`tests/test_host_plugins.py`.

## Identity and scope

`SYNMORY_AGENT_ID` is the logical agent. A restart should keep the same id and
may change `SYNMORY_RUNTIME_ID`. Namespaces are comma-separated; the default is
`shared`. An agent cannot request a namespace it was not granted.

## Why stdio in Phase 1

Stdio needs no listener, no certificate, and no remote identity. The
trade-off is that the OS starts one server process per client, all opening
the same WAL database. SQLite handles the locking; a long-lived supervisor
(`synmory host`) performs recovery and writes a heartbeat. A single shared HTTP
service is Phase 2 work and requires an authorized remote-transport design.
