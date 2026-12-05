from __future__ import annotations

from pathlib import Path

import pytest

from synmory.config import (
    classify_storage,
    ensure_layout,
    resolve_data_dir,
    validate_data_dir,
)
from synmory.errors import DataDirError


def test_missing_configuration_never_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SYNMORY_DATA_DIR", raising=False)
    with pytest.raises(DataDirError) as excinfo:
        resolve_data_dir()
    assert "no default store" in str(excinfo.value)


def test_relative_path_is_rejected() -> None:
    with pytest.raises(DataDirError, match="absolute"):
        resolve_data_dir("relative/path")


def test_explicit_path_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SYNMORY_DATA_DIR", str(tmp_path / "env"))
    assert resolve_data_dir(tmp_path / "explicit") == tmp_path / "explicit"


def test_environment_is_used(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SYNMORY_DATA_DIR", str(tmp_path / "env"))
    assert resolve_data_dir() == tmp_path / "env"


def test_validate_creates_and_probes(tmp_path: Path) -> None:
    target = tmp_path / "data"
    assert validate_data_dir(target, create=True) == target
    assert target.is_dir()


def test_validate_refuses_missing_without_create(tmp_path: Path) -> None:
    with pytest.raises(DataDirError, match="does not exist"):
        validate_data_dir(tmp_path / "absent", create=False)


def test_layout_contains_storage_groups(tmp_path: Path) -> None:
    root = ensure_layout(tmp_path / "data")
    for relative in ("database", "events", "sync", "backups", "diagnostics"):
        assert (root / relative).is_dir()
    assert classify_storage(root) in {"fixed", "unknown", "removable"}
