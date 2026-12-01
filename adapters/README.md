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

Supported framework labels: `opencode`, `hermes`, `generic`. The label only
changes the emitted hints; the server descriptor is the same.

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

| Framework | Descriptor | Real restart verified |
|---|---|---|
| OpenCode | yes (`opencode.mcp.uami`) | **no** |
| Hermes | generic descriptor only | **no** |
| Generic MCP client | yes | **no** |

Do not mark an adapter complete until the client is restarted on this
machine, connects, calls `memory_status`, and the result is recorded in
`PROGRESS.md`.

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
