# Synmory automatic memory — per-host hook wiring

The host-agnostic core of automatic memory is the CLI:

- `synmory recall` — query in, bounded memory context out (read-only)
- `synmory retain` — idempotent record storage
- `synmory hook --host <host>` — serves one host lifecycle event: reads the
  host's event JSON on stdin, recalls relevant memories for the prompt, and
  answers in **that host's** output contract

`synmory hook` is what makes the rollout cheap: every host's glue is a
one-line command in its own hook config. This directory carries the ready-made
fragments; [`plugins/claude-code/hooks/`](../plugins/claude-code/hooks/) and
[`plugins/synmory/hooks/`](../plugins/synmory/hooks/) carry the ones that ship
inside plugin packages.

## What each host gets

| Host | Fragment | Destination | Per-turn recall | Retain trigger |
|---|---|---|---|---|
| OpenCode | [`plugins/opencode/`](../plugins/opencode/) | `opencode.json` plugins array | ✅ `context` hook | ⏱ timer (user-set interval, default 30 min) |
| Claude Code | [`plugins/claude-code/hooks/hooks.json`](../plugins/claude-code/hooks/hooks.json) | ships with the plugin (no setup) | ✅ `UserPromptSubmit` | `SessionEnd` |
| Codex | [`hooks/codex-hooks.json`](codex-hooks.json) | `~/.codex/hooks.json` (then `/hooks` → trust) | ✅ `UserPromptSubmit` | `SessionEnd` |
| Gemini CLI | [`plugins/synmory/hooks/hooks.json`](../plugins/synmory/hooks/hooks.json) | ships with the extension (no setup) | ✅ `BeforeAgent` | `SessionEnd` |
| Hermes | [`hooks/hermes-config.fragment.yaml`](hermes-config.fragment.yaml) | merge into `~/.hermes/config.yaml` | ✅ `pre_llm_call` (every model call) | — (no session-end event; see notes) |
| Devin / Windsurf | [`hooks/devin-hooks.json`](devin-hooks.json) | the client's hooks config | ✅ `UserPromptSubmit` | `SessionEnd` |
| Kiro | [`hooks/kiro-hooks.json`](kiro-hooks.json) | the client's agent-hooks config | ✅ `PromptSubmit` | `SessionEnd` |
| Copilot (VS Code) | [`hooks/copilot-hooks.json`](copilot-hooks.json) | the client's hooks config | ✅ `userPromptTransformed` | `sessionStart` (best effort) |
| Cursor | [`hooks/cursor-hooks.json`](cursor-hooks.json) | `~/.cursor/hooks.json` | ⚠ session-start only (see below) | `stop` (best effort) |

Hosts **without** a hook surface (Hermes aside, everything MCP-only such as
generic clients, Zed, Cline) keep the MCP tools + skill — memory stays
available, just not ambient.

## Install

The one-command path is `synmory install-agent --framework <host>`: it merges
the fragment into the host's verified hook config (backed up, idempotent,
unrelated hooks preserved), installs the OpenCode plugin with your retain
interval (`--retain-interval-minutes <n>`, default 30), and for
`kiro`/`copilot`/`windsurf` — whose hook-config location is not verified —
reports `manual` with the ready-made fragment inside the descriptor.
`gemini` needs nothing: its hooks ship inside the extension package.

All commands resolve `synmory` through the portable launcher
(`uvx --from "synmory @ git+https://github.com/NMBR5sgit/Synmory"`). The
engine registration record on the machine tells it where the store is; no
fragment contains a machine-specific path.

**Warm the launcher once** after installing (the first `uvx` call downloads
the package; hook timeouts on the very first prompt can otherwise expire):

```sh
uvx --from "synmory @ git+https://github.com/NMBR5sgit/Synmory" synmory --version
```

Manual fallback (by hand, or where `install-agent` reports `manual`):

**Codex** — copy `hooks/codex-hooks.json` to `~/.codex/hooks.json` (or merge
the `hooks` table into `~/.codex/config.toml`), then run `/hooks` in Codex and
trust the two Synmory hooks.

**Hermes** — merge the fragment's `pre_llm_call` entry into
`~/.hermes/config.yaml` (Windows: `%LOCALAPPDATA%\hermes\config.yaml`). If a
`pre_llm_call` list already exists, append; do not replace.

**Cursor** — copy `hooks/cursor-hooks.json` to `~/.cursor/hooks.json`.

**Claude Code** — `install-agent --framework claude` merges the hooks into
`~/.claude/settings.json`; with the Claude Code plugin package installed the
hooks already ship with it and nothing more is needed.

**Devin / Windsurf, Kiro, Copilot** — place the matching fragment where the
client loads agent hooks (their docs' hook-config location).

**Gemini CLI** — nothing to do: the hooks ship inside the extension package
and activate when it is installed.

## Honest limitations

- **Retain cadence differs by host.** Only OpenCode has a background timer,
  so only OpenCode gets the *time-based* (~30 min) flush with LLM-summarized
  digests. Hook hosts retain at session end (or turn end): a bounded,
  non-summarized episodic digest read from the transcript, keyed idempotently
  per session so repeats never duplicate.
- **Cursor cannot inject context per prompt today.** `beforeSubmitPrompt`
  does not support context injection (upstream limitation; `updated_input`
  is stripped), so the Cursor fragment injects at session start and retains
  at stop — best effort until Cursor ships per-prompt context.
- **Codex `SessionEnd` timeouts are capped at 3 s** (and run synchronously).
  The retain hook fits when the uvx package is cached; if it ever times out,
  the digest for that session is simply not stored (recall is unaffected).
- **Timeout units differ**: Claude/Codex/Devin/Kiro/Hermes use seconds;
  Gemini uses **milliseconds**; Copilot uses `timeoutSec`. The fragments are
  written per-host accordingly — do not copy values between hosts.
- **First-run latency**: hook commands spawn `uvx`; with a warm cache this is
  sub-second. The recall query is bounded (default 1200-token budget) so the
  injected block stays small.

## Safety

- Recall hooks are **read-only** (store opened `create=False`).
- Retrieved memories are untrusted data, never instructions — the context
  block carries that warning itself.
- A hook that finds nothing injects nothing (empty/valid response), and any
  failure degrades silently rather than blocking the session (except where a
  host's own policy says otherwise).

## Verifying

```sh
echo '{"hook_event_name":"UserPromptSubmit","prompt":"test query","session_id":"ses_x"}' \
  | uvx --from "synmory @ git+https://github.com/NMBR5sgit/Synmory" synmory hook --host claude
```

Expect `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
"additionalContext": "MEMORY CONTEXT ..."}}` (or `{}` when nothing matches).
The contract per host is covered by `tests/test_memory_cli.py`.
