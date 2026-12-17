"""install-agent --framework opencode applies the MCP entry and the skill.

conftest.py points XDG_CONFIG_HOME at a per-test tmp dir, so the default
OpenCode config directory resolved here is never the real one.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory import cli
from synmory.installer import bundled_skill, opencode_config_dir

REPO = Path(__file__).resolve().parents[1]
CANONICAL_SKILL = REPO / "agent-plugin" / "skills" / "synmory" / "SKILL.md"


@pytest.fixture()
def engine(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    assert cli.main(["install-engine", "--data-dir", str(data_dir)]) == 0
    return data_dir


def _install(*extra: str) -> int:
    return cli.main(
        ["install-agent", "--framework", "opencode", "--agent-id", "agent:opencode", *extra]
    )


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_packaged_skill_matches_canonical():
    assert bundled_skill() == CANONICAL_SKILL.read_bytes()


def test_default_config_dir_is_hermetic(tmp_path: Path):
    assert opencode_config_dir() == tmp_path / "xdg-config" / "opencode"


def test_fresh_install_creates_config_and_skill(engine: Path, tmp_path: Path):
    assert _install() == 0
    cfg_dir = tmp_path / "xdg-config" / "opencode"
    doc = _load(cfg_dir / "opencode.json")
    server = doc["mcp"]["servers"]["synmory"]
    assert server["type"] == "local"
    # Portable: ends in `serve`, pins neither the data dir nor (when a
    # launcher is on PATH) an interpreter path.
    assert server["command"][-1] == "serve"
    assert "--data-dir" not in server["command"]
    assert "SYNMORY_DATA_DIR" not in server["environment"]
    assert str(engine) not in json.dumps(doc)
    assert server["environment"]["SYNMORY_AGENT_ID"] == "agent:opencode"
    skill = cfg_dir / "skills" / "synmory" / "SKILL.md"
    assert skill.read_bytes() == CANONICAL_SKILL.read_bytes()


def test_merge_preserves_unrelated_settings(engine: Path, tmp_path: Path):
    cfg_dir = tmp_path / "xdg-config" / "opencode"
    cfg_dir.mkdir(parents=True)
    existing = {
        "$schema": "https://opencode.ai/config.json",
        "model": "provider/model-x",
        "providers": {"p": {"options": {"apiKey": "{env:P_KEY}"}}},
        "mcp": {
            "servers": {
                "other": {"type": "local", "command": ["other-mcp"]},
                "synmory": {
                    "type": "local",
                    "command": ["old-python", "-m", "synmory", "serve"],
                    "enabled": True,
                    "timeout": {"request": 30000},
                },
            },
            "synmory": {"type": "local", "command": ["legacy"]},
        },
    }
    (cfg_dir / "opencode.json").write_text(json.dumps(existing), encoding="utf-8")
    assert _install() == 0
    doc = _load(cfg_dir / "opencode.json")
    assert doc["model"] == existing["model"]
    assert doc["providers"] == existing["providers"]
    assert doc["mcp"]["servers"]["other"] == existing["mcp"]["servers"]["other"]
    server = doc["mcp"]["servers"]["synmory"]
    assert server["command"][0] != "old-python"
    assert server["timeout"] == {"request": 30000}  # owner-added field kept
    assert "SYNMORY_DATA_DIR" not in server["environment"]
    assert "enabled" not in server  # deprecated V1 field dropped
    assert "synmory" not in doc["mcp"]  # legacy V1 entry removed
    # One apply can back up opencode.json twice (MCP entry, then the plugin
    # registration); the first backup holds the owner's original file.
    backups = sorted(cfg_dir.glob("opencode.json.synmory-backup-*"))
    assert len(backups) == 2
    assert json.loads(backups[0].read_text(encoding="utf-8")) == existing


def test_reinstall_is_idempotent(engine: Path, tmp_path: Path):
    out = tmp_path / "desc.json"
    assert _install() == 0
    assert _install("--write", str(out)) == 0
    install = _load(out)["install"]
    assert install["config"]["action"] == "unchanged"
    assert install["skill"]["action"] == "unchanged"
    cfg_dir = tmp_path / "xdg-config" / "opencode"
    assert not list(cfg_dir.rglob("*synmory-backup-*"))


def test_changed_skill_is_backed_up_then_replaced(engine: Path, tmp_path: Path):
    skill = tmp_path / "xdg-config" / "opencode" / "skills" / "synmory" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("stale", encoding="utf-8")
    assert _install() == 0
    assert skill.read_bytes() == CANONICAL_SKILL.read_bytes()
    backups = list(skill.parent.glob("SKILL.md.synmory-backup-*"))
    assert [b.read_text(encoding="utf-8") for b in backups] == ["stale"]


def test_no_apply_touches_nothing(engine: Path, tmp_path: Path):
    out = tmp_path / "desc.json"
    assert _install("--no-apply", "--write", str(out)) == 0
    assert not (tmp_path / "xdg-config").exists()
    assert "install" not in _load(out)


def test_explicit_config_dir(engine: Path, tmp_path: Path):
    target = tmp_path / "custom"
    assert _install("--config-dir", str(target)) == 0
    assert (target / "opencode.json").is_file()
    assert (target / "skills" / "synmory" / "SKILL.md").is_file()
    assert not (tmp_path / "xdg-config").exists()


def test_jsonc_is_never_rewritten(engine: Path, tmp_path: Path):
    cfg_dir = tmp_path / "xdg-config" / "opencode"
    cfg_dir.mkdir(parents=True)
    jsonc = cfg_dir / "opencode.jsonc"
    jsonc.write_text('{\n  // keep me\n  "model": "x",\n}\n', encoding="utf-8")
    out = tmp_path / "desc.json"
    assert _install("--write", str(out)) == 0
    assert "// keep me" in jsonc.read_text(encoding="utf-8")
    assert not (cfg_dir / "opencode.json").exists()
    install = _load(out)["install"]
    assert install["config"]["action"] == "manual"
    assert install["skill"]["action"] == "created"


def test_unparseable_config_is_left_alone(engine: Path, tmp_path: Path):
    cfg_dir = tmp_path / "xdg-config" / "opencode"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "opencode.json").write_text("{not json", encoding="utf-8")
    out = tmp_path / "desc.json"
    assert _install("--write", str(out)) == 0
    assert (cfg_dir / "opencode.json").read_text(encoding="utf-8") == "{not json"
    assert _load(out)["install"]["config"]["action"] == "manual"


def test_unsupported_frameworks_do_not_apply(engine: Path, tmp_path: Path):
    assert cli.main(["install-agent", "--framework", "generic"]) == 0
    assert not (tmp_path / "xdg-config").exists()


@pytest.fixture()
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


@pytest.mark.parametrize(
    ("framework", "parts", "home_dirs", "hooks_action"),
    [
        ("claude", (".claude", "skills"), [".claude"], "created"),
        ("gemini", (".gemini", "skills"), [".gemini"], "bundled"),
        ("cursor", (".cursor", "skills"), [".cursor"], "created"),
        # Codex hooks live in their own ~/.codex directory next to ~/.agents.
        ("codex", (".agents", "skills"), [".agents", ".codex"], "created"),
    ],
)
def test_skill_installs_for_other_hosts(
    framework: str,
    parts: tuple[str, ...],
    home_dirs: list[str],
    hooks_action: str,
    engine: Path,
    fake_home: Path,
    tmp_path: Path,
):
    out = tmp_path / "desc.json"
    rc = cli.main(
        ["install-agent", "--framework", framework, "--write", str(out)]
    )
    assert rc == 0
    skill = fake_home.joinpath(*parts, "synmory", "SKILL.md")
    assert skill.read_bytes() == CANONICAL_SKILL.read_bytes()
    install = _load(out)["install"]
    assert install["skill"]["action"] == "created"
    # MCP entry for these hosts stays a hint; hooks wiring is the only
    # extra machine change (see tests/test_installer_hooks.py).
    assert install["config"]["action"] == "manual"
    assert install["hooks"]["action"] == hooks_action
    assert sorted(p.name for p in fake_home.iterdir()) == home_dirs


def test_explicit_skills_dir_and_no_machine_paths_in_skill(engine: Path, tmp_path: Path):
    target = tmp_path / "anywhere"
    rc = cli.main(
        ["install-agent", "--framework", "claude", "--skills-dir", str(target)]
    )
    assert rc == 0
    text = (target / "synmory" / "SKILL.md").read_text(encoding="utf-8")
    for needle in ("C:\\", "H:\\", "/home/", "/Users/", "UAMI"):
        assert needle not in text


def test_pin_data_dir_keeps_legacy_form(engine: Path, tmp_path: Path):
    out = tmp_path / "desc.json"
    assert _install("--pin-data-dir", "--write", str(out)) == 0
    server = _load(out)["server"]
    assert server["environment"]["SYNMORY_DATA_DIR"] == str(engine)
    assert server["command"][1:4] == ["-m", "synmory", "serve"]


def test_portable_descriptor_validates(engine: Path):
    from synmory.adapter import build_descriptor, validate_descriptor

    doc = build_descriptor(
        "opencode", engine, agent_id="agent:x", namespaces="shared", portable=True
    )
    assert validate_descriptor(doc) == []
    assert "SYNMORY_DATA_DIR" not in doc["server"]["environment"]
