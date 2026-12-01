# Installation

Phase 1.0 installs a per-user service plus MCP stdio servers. It does **not**
open a network port. The Windows boot-start service is scripted but the
registration step is deliberately left to an owner-present session.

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
.\.venv\Scripts\python.exe -m uami init
# Select the persistent UAMI data directory (absolute path, local fixed disk):
```

Non-interactive equivalent:

```powershell
.\.venv\Scripts\python.exe -m uami init --data-dir "H:\UAMI\data"
# or set UAMI_DATA_DIR once for the account
```

`init` is idempotent: it creates the documented layout, writes
`config/uami.json`, preserves an existing installation id and creation time,
and never deletes existing data.

## 3. Verify

```powershell
.\.venv\Scripts\python.exe -m uami status --data-dir "H:\UAMI\data"
.\.venv\Scripts\python.exe -m uami demo   --data-dir "H:\UAMI\data"
```

Expected: `ready: true`, journal mode `wal`, and a demo with
`"passed": true`. Running the demo twice creates additional demo records; it
does not reset the store.

## 4. Connect an agent

Emit a descriptor:

```powershell
.\.venv\Scripts\python.exe -m uami agent-bootstrap `
  --framework opencode `
  --data-dir "H:\UAMI\data" `
  --agent-id "agent:opencode" `
  --write adapters/opencode/uami.json
```

The descriptor contains the exact command, working directory, and
environment. For OpenCode, merge the `opencode.mcp.uami` object into the
client's `opencode.json`.

**Verification status:** the descriptor is generated, but a real client
restart has not been performed. Until it is, treat auto-start as
**unverified**, not working.

## 5. Boot-start service (not registered)

`scripts/service/` contains install/uninstall/status scripts for a Windows
service wrapper. They are intentionally not executed by the build agent:

- registering a machine-wide service and rebooting requires the owner
  present;
- the service must be verified to start with no interactive login;
- MCP readiness must be false until recovery completes.

Run them yourself, in an elevated shell, and record the result in
`PROGRESS.md`.

## Upgrade

1. Stop the service and any MCP clients.
2. Back up the data root (copy, not move).
3. Install the new code.
4. Run `uami status`; migrations are forward-only and recorded in
   `schema_migrations`.
5. Run `uami demo` and the test suite.
6. If recovery fails, keep the data directory, restore the copy, and report
   the exact failure. Never delete the store to "fix" an upgrade.

## Uninstall

Removing the code does not remove data. Delete `UAMI_DATA_DIR` only with an
explicit, separate owner decision. There is no deletion workflow in Phase
1.0, and backups would still contain copies even if records were tombstoned.
