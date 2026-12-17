# Installation

Synmory installs in **two tiers**. There is one shared store per machine; the
first agent installs the **engine**, every later agent installs only its own
**plugin**.

| Tier | Command | Who runs it | What it does |
|---|---|---|---|
| **Engine** | `synmory install-engine` | **Human, guided** | Prompts for the storage location, creates the shared store, writes the machine registration record, prints supervisor steps |
| **Agent plugin** | `synmory install-agent --framework <label>` | **Agent, non-interactive** | Reads the registration record, discovers the shared store, emits one MCP descriptor for that framework |

Neither tier opens a network port; agents connect over MCP stdio. `synmory init`
is a compatibility alias for the engine install. `synmory unregister` removes
the registration record (not the store). Agent clients that support the open
**Agent Plugins 1.0** standard can install the package at `agent-plugin/`
instead of a Stage 2 descriptor (see below).

## Requirements

- Windows 10/11, macOS 13+, or a modern Linux distro (any of the three).
- Python 3.12+ (3.13 tested).
- A local fixed disk for the data root. Network shares, mapped drives, and
  cloud-synced folders are refused for the live SQLite WAL store.
- At least 64 MB free at the data root for the write probe.

## Stage 1 — Engine install (human, guided)

### 1.1 Create the environment

**Windows:**

