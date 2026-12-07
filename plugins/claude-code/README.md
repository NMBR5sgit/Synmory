# Synmory — Claude Code plugin

Claude Code plugin for the Synmory shared memory store. Thin adapter over the
installed engine: it never bundles or duplicates the engine, carries no data
directory, and never creates a second store.

## Layout

```text
plugins/claude-code/
├── .claude-plugin/
│   └── plugin.json           # Claude Code manifest (name: synmory)
├── .mcp.json                 # stdio MCP server: uvx … synmory serve
├── README.md                 # this file
└── skills/
    └── synmory/
        └── SKILL.md          # memory skill (byte-identical across packages)
```

The repository root is also the Claude marketplace
([`.claude-plugin/marketplace.json`](../../.claude-plugin/marketplace.json));
this directory is its `synmory` plugin source.

## Install

```text
/plugin marketplace add NMBR5sgit/Synmory
/plugin install synmory@synmory
```

## Prerequisites

1. Synmory engine installed and registered (`synmory install-engine`; see
   [`docs/install.md`](../../docs/install.md) Stage 1).
2. [`uv`](https://docs.astral.sh/uv/) on PATH — the MCP entry runs
   `uvx --from "synmory @ git+https://github.com/NMBR5sgit/Synmory" synmory
   serve`, which installs the engine from the public repo on first launch.
   To use a local checkout instead, edit `.mcp.json` (e.g.
   `synmory @ file:///<install-dir>`).

## Verification status

Manifest and marketplace validated with `claude plugin validate`
(Claude Code v2.1.328); `tests/test_host_plugins.py` pins the manifest,
marketplace entry, launcher, and skill parity. The `uvx` launch spec was
smoke-tested end-to-end (MCP initialize + tools/list) on Windows.

## Notes

- No `CLAUDE.md` at the plugin root: Claude Code would treat it as context and
  warn during validation.
- The marketplace entry deliberately omits `version`: `plugin.json` wins and a
  duplicated entry `version` triggers a validate warning.
- Identity: `SYNMORY_AGENT_ID=agent:claude`.