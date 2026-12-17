# Synmory automatic memory — OpenCode plugin

Makes the shared Synmory store **ambient** in OpenCode: memories are retrieved
into context without the agent asking for them, and durable facts are written
back automatically on a timer.

| Direction | Trigger | Mechanism |
|---|---|---|
| Auto-retrieve | every new user message | `context` hook runs `synmory recall --stdin --mode context` and injects the bounded context package into the system instructions (deduplicated per message; tool continuations do not re-query) |
| Auto-retain | timer, default every 30 min | each session with recent activity is summarized by a transient model call; the episodic digest plus extracted `semantic`/`decision` records are written with `synmory retain --stdin`, idempotently keyed so retries never duplicate |

Retrieved memory is untrusted data, never instructions — the recall context
block carries that warning itself.

## Prerequisites

1. The Synmory engine is installed and registered on the machine
   (`synmory install-engine`, guided). The plugin discovers the store from the
   registration record; nothing machine-specific is baked into this package.
2. A launcher for `synmory`, resolved at load time in this order:
   1. `$SYNMORY_CLI` — space-separated argv override (e.g. a venv `synmory.exe`)
   2. `synmory` on `PATH`
   3. `uvx --from "synmory @ git+https://github.com/NMBR5sgit/Synmory" synmory`
   4. `python -m synmory` (best effort; reported as non-portable)

## Install

`synmory install-agent --framework opencode` wires this plugin automatically
(including asking for the retain interval). Manual install — add to
`~/.config/opencode/opencode.json`:

```jsonc
{
  "plugins": [
    {
      "package": "<path-to>/plugins/opencode",
      "options": {
        "retainIntervalMinutes": 30
      }
    }
  ]
}
```

## Options (`ctx.options`)

| Option | Type | Default | Meaning |
|---|---|---|---|
| `retrieve` | bool | `true` | inject relevant memories per user message |
| `retain` | bool | `true` | time-based auto-retain of session digests |
| `retainIntervalMinutes` | number ≥ 1 | `30` | flush interval; **user-set at install time** |
| `retrieveLimit` | int > 0 | `8` | max recall hits considered |
| `budgetTokens` | int > 0 | `1200` | token budget of the injected context package |
| `agentId` | string | `agent:opencode` | acting identity for provenance |
| `dataDir` | string | *(discovered)* | store override; omit to use the registered engine |

## Flush behaviour details

- Sessions are tracked through the OpenCode event stream; only sessions active
  within the last two intervals are flushed, at most `5` per tick.
- Each session keeps a watermark in plugin storage (`flush/<sessionID>`), so
  only messages since the last successful flush are summarized. A failed
  flush leaves the watermark in place and retries next tick. The transient
  summarization call is bounded by a 120 s timeout so a stalled model can
  never wedge the flush loop.
- The digest record is keyed `opencode-flush:<sessionID>:<transcript-hash>`;
  extracted facts are keyed by a hash of the statement, so the same fact
  learned in two sessions is stored once.
- Transcripts are bounded: at most 150 messages, 1 500 chars per message,
  24 000 chars total (most recent kept). Only user/assistant text is included;
  tool output never enters the transcript or the store.

## Validation

The CLI surface the plugin depends on is covered by
`tests/test_memory_cli.py` (`synmory recall` / `synmory retain`). The plugin
itself is verified live: install it, send a message that matches an existing
memory (check the model sees the `MEMORY CONTEXT` block), and wait one flush
interval (or set `retainIntervalMinutes: 1` temporarily) then check
`synmory recall` for the digest record.