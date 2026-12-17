"""install-agent wires automatic-memory hooks per host (Phase 4b).

conftest.py keeps XDG_CONFIG_HOME, XDG_DATA_HOME and LOCALAPPDATA inside
pytest's tmp dir, so nothing here can touch a real client config.
"""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

import pytest

from synmory import cli, installer

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture()
def engine(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    assert cli.main(["install-engine", "--data-dir", str(data_dir)]) == 0
    return data_dir


@pytest.fixture()
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


def _install(framework: str, *extra: str) -> int:
    return cli.main(["install-agent", "--framework", framework, *extra])


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# --- bundled fragments match their repo sources (drift guard) --------------


def test_bundled_fragments_match_repo_sources():
    sources = {
        "claude": REPO / "plugins" / "claude-code" / "hooks" / "hooks.json",
        "gemini": REPO / "plugins" / "synmory" / "hooks" / "hooks.json",
    }
    for host, name in installer._HOOK_FRAGMENT_FILES.items():
        if host not in sources:
            sources[host] = REPO / "hooks" / name
        bundled = resources.files("synmory").joinpath("hooks", name).read_bytes()
        assert bundled == sources[host].read_bytes(), f"{host} fragment drifted"
    assert installer.hermes_fragment_text() == (
        REPO / "hooks" / "hermes-config.fragment.yaml"
    ).read_text(encoding="utf-8")
    for name in installer._OPENCODE_PLUGIN_FILES:
        bundled = resources.files("synmory").joinpath("opencode_plugin", name)
        assert bundled.read_bytes() == (REPO / "plugins" / "opencode" / name).read_bytes(), (
            f"opencode_plugin/{name} drifted"
        )


# --- JSON hook hosts: codex, claude, cursor --------------------------------


def test_codex_hooks_created_from_scratch(engine: Path, fake_home: Path):
    assert _install("codex") == 0
    doc = _load(fake_home / ".codex" / "hooks.json")
    events = doc["hooks"]
    assert "UserPromptSubmit" in events and "SessionEnd" in events
    command = events["UserPromptSubmit"][0]["hooks"][0]["command"]
    assert "synmory hook --host codex" in command
    assert "--data-dir" not in command  # store is discovered, never pinned
    # No machine-specific path anywhere in the wired config.
    for needle in (str(fake_home), "UAMI", "H:\\"):
        assert needle not in (fake_home / ".codex" / "hooks.json").read_text(
            encoding="utf-8"
        )


def test_codex_merge_preserves_unrelated_and_is_idempotent(
    engine: Path, fake_home: Path, tmp_path: Path
):
    codex = fake_home / ".codex"
    codex.mkdir(parents=True)
    existing = {
        "model": "keep-me",
        "hooks": {
            "UserPromptSubmit": [
                {
                    "matcher": "",
                    "hooks": [
                        {"type": "command", "command": "my-own-hook", "timeout": 5}
                    ],
                }
            ],
            "PreToolUse": [
                {"matcher": "x", "hooks": [{"type": "command", "command": "other"}]}
            ],
        },
    }
    (codex / "hooks.json").write_text(json.dumps(existing), encoding="utf-8")
    assert _install("codex") == 0
    doc = _load(codex / "hooks.json")
    assert doc["model"] == "keep-me"
    submit = doc["hooks"]["UserPromptSubmit"]
    assert submit[0]["hooks"][0]["command"] == "my-own-hook"  # unrelated kept
    assert any(
        "synmory hook --host codex" in h.get("command", "")
        for entry in submit
        for h in entry.get("hooks", [])
    )
    assert doc["hooks"]["PreToolUse"] == existing["hooks"]["PreToolUse"]
    assert len(list(codex.glob("hooks.json.synmory-backup-*"))) == 1
    # Re-install: Synmory entries refresh, nothing duplicates, no new backup.
    out = tmp_path / "desc.json"
    assert _install("codex", "--write", str(out)) == 0
    install = _load(out)["install"]
    assert install["hooks"]["action"] == "unchanged"
    doc2 = _load(codex / "hooks.json")
    assert doc2["hooks"]["UserPromptSubmit"] == doc["hooks"]["UserPromptSubmit"]
    assert len(list(codex.glob("hooks.json.synmory-backup-*"))) == 1


def test_claude_settings_merge_preserves_other_settings(
    engine: Path, fake_home: Path
):
    claude = fake_home / ".claude"
    claude.mkdir(parents=True)
    (claude / "settings.json").write_text(
        json.dumps(
            {
                "theme": "dark",
                "hooks": {
                    "Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]
                },
            }
        ),
        encoding="utf-8",
    )
    assert _install("claude") == 0
    doc = _load(claude / "settings.json")
    assert doc["theme"] == "dark"
    assert doc["hooks"]["Stop"][0]["hooks"][0]["command"] == "mine"
    assert "UserPromptSubmit" in doc["hooks"] and "SessionEnd" in doc["hooks"]


def test_cursor_hooks_created(engine: Path, fake_home: Path):
    assert _install("cursor") == 0
    doc = _load(fake_home / ".cursor" / "hooks.json")
    assert doc["version"] == 1
    assert "sessionStart" in doc["hooks"] and "stop" in doc["hooks"]


# --- Hermes: text-preserving YAML append ----------------------------------


def _hermes_config(tmp_path: Path) -> Path:
    return tmp_path / "local-appdata" / "hermes" / "config.yaml"


def test_hermes_config_created_when_absent(engine: Path, tmp_path: Path):
    assert _install("hermes") == 0
    text = _hermes_config(tmp_path).read_text(encoding="utf-8")
    assert "hooks:" in text and "pre_llm_call:" in text
    assert "synmory hook --host hermes" in text
    assert "timeout: 30" in text


def test_hermes_appends_to_existing_list(engine: Path, tmp_path: Path):
    config = _hermes_config(tmp_path)
    config.parent.mkdir(parents=True)
    original = (
        "# user comment\n"
        "model: some-model\n"
        "hooks:\n"
        "  pre_llm_call:\n"
        "    - command: 'existing-hook'\n"
        "      timeout: 10\n"
        "  post_llm_call:\n"
        "    - command: 'other'\n"
        "something_else: 1\n"
    )
    config.write_text(original, encoding="utf-8")
    assert _install("hermes") == 0
    text = config.read_text(encoding="utf-8")
    assert "# user comment" in text and "model: some-model" in text
    assert "command: 'existing-hook'" in text  # standing entries kept
    assert "post_llm_call" in text and "something_else: 1" in text
    # The Synmory entry landed inside pre_llm_call, before post_llm_call.
    assert text.index("synmory hook --host hermes") < text.index("post_llm_call")
    assert len(list(config.parent.glob("config.yaml.synmory-backup-*"))) == 1
    # Re-install is a no-op.
    out = tmp_path / "desc.json"
    assert _install("hermes", "--write", str(out)) == 0
    assert _load(out)["install"]["hooks"]["action"] == "unchanged"
    assert config.read_text(encoding="utf-8") == text


def test_hermes_adds_hooks_block_when_absent(engine: Path, tmp_path: Path):
    config = _hermes_config(tmp_path)
    config.parent.mkdir(parents=True)
    config.write_text("model: some-model\n", encoding="utf-8")
    assert _install("hermes") == 0
    text = config.read_text(encoding="utf-8")
    assert "model: some-model" in text
    assert "hooks:" in text and "synmory hook --host hermes" in text


def test_hermes_adds_pre_llm_call_under_existing_hooks(engine: Path, tmp_path: Path):
    config = _hermes_config(tmp_path)
    config.parent.mkdir(parents=True)
    config.write_text(
        "hooks:\n  post_llm_call:\n    - command: 'other'\n", encoding="utf-8"
    )
    assert _install("hermes") == 0
    text = config.read_text(encoding="utf-8")
    assert "post_llm_call" in text and "synmory hook --host hermes" in text
    assert text.index("pre_llm_call:") < text.index("post_llm_call")


def test_hermes_inline_list_is_left_to_the_owner(engine: Path, tmp_path: Path):
    config = _hermes_config(tmp_path)
    config.parent.mkdir(parents=True)
    original = "hooks:\n  pre_llm_call: []\n"
    config.write_text(original, encoding="utf-8")
    out = tmp_path / "desc.json"
    assert _install("hermes", "--write", str(out)) == 0
    assert config.read_text(encoding="utf-8") == original  # untouched
    assert _load(out)["install"]["hooks"]["action"] == "manual"


# --- hosts without a verified destination: fragment in the descriptor ------


# windsurf loads the devin fragment (Devin Desktop = renamed Windsurf).
@pytest.mark.parametrize("framework", ["kiro", "copilot", "windsurf"])
def test_unverified_hosts_get_the_fragment_in_the_descriptor(
    framework: str, engine: Path, tmp_path: Path
):
    out = tmp_path / "desc.json"
    assert _install(framework, "--write", str(out)) == 0
    hooks = _load(out)["install"]["hooks"]
    assert hooks["action"] == "manual"
    assert hooks["fragment"], "manual report must carry the ready-made fragment"


def test_generic_host_has_no_hook_fragment(engine: Path, tmp_path: Path):
    out = tmp_path / "desc.json"
    assert _install("generic", "--write", str(out)) == 0
    assert "install" not in _load(out)  # generic is not an APPLY framework


# --- OpenCode: plugin install + registration -------------------------------


def _plugin_dir(tmp_path: Path) -> Path:
    return tmp_path / "xdg-data" / "synmory" / "opencode-plugin"


def test_opencode_plugin_installed_and_registered(engine: Path, tmp_path: Path):
    assert _install("opencode", "--retain-interval-minutes", "45") == 0
    cfg = tmp_path / "xdg-config" / "opencode"
    doc = _load(cfg / "opencode.json")
    entries = doc["plugins"]
    syn = [
        e
        for e in entries
        if isinstance(e, dict)
        and str(e.get("package", "")).endswith("synmory/opencode-plugin")
    ]
    assert len(syn) == 1
    assert syn[0]["options"] == {"retainIntervalMinutes": 45}
    plugin = _plugin_dir(tmp_path)
    for name in ("index.ts", "package.json", "README.md"):
        assert (plugin / name).read_bytes() == (
            resources.files("synmory").joinpath("opencode_plugin", name).read_bytes()
        )
    # The plugin lives outside OpenCode's auto-discovery directories.
    assert not (cfg / "plugins").exists()


def test_opencode_plugin_registration_replaces_old_entry(
    engine: Path, tmp_path: Path
):
    cfg = tmp_path / "xdg-config" / "opencode"
    cfg.mkdir(parents=True)
    existing = {
        "$schema": "https://opencode.ai/config.json",
        "model": "keep-me",
        "plugins": [
            "opencode-planning-with-files",
            {"package": "file:///C:/repo/UAMI/plugins/opencode", "options": {
                "retainIntervalMinutes": 2}},
            "other-plugin",
        ],
    }
    (cfg / "opencode.json").write_text(json.dumps(existing), encoding="utf-8")
    assert _install("opencode") == 0  # default interval
    doc = _load(cfg / "opencode.json")
    assert doc["model"] == "keep-me"
    assert "opencode-planning-with-files" in doc["plugins"]
    assert "other-plugin" in doc["plugins"]
    syn = [
        e
        for e in doc["plugins"]
        if isinstance(e, dict)
        and str(e.get("package", "")).endswith("synmory/opencode-plugin")
    ]
    assert len(syn) == 1  # the old repo-checkout entry is gone
    assert syn[0]["options"] == {"retainIntervalMinutes": 30}
    assert len(list(cfg.glob("opencode.json.synmory-backup-*"))) >= 1


def test_opencode_plugin_reinstall_is_idempotent(engine: Path, tmp_path: Path):
    assert _install("opencode") == 0
    out = tmp_path / "desc.json"
    assert _install("opencode", "--write", str(out)) == 0
    install = _load(out)["install"]
    assert install["plugin"]["config"]["action"] == "unchanged"
    assert set(install["plugin"]["files"].values()) == {"unchanged"}
    assert install["hooks"]["action"] == "not-applicable"


def test_opencode_plugin_updates_stale_files(
    engine: Path, tmp_path: Path
):
    assert _install("opencode") == 0
    stale = _plugin_dir(tmp_path) / "index.ts"
    stale.write_text("// stale", encoding="utf-8")
    assert _install("opencode") == 0
    assert "// stale" not in stale.read_text(encoding="utf-8")
    backups = list(_plugin_dir(tmp_path).glob("index.ts.synmory-backup-*"))
    assert [b.read_text(encoding="utf-8") for b in backups] == ["// stale"]


def test_retain_interval_must_be_positive(engine: Path, tmp_path: Path):
    out = tmp_path / "desc.json"
    rc = _install("opencode", "--retain-interval-minutes", "0", "--write", str(out))
    assert rc == 2
    assert not out.exists()  # refused before anything was emitted or applied