```powershell
cd <install-dir>
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

**Linux / macOS:**

```sh
cd <install-dir>
python3 -m venv .venv
.venv/bin/pip install -e .
```

The editable install provides the `synmory` console script on the venv PATH.
The commands below use the direct form (`python -m synmory ...`); either works.

### 1.2 Run the guided install

```powershell
python -m synmory install-engine
# Select the persistent Synmory data directory (absolute path, local fixed disk):
```

The command **asks**. There is no default and no fallback: a missing
configuration must fail loudly rather than create a second, hidden store
(ADR-0003). Non-interactive equivalent (CI, scripted machines):

```powershell
python -m synmory install-engine --data-dir "<data-dir>"
# or set SYNMORY_DATA_DIR once for the account
```

`install-engine` is idempotent: it creates the documented layout, writes
`config/synmory.json`, preserves an existing installation id and creation
time, and never deletes existing data. It also registers the engine on the
machine (next section) and prints platform-specific supervisor instructions.

### 1.3 Verify

After registration, every command resolves the store without `--data-dir`:

```powershell
python -m synmory status
python -m synmory demo
```

Expected: `ready: true`, journal mode `wal`, and a demo with
`"passed": true`. Running the demo twice creates additional demo records; it
does not reset the store.

## Engine registration record

`install-engine` (and its alias `init`) writes a small pointer file so later
agent installs can find the store **without a human, without a listener, and
with the engine process down** — discovery is a plain local file read.

| Platform | Registration file | Override |
|---|---|---|
| Windows | `%LOCALAPPDATA%\synmory\engine.json` | `SYNMORY_REGISTRATION_DIR` |
| macOS | `~/Library/Application Support/synmory/engine.json` | `SYNMORY_REGISTRATION_DIR` |
| Linux | `$XDG_STATE_HOME/synmory/engine.json` (default `~/.local/state/synmory/engine.json`) | `SYNMORY_REGISTRATION_DIR` or `XDG_STATE_HOME` |

Contents:

```json
{
  "schema": "synmory.registration.v1",
  "installation_id": "<uuidv7, shared with config/synmory.json>",
  "data_dir": "<data-dir>",
  "host": "<hostname>",
  "registered_at": "<iso-8601>"
}
```

The record tells an installer *where* the store is and nothing more; it confers
no authority and carries no credentials. Re-running `install-engine` refreshes
the record and preserves the existing installation id. `synmory unregister`
removes the record (agents then fall back to `--data-dir`/`SYNMORY_DATA_DIR`
or fail loudly; the store itself is untouched).

## Stage 2 — Agent plugin install (agent, non-interactive)

```powershell
python -m synmory install-agent --framework opencode
python -m synmory install-agent --framework claude --agent-id "agent:claude" --write ./descriptor.json
```

- **Never prompts.** It discovers `<data-dir>` from the registration record.
- **The first agent asks the human.** With no engine registered and no
  `--data-dir`, it exits **3** with `{"status": "needs_data_dir", "ask_user":
  ..., "then_run": ...}`. The agent asks the human that question and re-runs
  with `--data-dir "<answer>"`. That creates and registers the one store,
  reported as `engine.created: true`, plus the consent-gated `next_steps` for
  boot-start. Synmory never chooses a location itself.
- **Every later agent discovers the same store.** The registered location
  always wins. A `--data-dir` that differs from it is refused (exit 2), so no
  second store can appear. If the registered store is missing, it reports
  the mismatch instead of creating one. `memory_status` reports the shared
  `data_dir` for agents to confirm after restarting.
- `--framework` labels: `opencode`, `hermes`, `claude`, `codex`, `kiro`,
  `cursor`, `copilot`, `gemini`, `windsurf`, `cline`, `zed`, `generic`.
- `--data-dir` remains available as an explicit override for edge cases.
- **Portable by default.** The emitted server command holds no machine path
  and no data directory: `synmory serve` when `synmory` is on PATH, else
  `uvx --from "synmory @ git+<repo>" synmory serve`. The store is discovered
  from the registration record when the server starts, so one config entry
  works on any machine and survives a data-dir move. Only when neither
  launcher is on PATH does it fall back to this interpreter's absolute path;
  the descriptor then has `"portable": false` plus a `warning`. Put
  `synmory` or `uvx` on PATH and re-run to fix it. `--pin-data-dir` emits the
  older form that pins the interpreter and the data directory.
- **Skill install, every supported host.** `install-agent` also installs the
  Synmory skill (`SKILL.md`, shipped inside the package, no machine paths) to
  the host's user-level skills directory, resolved from the running user's
  home:

  | Framework | Skills directory |
  |---|---|
  | `opencode` | `$XDG_CONFIG_HOME/opencode/skills` (default `~/.config/opencode/skills`) |
  | `claude` | `~/.claude/skills` |
  | `gemini` | `~/.gemini/skills` |
  | `cursor` | `~/.cursor/skills` |
  | `codex` | `~/.agents/skills` (open-standard location) |
  | others | none verified: reported `unsupported`; use `--skills-dir` or the host's plugin package |

  `--skills-dir <dir>` overrides the destination for any framework.
- **OpenCode's MCP entry is applied too.** `--framework opencode` also
  merges `mcp.servers.synmory` into `~/.config/opencode/opencode.json`
  (`$XDG_CONFIG_HOME/opencode` when set). For the other hosts the MCP entry
  stays a `client_hint` (or the host's plugin package) for you to apply.
  Running the command is the owner's explicit consent to change that client:
  - Unrelated settings and other servers are preserved. Fields you added to
    an existing `synmory` entry (`timeout`, `codemode`, …) are kept, the
    deprecated V1 `enabled` field is dropped, and a legacy V1 `mcp.synmory`
    entry is removed.
  - A changed `opencode.json` or `SKILL.md` is first copied to a
    `*.synmory-backup-<UTC timestamp>` file beside it. Re-running with
    nothing to change writes nothing.
  - An `opencode.jsonc` or unparseable `opencode.json` is never rewritten.
    The `install.config.action` field reports `manual`, and you merge
    `client_hint.merge` by hand.
  - `--no-apply` only emits the descriptor. `--config-dir <dir>` targets
    another OpenCode config directory.
  - The emitted descriptor carries an `install` block with the
    `created`/`updated`/`unchanged`/`manual` action and the path of each
    file. Restart OpenCode afterwards.
- **Automatic memory is wired too.** `install-agent` also applies the
  per-host hook wiring (fragments shipped inside the package; see
  [`hooks/`](../hooks/README.md)):

  | Framework | What `install-agent` does |
  |---|---|
  | `opencode` | installs the automatic-memory plugin to `$XDG_DATA_HOME/synmory/opencode-plugin` and registers it in opencode.json's `plugins` array; `--retain-interval-minutes <n>` (default 30) sets the retain flush interval |
  | `claude` | merges the recall/retain hooks into `~/.claude/settings.json` (`hooks` key) |
  | `codex` | merges the hooks into `~/.codex/hooks.json`; then run `/hooks` in Codex and trust the Synmory entries |
  | `cursor` | merges the hooks into `~/.cursor/hooks.json` |
  | `hermes` | appends the `pre_llm_call` entry to `~/.hermes/config.yaml` (Windows: `%LOCALAPPDATA%\hermes\config.yaml`), preserving existing entries and comments |
  | `gemini` | nothing to do: hooks ship inside the extension package |
  | `kiro`, `copilot`, `windsurf` | reported `manual` with the ready-made `install.hooks.fragment` — place it where the client loads agent hooks |
  | others | no hook fragment; MCP tools + skill only |

  Hook merges replace Synmory-owned entries wholesale (so a re-install
  refreshes them) and preserve every unrelated hook; changed files are backed
  up first, exactly like the MCP entry above. All hook commands resolve
  `synmory` through the portable launcher, so no wired config pins a machine
  path.

The emitted descriptor contains the exact server command, working directory,
and environment, a client-specific `client_hint`, and an `engine` block
recording what discovery found:

```json
{
  "schema": "synmory.adapter.v1",
  "client": "opencode",
  "server": { "...": "..." },
  "client_hint": {
    "config_path": "...",
    "merge": { "mcp": { "servers": { "synmory": { "...": "..." } } } },
    "skill_path": "~/.config/opencode/skills/synmory/SKILL.md"
  },
  "install": {
    "applied": true,
    "config": { "action": "updated", "...": "..." },
    "skill": { "action": "created", "...": "..." },
    "plugin": { "path": "...", "files": { "...": "..." }, "config": { "action": "updated" } },
    "hooks": { "action": "not-applicable", "reason": "opencode uses the plugin" }
  },
  "engine": {
    "discovered": true,
    "data_dir": "<data-dir>",
    "registration_file": "<registration record path>",
    "registration": { "schema": "synmory.registration.v1", "...": "..." }
  }
}
```

### Applying the `client_hint`

Back up each client config first. Never remove the client's existing servers.

| Framework | Apply |
|---|---|
| OpenCode | applied by `install-agent` (MCP entry under `mcp.servers` + skill); by hand only for `opencode.jsonc` or `--no-apply` |
| Hermes | run `client_hint.command` (answer `Y` when prompted to enable tools) |
| Claude Code | run `client_hint.command` (user scope) |
| Codex | append `client_hint.toml` to `~/.codex/config.toml` |
| Kiro / Cursor / Windsurf / Cline / Gemini | merge `client_hint.merge` into the JSON file at `client_hint.config_path` |
| Zed | merge `client_hint.merge` into `~/.config/zed/settings.json` (under `context_servers`) |
| Generic | feed `client_hint.stdio` to the client's MCP configuration |

Verify after applying: restart the client, then call `memory_status` in a real
session and confirm it returns the agent's identity and `ONLINE_READY`.

## Agent Plugins package (open standard)

For agent clients that speak the open **Agent Plugins 1.0** standard
(agent-plugins.org), this repository ships a conformant plugin package at
`agent-plugin/`:

```text
agent-plugin/
├── plugin.json    # Agent Plugins manifest (name: synmory)
├── mcp.json       # one stdio MCP server: synmory serve
└── skills/
    └── synmory/
        └── SKILL.md
