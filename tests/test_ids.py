from __future__ import annotations

import uuid

import pytest

from synmory import ids


def test_uuid7_version_and_variant() -> None:
    value = ids.uuid7()
    assert value.version == 7
    assert value.variant == uuid.RFC_4122
    assert ids.is_uuid7(str(value))


def test_uuids_are_unique_and_sortable() -> None:
    values = [ids.uuid7() for _ in range(2000)]
    assert len(set(values)) == len(values)
    assert values == sorted(values)


def test_timestamp_extraction_round_trips() -> None:
    value = ids.uuid7()
    assert abs(ids.uuid7_time_ms(value) - int(__import__("time").time() * 1000)) < 5000


def test_clock_stall_does_not_reuse_identifiers(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed = 1_800_000_000_000
    monkeypatch.setattr(ids, "_now_ms", lambda: fixed)
    ids._last_ms = -1
    ids._counter = 0
    values = [ids.uuid7() for _ in range(500)]
    assert len(set(values)) == len(values)
    assert values == sorted(values)


def test_clock_rollback_keeps_ordering(monkeypatch: pytest.MonkeyPatch) -> None:
    ids._last_ms = -1
    ids._counter = 0
    monkeypatch.setattr(ids, "_now_ms", lambda: 1_800_000_000_000)
    first = ids.uuid7()
    monkeypatch.setattr(ids, "_now_ms", lambda: 1_700_000_000_000)
    second = ids.uuid7()
    assert second > first


def test_rejects_non_uuid7() -> None:
    assert not ids.is_uuid7(str(uuid.uuid4()))
    assert not ids.is_uuid7("not-a-uuid")
    with pytest.raises(ValueError):
        ids.uuid7_time_ms(str(uuid.uuid4()))
