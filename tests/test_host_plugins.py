"""Host-native plugin packages for agents that do not parse Agent Plugins 1.0.

The repository ships two thin host packages under ``plugins/``:

* ``plugins/claude-code/`` -- Claude Code plugin (``.claude-plugin/plugin.json``
  manifest + ``.mcp.json`` stdio server + skill), with the repository root
  doubling as the Claude marketplace (``.claude-plugin/marketplace.json``).
* ``plugins/synmory/`` -- Gemini CLI extension (``gemini-extension.json`` +
  ``GEMINI.md`` context + skill).

These tests pin the host-specific contract and the same no-second-store
invariants as the Agent Plugins package: the memory tools come from the
registered engine discovered by ``synmory serve``, launched via ``uvx`` from
the public git repo. The memory skill must stay byte-identical across all
three packages (standard, Claude Code, Gemini).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
STANDARD_DIR = REPO / "agent-plugin"
CLAUDE_DIR = REPO / "plugins" / "claude-code"
GEMINI_DIR = REPO / "plugins" / "synmory"

PLUGIN_NAME = "synmory"
REPO_URL = "https://github.com/NMBR5sgit/Synmory"
GIT_SPEC = f"{PLUGIN_NAME} @ git+{REPO_URL}"


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Shared invariants: launch config, no-second-store, skill parity
# ---------------------------------------------------------------------------


def _assert_no_second_store(server: dict) -> None:
    env = server.get("env", {})
    assert "SYNMORY_DATA_DIR" not in env
    values = [*env.values(), *server.get("args", []), server.get("cwd", "")]
    for value in values:
        assert "--data-dir" not in value
        assert "${PLUGIN_DATA}" not in value
    # The store path must come from the machine registration record via
    # ``synmory serve`` discovery, never from the package: no owner storage
    # locations or absolute paths may appear anywhere in the launch config.
    for value in values:
        assert not Path(str(value)).is_absolute()


def _assert_uvx_launcher(server: dict) -> None:
    # Host packages must be self-contained: uvx installs the engine from the
    # public repo, so users need no local checkout. (The Agent Plugins
    # package instead launches the bare ``synmory`` executable, because that
    # standard resolves commands by platform search rules.)
    assert server["command"] == "uvx"
    assert server["args"][:2] == ["--from", GIT_SPEC]
    # The entrypoint name follows the --from requirement, then the subcommand.
    assert server["args"][2:] == [PLUGIN_NAME, "serve"]
    _assert_no_second_store(server)


@pytest.fixture(scope="module")
def claude_manifest() -> dict:
    return _read_json(CLAUDE_DIR / ".claude-plugin" / "plugin.json")


@pytest.fixture(scope="module")
def claude_mcp() -> dict:
    return _read_json(CLAUDE_DIR / ".mcp.json")


@pytest.fixture(scope="module")
def gemini_manifest() -> dict:
    return _read_json(GEMINI_DIR / "gemini-extension.json")


# ---------------------------------------------------------------------------
# Claude Code plugin
# ---------------------------------------------------------------------------


def test_claude_package_layout(claude_manifest: dict) -> None:
    assert (CLAUDE_DIR / ".claude-plugin" / "plugin.json").is_file()
    assert (CLAUDE_DIR / ".mcp.json").is_file()
    assert (CLAUDE_DIR / "skills" / PLUGIN_NAME / "SKILL.md").is_file()
    entries = {path.name for path in CLAUDE_DIR.iterdir()}
    assert entries == {".claude-plugin", ".mcp.json", "skills", "README.md", "icon.png", "hooks"}
    # Automatic-memory hooks ship inside the package (UserPromptSubmit recall
    # + SessionEnd retain), in the plugin wrapper format.
    hooks_doc = _read_json(CLAUDE_DIR / "hooks" / "hooks.json")
    assert "hooks" in hooks_doc
    assert "UserPromptSubmit" in hooks_doc["hooks"]
    assert "SessionEnd" in hooks_doc["hooks"]
    # The manifest's icon must resolve to a real file in the package.
    icon = claude_manifest.get("icon", "")
    if icon:
        assert (CLAUDE_DIR / icon.lstrip("./")).is_file()
    # A CLAUDE.md at the plugin root would be treated as context and warned
    # about by ``claude plugin validate``.
    assert not (CLAUDE_DIR / "CLAUDE.md").exists()


def test_claude_manifest_identity(claude_manifest: dict) -> None:
    assert claude_manifest["name"] == PLUGIN_NAME
    assert re.match(r"^\d+\.\d+\.\d+$", claude_manifest["version"])
    assert claude_manifest["description"].strip()
    assert claude_manifest["homepage"] == REPO_URL
    assert claude_manifest["repository"] == REPO_URL
    assert claude_manifest["author"]["name"].strip()


def test_claude_single_stdio_server(claude_mcp: dict) -> None:
    servers = claude_mcp["mcpServers"]
    assert list(servers) == [PLUGIN_NAME]
    server = servers[PLUGIN_NAME]
    _assert_uvx_launcher(server)
    assert server["env"] == {"SYNMORY_AGENT_ID": "agent:claude"}


def test_claude_marketplace() -> None:
    market = _read_json(REPO / ".claude-plugin" / "marketplace.json")
    assert market["name"] == "synmory"
    assert market["owner"]["name"] == "NMBR5sgit"
    entries = market["plugins"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["name"] == PLUGIN_NAME
    assert entry["source"] == "./plugins/claude-code"
    # Setting ``version`` on the entry alongside plugin.json triggers a
    # ``claude plugin validate`` warning: plugin.json wins, the entry must
    # not carry it.
    assert "version" not in entry
    # The source directory must exist relative to the marketplace root.
    assert (REPO / entry["source"] / ".claude-plugin" / "plugin.json").is_file()


# ---------------------------------------------------------------------------
# Gemini CLI extension
# ---------------------------------------------------------------------------


def test_gemini_package_layout() -> None:
    assert (GEMINI_DIR / "gemini-extension.json").is_file()
    assert (GEMINI_DIR / "GEMINI.md").is_file()
    assert (GEMINI_DIR / "skills" / PLUGIN_NAME / "SKILL.md").is_file()
    entries = {path.name for path in GEMINI_DIR.iterdir()}
    assert entries == {"gemini-extension.json", "GEMINI.md", "skills", "README.md", "hooks"}
    # Automatic-memory hooks ship inside the extension (BeforeAgent recall +
    # SessionEnd retain); Gemini timeouts are milliseconds.
    hooks_doc = _read_json(GEMINI_DIR / "hooks" / "hooks.json")
    assert "BeforeAgent" in hooks_doc["hooks"]
    assert "SessionEnd" in hooks_doc["hooks"]
    for group in hooks_doc["hooks"].values():
        for hook in group[0]["hooks"]:
            assert hook["timeout"] >= 1000, "gemini hook timeouts are milliseconds"


def test_gemini_manifest_identity(gemini_manifest: dict) -> None:
    # gemini-cli convention: the directory name must match the manifest name.
    assert gemini_manifest["name"] == PLUGIN_NAME
    assert GEMINI_DIR.name == gemini_manifest["name"]
    assert re.match(r"^\d+\.\d+\.\d+$", gemini_manifest["version"])
    assert gemini_manifest["description"].strip()
    assert gemini_manifest["contextFileName"] == "GEMINI.md"


def test_gemini_single_stdio_server(gemini_manifest: dict) -> None:
    servers = gemini_manifest["mcpServers"]
    assert list(servers) == [PLUGIN_NAME]
    server = servers[PLUGIN_NAME]
    _assert_uvx_launcher(server)
    assert server["env"] == {"SYNMORY_AGENT_ID": "agent:gemini"}


# ---------------------------------------------------------------------------
# Cross-package: skill parity and standard-package untouched semantics
# ---------------------------------------------------------------------------


def test_skill_is_byte_identical_across_packages() -> None:
    canonical = (STANDARD_DIR / "skills" / PLUGIN_NAME / "SKILL.md").read_bytes()
    assert (CLAUDE_DIR / "skills" / PLUGIN_NAME / "SKILL.md").read_bytes() == canonical
    assert (GEMINI_DIR / "skills" / PLUGIN_NAME / "SKILL.md").read_bytes() == canonical


def test_standard_package_launch_still_bare() -> None:
    # The Agent Plugins package keeps its bare-``synmory`` launcher; the
    # uvx-based launchers are host-specific only.
    mcp = _read_json(STANDARD_DIR / "mcp.json")
    server = mcp["mcpServers"][PLUGIN_NAME]
    assert server["command"] == PLUGIN_NAME
    assert server["args"] == ["serve"]


# ---------------------------------------------------------------------------
# Repo-root hook fragments (hosts without a shipped plugin package)
# ---------------------------------------------------------------------------

HOOKS_DIR = REPO / "hooks"
# Fragments whose file is JSON and must parse + carry a recall command.
_JSON_HOOK_FRAGMENTS = {
    "codex-hooks.json": "codex",
    "cursor-hooks.json": "cursor",
    "kiro-hooks.json": "kiro",
    "copilot-hooks.json": "copilot",
    "devin-hooks.json": "devin",
}


def test_hooks_directory_exists_and_documented() -> None:
    assert HOOKS_DIR.is_dir()
    assert (HOOKS_DIR / "README.md").is_file()


@pytest.mark.parametrize("name", sorted(_JSON_HOOK_FRAGMENTS))
def test_hook_fragment_parses_and_has_no_machine_path(name: str) -> None:
    path = HOOKS_DIR / name
    assert path.is_file(), f"missing hook fragment {name}"
    doc = _read_json(path)  # must parse
    text = path.read_text(encoding="utf-8")
    # No absolute machine paths and no pinned data dir in any shipped fragment.
    assert "--data-dir" not in text
    for marker in ("C:\\", "C:/", "/Users/", "/home/", "AppData"):
        assert marker not in text, f"{name} contains a machine-specific path"


def test_codex_fragment_recalls_and_retains() -> None:
    doc = _read_json(HOOKS_DIR / "codex-hooks.json")
    hooks = doc["hooks"]
    assert "UserPromptSubmit" in hooks and "SessionEnd" in hooks
    cmds = " ".join(
        h.get("command", "")
        for group in hooks.values()
        for h in group[0]["hooks"]
    )
    assert "--host codex" in cmds
    assert "--mode retain" in cmds


def test_hermes_fragment_is_yaml_and_recalls() -> None:
    text = (HOOKS_DIR / "hermes-config.fragment.yaml").read_text(encoding="utf-8")
    assert "pre_llm_call" in text
    assert "--host hermes" in text
    for marker in ("C:\\", "C:/", "/Users/", "/home/", "AppData"):
        assert marker not in text


def test_opencode_plugin_ships_in_repo() -> None:
    oc = REPO / "plugins" / "opencode"
    assert (oc / "package.json").is_file()
    assert (oc / "index.ts").is_file()
    assert (oc / "README.md").is_file()
    # The OpenCode package must also be free of machine-specific paths.
    text = (oc / "index.ts").read_text(encoding="utf-8")
    for marker in ("C:\\", "C:/", "/Users/", "/home/", "AppData"):
        assert marker not in text