```

The package is a thin adapter over the installed engine (spec §13.1): the MCP
entry runs `synmory serve` with no arguments, so the store is discovered from
the machine registration record — the package carries no data directory, no
credentials, and never creates a second store. Install it through the client's
own plugin mechanism (client-managed, outside the portable specification);
prerequisites are a registered engine (Stage 1) and the `synmory` console
script on the client's PATH.

`python -m pytest tests/test_agent_plugin.py` validates the package against
the canonical Agent Plugins 1.0.0 schemas vendored under
`schemas/agent-plugins-1.0.0/`. Frameworks without Agent Plugins support keep
using `install-agent` descriptors (Stage 2).

## Host-native plugin packages

Some major agents ship their own plugin format and do not parse the Agent
Plugins standard. This repository ships thin adapter packages for them under
`plugins/` (see `plugins/README.md`):

| Package | Host | Format | Install |
|---|---|---|---|
| `plugins/claude-code/` | Claude Code | `.claude-plugin/plugin.json` + `.mcp.json` + skill | `/plugin marketplace add NMBR5sgit/Synmory` then `/plugin install synmory@synmory` (the repo root is the marketplace via `.claude-plugin/marketplace.json`) |
| `plugins/synmory/` | Gemini CLI | `gemini-extension.json` + `GEMINI.md` + skill | `gemini extensions install <clone-dir>/plugins/synmory` (install from a clone; subdirectory GitHub installs are undocumented) |

All three plugin packages (`agent-plugin/` + the two hosts) share one
contract: one stdio MCP server that discovers the registered store via
`synmory serve`, the same memory skill byte-identical across packages, no
data directory, no credentials, never a second store. The host packages
launch the engine with `uvx --from "synmory @ git+https://github.com/NMBR5sgit/Synmory"
synmory serve`, so the prerequisite is a registered engine (Stage 1) plus
[`uv`](https://docs.astral.sh/uv/) on PATH — no local checkout required.

Verification status (honest): the Claude package and marketplace pass
`claude plugin validate` (Claude Code v2.1.328) and the `uvx` launch spec was
smoke-tested end-to-end over MCP on Windows; the Gemini package follows the
official extension reference but has **not** been live-verified against a
running Gemini CLI. `python -m pytest tests/test_host_plugins.py` pins the
manifests, marketplace entry, launcher, and skill parity.

## Boot-start supervisor (engine)

The supervisor runs `synmory host` — recovery plus a heartbeat — without an
interactive login. It does **not** serve MCP; each client launches its own
stdio server against the same WAL database. Since the engine is registered,
`--data-dir` may be omitted and the store is resolved from the registration
record; pass it explicitly to pin a known location.

Registering the supervisor changes machine state, so it is **consent-gated and
part of the install**, never a silent side effect and never a bare command
dumped at the user:

- `synmory install-engine` reports the supervisor status (`supervisor` block)
  and, on an interactive terminal, offers to register it right there
  (`[y/N]`).
- `synmory install-supervisor` registers it on demand. On a terminal it asks;
  non-interactive callers (agents, CI) get a `consent_required` result plus
  the exact command to run **after** the owner has explicitly agreed:
  `synmory install-supervisor --yes`.
- Elevation is always answered by the owner at the OS prompt: **UAC on
  Windows**, **sudo on Linux**. An agent must explain the machine change, ask,
  and only on an explicit yes launch the elevated process (the owner-gated
  elevation protocol in `OWNER_AUTHORIZATION.md`).
- Registration is idempotent: an existing supervisor is reported, not
  re-registered.

### Windows

`synmory install-supervisor` generates the registration script from the
resolved interpreter (works from a repo checkout **or** a `uvx` install),
elevates via `Start-Process -Verb RunAs` — the UAC prompt is answered by the
owner — registers the `Synmory Memory Host` task (SYSTEM, at startup,
restart-on-failure) **and** the `Synmory Watchdog A` task (the dual mutual
watchdog pair, see below), starts both immediately, and verifies the result. The
elevated child propagates its exit code and writes an `OK` / `FAIL: reason`
marker file back to the parent, so a silent registration failure is reported
as `elevation_failed` instead of passing as success (the parent may not be
able to query the task store itself). Verification is layered: the marker,
then — when the parent cannot see the marker (e.g. a sandboxed shell) — the
service-side Task Scheduler operational log (`Microsoft-Windows-TaskScheduler/
Operational`; registration/launch events are positive evidence, and the log
should be enabled), then the task-store probe. Only when none of these can
prove the registration does the result degrade to `registered_unverified`.

Manual fallback (repo checkout only), elevated shell, owner present:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\service\install-startup-task.ps1 -DataDir "<data-dir>" -ConfirmMachineChange
```

