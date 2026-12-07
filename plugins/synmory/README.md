# Synmory — Gemini CLI extension

Gemini CLI extension for the Synmory shared memory store. Thin adapter over
the installed engine: it never bundles or duplicates the engine, carries no
data directory, and never creates a second store.

## Layout

```text
plugins/synmory/
├── gemini-extension.json     # extension manifest (name: synmory)
├── GEMINI.md                 # tiny always-on context pointing at the tools
├── README.md                 # this file
└── skills/
    └── synmory/
        └── SKILL.md          # memory skill (byte-identical across packages)
```

The directory name matches the manifest name (`synmory`), as the gemini-cli
convention requires. Skills are auto-discovered from `skills/`.

## Install

Gemini installs extensions from a GitHub URL or a local path and copies the
extension at install time. Subdirectory installs from GitHub are not
documented, so install from a clone of the repository:

```sh
git clone https://github.com/NMBR5sgit/Synmory
gemini extensions install <clone-dir>/plugins/synmory
```

Restart the Gemini CLI afterwards; management commands do not work inside an
interactive session.

## Prerequisites

1. Synmory engine installed and registered (`synmory install-engine`; see
   [`docs/install.md`](../../docs/install.md) Stage 1).
2. [`uv`](https://docs.astral.sh/uv/) on PATH — the MCP entry runs
   `uvx --from "synmory @ git+https://github.com/NMBR5sgit/Synmory" synmory
   serve`, which installs the engine from the public repo on first launch.
3. **Registration caveat:** Gemini may sanitize the environment of MCP
   servers. If the tools never appear, check that the child process can read
   the platform registration record (Windows: `%LOCALAPPDATA%\synmory\engine.json`;
   override with `SYNMORY_REGISTRATION_DIR`). Do not pin a data directory in
   this package — that would create a second store.

## Verification status

Manifest fields follow the gemini-cli extension reference, but this package
has **not** been live-verified against a running Gemini CLI (no Gemini CLI on
the verification machine at packaging time). `tests/test_host_plugins.py`
pins the manifest, launcher, and skill parity.

## Notes

- `GEMINI.md` is always-on context: keep it tiny (it is).
- Identity: `SYNMORY_AGENT_ID=agent:gemini`.