# Adapters

Phase 1.0 ships one transport: MCP over stdio. Each agent framework launches
the UAMI server as a child process.

## Generate a descriptor

```powershell
python -m uami agent-bootstrap `
  --framework opencode `
  --data-dir "H:\UAMI\data" `
  --agent-id "agent:opencode" `
  --namespaces shared `
  --write adapters/opencode/uami.json
```

Supported framework labels: `opencode`, `hermes`, `claude`, `codex`, `kiro`,
`generic`. The label only changes the emitted hints; the server descriptor is
the same. Each descriptor also carries a `client_hint` with the target config
path and a ready-to-merge fragment (JSON), TOML block, or management command.

## Descriptor shape

```json
{
  "schema": "uami.adapter.v1",
  "client": "opencode",
  "server": {
    "name": "uami",
    "transport": "stdio",
    "command": ["<python>", "-m", "uami", "serve", "--data-dir", "<root>"],
    "cwd": "<install dir>",
    "environment": {
      "UAMI_DATA_DIR": "<root>",
      "UAMI_AGENT_ID": "agent:opencode",
      "UAMI_AGENT_FRAMEWORK": "opencode",
      "UAMI_NAMESPACES": "shared"
    }
  },
  "verification": {
    "status": "pending",
    "reason": "requires a real client restart on this machine"
  }
}
```

## Verification status (honest)

All configs below point at this machine's venv and data root. They were
backed up before editing to
`H:\UAMI\backups\client-configs\20261201-110833`.

| Framework | Config location | Configured | Connection/restart evidence |
|---|---|---|---|
| OpenCode | `~/.config/opencode/opencode.json` → `mcp.uami` | yes | **live**: hot-loaded 9 tools; `memory_status` returned `agent:opencode`, `ONLINE_READY`, real root |
| Hermes | `~/AppData/Local/hermes/config.yaml` → `mcp_servers.uami` | yes | `hermes mcp list` shows `uami` enabled, 9/9 tools saved; **restart not run** |
| Claude Code | `~/.claude.json` (user scope) | yes | `claude mcp get uami` reports `Status: Connected`; **restart not run** |
| Codex | `~/.codex/config.toml` → `[mcp_servers.uami]` | yes | TOML parses; `codex mcp list --json` shows `enabled: true`; **restart not run** |
| Kiro | `~/.kiro/settings/mcp.json` → `mcpServers.uami` | yes | JSON validates, `disabled: false`; **restart not run** |
| Generic MCP client | client-specific | descriptor only | **not verified** |

A client restart is not the same as config acceptance. Do not mark an adapter
complete until the client is restarted on this machine, connects, calls
`memory_status`, and the result is recorded in `PROGRESS.md`.

## Apply a descriptor

```powershell
python -m uami agent-bootstrap --framework <label> `
  --data-dir "H:\UAMI\data" --agent-id "agent:<label>"
```

- **OpenCode / Kiro**: merge `client_hint.merge` into the JSON file at
  `client_hint.config_path`.
- **Codex**: append `client_hint.toml` to `~/.codex/config.toml`.
- **Hermes / Claude**: run `client_hint.command`. Hermes prompts to enable
  tools; answer `Y`. Preserve each client's other servers and settings.

## Identity and scope

`UAMI_AGENT_ID` is the logical agent. A restart should keep the same id and
may change `UAMI_RUNTIME_ID`. Namespaces are comma-separated; the default is
`shared`. An agent cannot request a namespace it was not granted.

## Why stdio in Phase 1

Stdio needs no listener, no certificate, and no remote identity. The
trade-off is that the OS starts one server process per client, all opening
the same WAL database. SQLite handles the locking; a long-lived supervisor
(`uami host`) performs recovery and writes a heartbeat. A single shared HTTP
service is Phase 2 work and requires an authorized remote-transport design.