After any reboot, re-verify:

```powershell
Get-ScheduledTask -TaskName "Synmory Memory Host"
python -m synmory status
Get-Content "<data-dir>\diagnostics\host.json"
```

The task must show a boot trigger and a recent run, and `host.json` must say
`ONLINE_READY`. MCP readiness must be false until recovery completes.

### Linux (systemd)

`synmory install-supervisor` writes the unit and enables it via `sudo`. It
probes `sudo -n` first: if sudo cannot prompt (no TTY, no cached credentials)
it refuses to guess and prints the exact commands for the owner to run.

Manual fallback — write `/etc/systemd/system/synmory.service`:

```ini
[Unit]
Description=Synmory memory host (engine supervisor)
After=local-fs.target

[Service]
Type=simple
User=<owner>
WorkingDirectory=<install-dir>
ExecStart=<install-dir>/.venv/bin/python -m synmory host --data-dir <data-dir>
Restart=on-failure
RestartSec=1

[Install]
WantedBy=default.target
```

Then:

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now synmory
systemctl status synmory
python -m synmory status
```

### macOS (launchd)

`synmory install-supervisor` writes the user `LaunchAgents` plist and
`launchctl bootstrap`s it; a user agent needs no elevation.

Manual fallback — write `~/Library/LaunchAgents/io.synmory.host.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>io.synmory.host</string>
  <key>ProgramArguments</key>
  <array>
    <string><install-dir>/.venv/bin/python</string>
    <string>-m</string>
    <string>synmory</string>
    <string>host</string>
    <string>--data-dir</string>
    <string><data-dir></string>
  </array>
  <key>WorkingDirectory</key><string><install-dir></string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string><data-dir>/diagnostics/host.stdout.log</string>
  <key>StandardErrorPath</key><string><data-dir>/diagnostics/host.stderr.log</string>
