# Installation

Phase 1.0 installs a per-user service plus MCP stdio servers. It does **not**
open a network port. The Windows boot-start task is registered on this
machine; its cold-boot proof still requires a reboot.

## Requirements

- Windows 11 (tested build `10.0.26300`).
- Python 3.13 (3.12+ per `pyproject.toml`).
- A local fixed disk for the data root. Network shares, mapped drives, and
  cloud-synced folders are refused for the live SQLite WAL store.
- At least 64 MB free at the data root for the write probe.

## 1. Create the environment

```powershell
cd <install-dir>
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

## 2. Choose the data directory

The installer **asks**. There is no default and no fallback.

```powershell
.\.venv\Scripts\python.exe -m synmory init
# Select the persistent Synmory data directory (absolute path, local fixed disk):
```

Non-interactive equivalent:

```powershell
.\.venv\Scripts\python.exe -m synmory init --data-dir "H:\UAMI\data"
# or set SYNMORY_DATA_DIR once for the account
```

`init` is idempotent: it creates the documented layout, writes
`config/synmory.json`, preserves an existing installation id and creation time,
and never deletes existing data.

## 3. Verify

```powershell
.\.venv\Scripts\python.exe -m synmory status --data-dir "H:\UAMI\data"
.\.venv\Scripts\python.exe -m synmory demo   --data-dir "H:\UAMI\data"
```

Expected: `ready: true`, journal mode `wal`, and a demo with
`"passed": true`. Running the demo twice creates additional demo records; it
does not reset the store.

## 4. Connect an agent

Emit a descriptor:

```powershell
.\.venv\Scripts\python.exe -m synmory agent-bootstrap `
  --framework opencode `
  --data-dir "H:\UAMI\data" `
  --agent-id "agent:opencode" `
  --write adapters/opencode/synmory.json
```

The descriptor contains the exact command, working directory, and
environment, plus a client-specific `client_hint`.

Supported labels: `opencode`, `hermes`, `claude`, `codex`, `kiro`, `generic`.

| Client | Where Synmory goes |
|---|---|
| OpenCode | `~/.config/opencode/opencode.json` → `mcp.synmory` |
| Hermes | `~/AppData/Local/hermes/config.yaml` → `mcp_servers.synmory` (via `hermes mcp add`; answer `Y` to enable tools) |
| Claude Code | user scope in `~/.claude.json` (via `claude mcp add -s user`) |
| Codex | `~/.codex/config.toml` → `[mcp_servers.synmory]` |
| Kiro | `~/.kiro/settings/mcp.json` → `mcpServers.synmory` |

The server entry is keyed as `synmory` in every client config; that key is an
internal identifier preserved during the branding transition (the project was
formerly UAMI).

Run `agent-bootstrap --framework <label>` and either merge its JSON fragment,
append its TOML block, or run its management command. Back up each client
config first. Never remove the client's existing servers.

**Verification status on this machine (2026-12-01, after a real reboot):**
OpenCode `memory_status` passed on a new boot id; Hermes `mcp test synmory`
connected in 1452 ms with 9 tools; Claude Code reports `Connected`; Kiro's
interactive `memory_status` returned `agent:kiro`, `ONLINE_READY`. Codex is
configured and enabled, but its interactive session is blocked by no Codex
credits on this account.

## 5. Boot-start service

`scripts/service/` contains install/uninstall/status scripts for a Windows
startup task. On this machine the task `Synmory Memory Host` is registered as
SYSTEM (ServiceAccount, Highest, AtStartup) and **validated at cold boot**:
it ran at `13:23:17` after boot `13:22:49`, and the host process was owned by
`NT AUTHORITY\SYSTEM` with `ONLINE_READY`.

Re-verify after any reboot:

```powershell
Get-ScheduledTask -TaskName "Synmory Memory Host"
Get-Content "H:\UAMI\data\diagnostics\host.json"
.\.venv\Scripts\python.exe -m synmory status --data-dir "H:\UAMI\data"
```

The task must show a boot trigger and a recent run, and `host.json` must say
`ONLINE_READY`. MCP readiness must be false until recovery completes. Record
the result in `PROGRESS.md`.

## Upgrade

1. Stop the service and any MCP clients.
2. Back up the data root (copy, not move).
3. Install the new code.
4. Run `synmory status`; migrations are forward-only and recorded in
   `schema_migrations`.
5. Run `synmory demo` and the test suite.
6. If recovery fails, keep the data directory, restore the copy, and report
   the exact failure. Never delete the store to "fix" an upgrade.

## Uninstall

Removing the code does not remove data. Delete `SYNMORY_DATA_DIR` only with an
explicit, separate owner decision. There is no deletion workflow in Phase
1.0, and backups would still contain copies even if records were tombstoned.
