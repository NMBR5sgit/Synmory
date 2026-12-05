"""Phase 5 (P5-4, §20): model/provider portability (principle 12).

Covers: the registry (only the deterministic "none" provider is known per
slot today), document validation (unknown slot/provider/version fails
visibly), load/save round trip with config preservation, the CLI report/set
commands, providers in status, and the portability proof: records retained
by one framework/model identity are retrieved by another with the same
provider selection.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.errors import SynmoryError
from synmory.identity import agent_actor
from synmory.providers import (
    BUILTIN_PROVIDERS,
    PROVIDER_SLOTS,
    default_providers_document,
    load_providers,
    save_providers,
    validate_providers,
)


def test_default_document_is_valid() -> None:
    doc = default_providers_document()
    assert validate_providers(doc) == []
    assert doc["schema"] == "synmory.providers.v1"
    assert set(doc["slots"]) == set(PROVIDER_SLOTS)
    for slot in PROVIDER_SLOTS:
        assert doc["slots"][slot] == {"provider": "none", "version": "1"}


def test_registry_only_knows_none_per_slot() -> None:
    assert tuple(PROVIDER_SLOTS) == ("embedding", "reranker", "llm")
    for slot in PROVIDER_SLOTS:
        assert BUILTIN_PROVIDERS[slot] == {"none": "1"}


def test_unknown_slot_fails_visibly() -> None:
    doc = default_providers_document()
    doc["slots"]["vectorizer"] = {"provider": "none", "version": "1"}
    problems = validate_providers(doc)
    assert any("unknown slot" in p and "vectorizer" in p for p in problems)


def test_unknown_provider_fails_visibly() -> None:
    doc = default_providers_document()
    doc["slots"]["embedding"]["provider"] = "openai"
    problems = validate_providers(doc)
    assert any("unknown provider" in p and "openai" in p for p in problems)


def test_wrong_version_fails_visibly() -> None:
    doc = default_providers_document()
    doc["slots"]["llm"]["version"] = "2"
    problems = validate_providers(doc)
    assert any("requires version" in p and "'1'" in p for p in problems)


def test_missing_slot_fails_visibly() -> None:
    doc = default_providers_document()
    del doc["slots"]["reranker"]
    problems = validate_providers(doc)
    assert any("missing" in p and "reranker" in p for p in problems)


def test_bad_schema_fails_visibly() -> None:
    doc = default_providers_document()
    doc["schema"] = "synmory.providers.v9"
    problems = validate_providers(doc)
    assert any("schema" in p for p in problems)


def test_load_missing_config_returns_defaults(tmp_path: Path) -> None:
    doc, problems = load_providers(tmp_path)
    assert doc == default_providers_document()
    assert problems == []


def test_save_load_round_trip(tmp_path: Path) -> None:
    doc = default_providers_document()
    save_providers(tmp_path, doc)
    loaded, problems = load_providers(tmp_path)
    assert problems == []
    assert loaded == doc


def test_save_rejects_bad_document(tmp_path: Path) -> None:
    doc = default_providers_document()
    doc["slots"]["llm"]["provider"] = "gpt"
    with pytest.raises(SynmoryError) as exc:
        save_providers(tmp_path, doc)
    assert "failed validation" in str(exc.value)
    # the file was never written with an unrecognized document
    config_path = tmp_path / "config" / "synmory.json"
    assert not config_path.exists()


def test_save_preserves_existing_config(tmp_path: Path) -> None:
    config_path = tmp_path / "config" / "synmory.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        json.dumps({"installation_id": "inst-1", "data_dir": "/x"}),
        encoding="utf-8",
    )
    doc = default_providers_document()
    save_providers(tmp_path, doc)
    on_disk = json.loads(config_path.read_text(encoding="utf-8"))
    assert on_disk["installation_id"] == "inst-1"
    assert on_disk["data_dir"] == "/x"
    assert on_disk["providers"] == doc


def test_portability_across_framework_identities(
    core, tmp_path: Path
) -> None:
    """Principle 12: the providers document lives on the data root, never on
    an agent identity — the same selection serves every framework/model."""
    agent_a = agent_actor(
        "agent:port-a", framework="opencode", model="deterministic"
    )
    agent_b = agent_actor(
        "agent:port-b", framework="codex", model="deterministic"
    )
    retained = core.retain(
        agent_a, "semantic", {"text": "the soak window ends at 08:16Z"},
        confidence=0.8,
    )
    # provider selection is identical for both identities
    doc_a, problems_a = load_providers(tmp_path / "data")
    doc_b, problems_b = load_providers(tmp_path / "data")
    assert problems_a == problems_b == []
    assert doc_a == doc_b == default_providers_document()
    # agent B (different framework and model) retrieves agent A's record
    found = core.search(agent_b, "soak window ends", limit=5)
    ids = [h["record"]["id"] for h in found["results"]]
    assert retained["id"] in ids


def test_cli_providers_report(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from synmory import cli

    rc = cli.main(["providers", "report", "--data-dir", str(tmp_path)])
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["providers"] == default_providers_document()
    assert body["problems"] == []
    assert body["supported"] == BUILTIN_PROVIDERS


def test_cli_providers_set_round_trip(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from synmory import cli

    rc = cli.main(
        [
            "providers", "set", "--data-dir", str(tmp_path),
            "--slot", "llm", "--provider", "none", "--version", "1",
        ]
    )
    assert rc == 0
    saved = json.loads(capsys.readouterr().out)
    assert saved["saved"] is True
    rc = cli.main(["providers", "report", "--data-dir", str(tmp_path)])
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["providers"]["slots"]["llm"] == {"provider": "none", "version": "1"}
    assert body["problems"] == []


def test_cli_providers_set_unknown_provider_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from synmory import cli

    rc = cli.main(
        [
            "providers", "set", "--data-dir", str(tmp_path),
            "--slot", "embedding", "--provider", "openai", "--version", "1",
        ]
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert "failed validation" in err
    assert "openai" in err
    # nothing was written
    assert not (tmp_path / "config" / "synmory.json").exists()


def test_cli_providers_set_invalid_slot_rejected_by_argparse(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from synmory import cli

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "providers", "set", "--data-dir", str(tmp_path),
                "--slot", "bogus", "--provider", "none", "--version", "1",
            ]
        )
    assert exc.value.code == 2
    assert "bogus" in capsys.readouterr().err


def test_status_includes_providers(
    core, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from synmory import cli

    rc = cli.main(["status", "--data-dir", str(tmp_path / "data")])
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["providers"]["document"] == default_providers_document()
    assert body["providers"]["problems"] == []