</dict>
</plist>
```

Then:

```sh
launchctl load ~/Library/LaunchAgents/io.synmory.host.plist
launchctl print gui/$(id -u)/io.synmory.host
python -m synmory status
```

## Dual mutual watchdogs and graceful shutdown

Two lightweight watchdog processes keep the memory stack alive without a
heavy supervisor dependency (stdlib only, ~3 s poll interval):

| Process | Watches | Restarts |
|---|---|---|
| **Watchdog A** (`Synmory_Watchdog-A`) | Watchdog B + the managed MCP server (`synmory serve --managed`) | either |
| **Watchdog B** (`Synmory_Watchdog-B`) | Watchdog A (the MCP server is A's job — two respawners would race) | Watchdog A |

Both write a pidfile with a heartbeat under `<data-dir>\diagnostics\`
(`watchdog-a.pid.json`, `watchdog-b.pid.json`, `mcp.pid.json`), back off
exponentially (2 s → 60 s cap) when a restart keeps failing, and refuse to
run twice for the same role. `synmory install-supervisor` registers Watchdog
A as a boot-start scheduled task on Windows (SYSTEM, at startup,
restart-on-failure); A spawns B and the MCP server, B restarts A.

### Manual start / stop

```powershell
python -m synmory start   # clears a stale stop sentinel, launches both watchdogs
python -m synmory stop    # race-free ordered shutdown (below)
python -m synmory dual-watchdog --role a|b   # run one watchdog in the foreground
```

### Race-free shutdown (`stop.sentinel`)

1. `synmory stop` writes `diagnostics\stop.sentinel` (epoch timestamp)
   **before** signalling anything. Both watchdogs check it at the top of
   every poll loop: present and younger than 60 s → respawn nothing, exit.
2. Teardown is ordered **Watchdog A → Watchdog B → MCP server**: `stop`
   waits for the watchdog pids to exit, then waits for the managed MCP
   server, whose sentinel watcher flushes pending writes (outbox + WAL
   checkpoint) before exiting. A hung process that ignores the sentinel is
   force-killed only after its wait timeout.
3. Once all three are gone, the sentinel is deleted. `synmory start` clears
   any sentinel older than 60 s, so an interrupted stop never blocks a
   future boot.

The MCP server also exposes a `synmory_shutdown` tool: it writes the same
sentinel, flushes, and exits cleanly — the watchdogs then power down
automatically instead of respawning it.

## Upgrade

1. Stop the supervisor and any MCP clients.
2. Back up the data root (copy, not move).
3. Install the new code.
4. Re-run `synmory install-engine --data-dir <data-dir>` (idempotent: it
   refreshes the store config and the registration record, preserves the
   installation id, never deletes data).
5. Run `synmory status`; migrations are forward-only and recorded in
   `schema_migrations`.
6. Run `synmory demo` and the test suite.
7. If recovery fails, keep the data directory, restore the copy, and report
   the exact failure. Never delete the store to "fix" an upgrade.

## Uninstall

1. Remove the supervisor:
   - Windows: `scripts/service/uninstall-startup-task.ps1`
   - Linux: `sudo systemctl disable --now synmory && sudo rm /etc/systemd/system/synmory.service`
   - macOS: `launchctl unload ~/Library/LaunchAgents/io.synmory.host.plist`
2. `synmory unregister` — removes the registration record so later installs
   fail loudly instead of pointing at a removed store.
3. Removing the code does **not** remove data. Delete `<data-dir>` only with an
   explicit, separate owner decision; backups may still contain copies even if
   records were tombstoned.
