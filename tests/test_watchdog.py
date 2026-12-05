"""Phase 1.1 watchdog tests (CM-31): silent worker death detection."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from synmory.canonical import now_iso
from synmory.watchdog import (
    check_heartbeat,
    pid_alive,
    request_stop,
    watchdog,
)


def _write_heartbeat(
    root: Path,
    *,
    age_seconds: float = 0.0,
    pid: int | None = None,
    beat: int = 7,
    ready: bool = True,
) -> Path:
    path = root / "diagnostics" / "host.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    ts = (
        datetime.now(timezone.utc) - timedelta(seconds=age_seconds)
    ).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    path.write_text(
        json.dumps(
            {
                "pid": pid,
                "beat": beat,
                "heartbeat_at": ts,
                "ready": ready,
                "state": "ONLINE_READY",
            }
        ),
        encoding="utf-8",
    )
    return path


def test_healthy_fresh_heartbeat(tmp_path: Path):
    _write_heartbeat(tmp_path, pid=os.getpid())
    report = check_heartbeat(tmp_path)
    assert report["state"] == "healthy"
    assert report["ok"] is True
    assert report["pid_alive"] is True
    assert report["beat"] == 7


def test_stale_heartbeat(tmp_path: Path):
    _write_heartbeat(tmp_path, age_seconds=120.0)
    report = check_heartbeat(tmp_path, stale_after_seconds=90.0)
    assert report["state"] == "stale"
    assert report["ok"] is False
    assert report["age_seconds"] > 90.0


def test_missing_heartbeat(tmp_path: Path):
    report = check_heartbeat(tmp_path)
    assert report["state"] == "missing"
    assert report["ok"] is False


def test_invalid_json(tmp_path: Path):
    path = tmp_path / "diagnostics" / "host.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    report = check_heartbeat(tmp_path)
    assert report["state"] == "invalid"
    assert report["ok"] is False


def test_invalid_timestamp(tmp_path: Path):
    path = _write_heartbeat(tmp_path)
    path.write_text(
        json.dumps({"pid": 1, "beat": 1, "heartbeat_at": "not-a-time"}),
        encoding="utf-8",
    )
    report = check_heartbeat(tmp_path)
    assert report["state"] == "invalid"


def _kill_and_release(proc: subprocess.Popen) -> None:
    """Terminate ``proc`` and release the handle Popen keeps open.

    ``wait()`` reaps the child, so ``Popen.__del__`` will not poll it; the
    handle is detached (not closed twice) so GC is silent too.
    """
    proc.terminate()
    proc.wait()
    handle = getattr(proc, "_handle", None)
    if handle is not None:
        handle.Detach()


def test_pid_alive_self(tmp_path: Path):
    assert pid_alive(os.getpid()) is True


def test_pid_lifecycle(tmp_path: Path):
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"]
    )
    try:
        time.sleep(0.5)
        assert pid_alive(proc.pid) is True
    finally:
        _kill_and_release(proc)
    assert pid_alive(proc.pid) is False


def test_watchdog_healthy_no_action(tmp_path: Path):
    _write_heartbeat(tmp_path, pid=os.getpid())
    report = watchdog(tmp_path, stale_after_seconds=90.0, restart=True)
    assert report["ok"] is True
    assert report["action"] == "none"
    assert not (tmp_path / "diagnostics" / "host.stop").exists()


def test_watchdog_stale_requests_stop(tmp_path: Path):
    _write_heartbeat(tmp_path, age_seconds=300.0)
    report = watchdog(tmp_path, stale_after_seconds=90.0, restart=True)
    assert report["state"] == "stale"
    assert report["action"].startswith("stop_requested")
    assert (tmp_path / "diagnostics" / "host.stop").exists()


def test_watchdog_stale_live_pid_not_relaunched(tmp_path: Path):
    _write_heartbeat(tmp_path, age_seconds=300.0, pid=os.getpid())
    report = watchdog(tmp_path, stale_after_seconds=90.0, restart=True)
    assert report["pid_alive"] is True
    assert report["action"] == "stop_requested"
    assert "relaunched" not in report["action"]
    assert "hung worker" in report["detail"]


def test_watchdog_restart_relaunches(tmp_path: Path):
    root = tmp_path / "data"
    (root / "diagnostics").mkdir(parents=True)
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    _kill_and_release(proc)
    dead_pid = proc.pid
    _write_heartbeat(root, age_seconds=300.0, pid=dead_pid)

    report = watchdog(root, stale_after_seconds=90.0, restart=True)
    assert report["state"] == "stale"
    assert report["pid_alive"] is False
    assert report["action"] == "stop_requested+relaunched"
    assert report.get("pid") is not None and report["pid"] != dead_pid

    # The relaunched host writes a fresh heartbeat within the timeout.
    fresh = None
    deadline = time.time() + 90
    try:
        while time.time() < deadline:
            time.sleep(0.5)
            check = check_heartbeat(root, stale_after_seconds=90.0)
            if check["ok"]:
                fresh = check
                break
        assert fresh is not None, "relaunched host never pulsed"
        assert fresh["pid_alive"] is True
    finally:
        request_stop(root)
