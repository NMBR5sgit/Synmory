# Synmory — Agent Plugins package

This directory is a conformant **[Agent Plugins 1.0](https://agent-plugins.org)**
package (the open, vendor-neutral plugin standard): one manifest, one stdio
MCP server, one skill. It is a thin adapter over the Synmory engine — it never
bundles or duplicates the memory engine (UAMI Master Technical Specification
§13.1).

## Layout

```text
agent-plugin/
├── plugin.json               # Agent Plugins manifest (name: synmory)
├── mcp.json                  # stdio MCP server: synmory serve
├── README.md                 # this file
└── skills/
    └── synmory/
        └── SKILL.md          # Agent Skills skill: how to use the memory tools
```

## Prerequisites

1. The Synmory **engine** is installed and registered on the machine
   (`synmory install-engine`, guided — see `docs/install.md` Stage 1).
2. The `synmory` console script is on the PATH the client uses to launch
   plugins (the venv `Scripts`/`bin` directory, or pipx).

The MCP entry runs `synmory serve` with no arguments: the server discovers the
shared store from the machine registration record, so the package carries no
data directory, no credentials, and never creates a second store.

## Install

Installation, distribution, and enablement are client-managed and outside the
portable specification. In an Agent Plugins–capable client (Codex, Cursor,
GitHub Copilot, Kiro, VS Code, …), install this package from the repository or
from this directory. Hosts with their own plugin format (Claude Code,
Gemini CLI) have thin adapter packages under [`plugins/`](../plugins/);
frameworks without either keep using `synmory install-agent --framework
<label>` descriptors instead.

## Identity and scope

By default the server starts as `local-agent` in the `shared` namespace.
Clients that support per-server environment variables may set:

- `SYNMORY_AGENT_ID` — logical agent identity (e.g. `agent:codex`)
- `SYNMORY_NAMESPACES` — comma-separated visibility scope (default `shared`)

## Validation

```sh
python -m pytest tests/test_agent_plugin.py
```

validates the manifest and MCP configuration against the canonical Agent
Plugins 1.0.0 schemas vendored verbatim under `schemas/agent-plugins-1.0.0/`.
