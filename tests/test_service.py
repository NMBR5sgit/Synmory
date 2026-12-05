from __future__ import annotations

from pathlib import Path

import pytest

from synmory.errors import NotReady
from synmory.outbox import Outbox
from synmory.service import (
    ONLINE_READY,
    STATES,
    SYNC_BLOCKED_LOCAL_CORRUPTION,
    HeartbeatHost,
    open_service,
    host_health_path,
)


def test_service_reaches_ready_after_recovery(tmp_path: Path) -> None:
    service = open_service(tmp_path / "data")
    try:
        health = service.health()
        assert health["state"] == ONLINE_READY
        assert health["ready"] is True
        assert health["recovery"]["ok"] is True
        assert health["recovery"]["event_chain"]["ok"] is True
        states = [entry["state"] for entry in health["history"]]
        assert states[0] == "DISCOVERING"
        assert ONLINE_READY in states
    finally:
        service.stop()


def test_state_machine_has_twelve_documented_states() -> None:
    assert len(STATES) == 12
    for name in (
        "DISCOVERING",
        "PROBING",
        "AUTHENTICATING",
        "ONLINE_READY",
        "ONLINE_DEGRADED",
        "OFFLINE_QUEUING",
        "RECONNECTING",
        "SYNC_BLOCKED_AUTH",
        "SYNC_BLOCKED_POLICY",
        "SYNC_BLOCKED_SCHEMA",
        "SYNC_BLOCKED_CONFLICT",
        "SYNC_BLOCKED_LOCAL_CORRUPTION",
    ):
        assert name in STATES


def test_local_outbox_corruption_blocks_readiness(tmp_path: Path) -> None:
    root = tmp_path / "data"
    with Outbox(root / "sync" / "outbox.db", "local-agent") as outbox:
        outbox.enqueue("memory_retain", payload={})
        outbox._conn.execute(
            "UPDATE outbox SET hash = ? WHERE seq = 1", ("0" * 64,)
        )

    service = open_service(root)
    try:
        assert service.state == SYNC_BLOCKED_LOCAL_CORRUPTION
        assert service.ready is False
        with pytest.raises(NotReady):
            service.require_ready()
        health = service.health()
        assert health["outbox_validation"]["ok"] is False
    finally:
        service.stop()


def test_health_does_not_create_memory(tmp_path: Path) -> None:
    service = open_service(tmp_path / "data")
    try:
        before = service.core.status()["stats"]["records"]
        service.health()
        service.health()
        after = service.core.status()["stats"]["records"]
        assert before == after == 0
    finally:
        service.stop()


def test_offline_queue_returns_queued_locally(tmp_path: Path) -> None:
    service = open_service(tmp_path / "data")
    try:
        queued = service.queue_write("memory_retain", payload={"x": 1})
        assert queued["state"] == "queued_locally"
        assert queued["seq"] == 1
    finally:
        service.stop()


def test_supervisor_heartbeat_is_readable_and_ready(tmp_path: Path) -> None:
    root = tmp_path / "data"
    service = open_service(root)
    host = HeartbeatHost(service, interval_seconds=0.01)
    try:
        payload = host.run(max_beats=2)
    finally:
        service.stop()
    assert payload["ready"] is True
    assert payload["beat"] == 1
    assert payload["pid"] > 0
    assert payload["transport"] == "stdio-per-client"
    on_disk = host_health_path(root)
    assert on_disk.exists()
    text = on_disk.read_text(encoding="utf-8")
    assert '"state": "ONLINE_READY"' in text


def test_supervisor_stops_on_stop_file(tmp_path: Path) -> None:
    root = tmp_path / "data"
    service = open_service(root)
    stop = tmp_path / "stop"
    host = HeartbeatHost(service, interval_seconds=0.01, stop_file=stop)
    try:
        stop.write_text("stop", encoding="utf-8")
        payload = host.run()
    finally:
        service.stop()
    assert payload["beat"] == 0
