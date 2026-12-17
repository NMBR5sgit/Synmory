"""Dual mutual watchdogs + race-free graceful shutdown (stop.sentinel).

Covers the sentinel semantics, pidfile liveness, restart backoff, the
watchdog loops (role a: MCP+B, role b: A), the ordered teardown of
``stop_all``, ``start_all`` stale-sentinel handling, and the CLI surface
(``synmory start`` / ``synmory stop`` / ``synmory dual-watchdog``).
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from synmory import cli, dual_watchdog as dw

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"


def _dead_pid() -> int:
    """A pid that is certainly dead: a child that already exited."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


# --- stop.sentinel -------------------------------------------------------------


def test_sentinel_round_trip(tmp_path: Path):
    assert dw.read_stop_sentinel(tmp_path) is None
    assert dw.sentinel_age(tmp_path) is None
    path = dw.write_stop_sentinel(tmp_path)
    assert path == tmp_path / "diagnostics" / "stop.sentinel"
    written = dw.read_stop_sentinel(tmp_path)
    assert written is not None
    assert abs(written - time.time()) < 5.0


def test_stop_requested_fresh_vs_stale(tmp_path: Path):
    now = time.time()
    dw.write_stop_sentinel(tmp_path, at=now - 1)
    assert dw.stop_requested(tmp_path, now=now) is True
    dw.write_stop_sentinel(tmp_path, at=now - 120)
    assert dw.stop_requested(tmp_path, now=now) is False
    dw.sentinel_path(tmp_path).unlink()
    assert dw.stop_requested(tmp_path, now=now) is False


def test_clear_stale_sentinel(tmp_path: Path):
    assert dw.clear_stale_sentinel(tmp_path) == {"action": "absent"}
    now = time.time()
    dw.write_stop_sentinel(tmp_path, at=now - 1)
    kept = dw.clear_stale_sentinel(tmp_path, now=now)
    assert kept["action"] == "kept"
    assert dw.sentinel_path(tmp_path).exists()
    dw.write_stop_sentinel(tmp_path, at=now - 120)
    cleared = dw.clear_stale_sentinel(tmp_path, now=now)
    assert cleared["action"] == "cleared"
    assert not dw.sentinel_path(tmp_path).exists()


# --- pidfiles -------------------------------------------------------------------


def test_pidfile_liveness_live_and_dead(tmp_path: Path):
    payload = dw.write_pidfile(tmp_path, dw.WATCHDOG_A)
    assert payload["pid"] == os.getpid()
    assert dw.pidfile_is_live(tmp_path, dw.WATCHDOG_A) is True
    dw.touch_pidfile_heartbeat(tmp_path, dw.WATCHDOG_A)

    dead = dw.write_pidfile(tmp_path, dw.WATCHDOG_B, pid=_dead_pid())
    assert dead["pid"] > 0
    assert dw.pidfile_is_live(tmp_path, dw.WATCHDOG_B) is False
    # An unknown role is never live.
    assert dw.pidfile_is_live(tmp_path, dw.MCP) is False

    assert dw.remove_pidfile(tmp_path, dw.WATCHDOG_A) is True
    assert dw.read_pidfile(tmp_path, dw.WATCHDOG_A) is None
    # Token guard: removing with the wrong token is a no-op.
    payload = dw.write_pidfile(tmp_path, dw.WATCHDOG_A, token="mine")
    assert dw.remove_pidfile(tmp_path, dw.WATCHDOG_A, token="other") is False
    assert dw.remove_pidfile(tmp_path, dw.WATCHDOG_A, token="mine") is True


def test_pidfile_stale_heartbeat_counts_dead(tmp_path: Path):
    payload = dw.write_pidfile(tmp_path, dw.MCP)
    payload["heartbeat_at"] = "2020-01-01T00:00:00+00:00"
    path = dw.pidfile_path(tmp_path, dw.MCP)
    path.write_text(json.dumps(payload), encoding="utf-8")
    # Own (alive) pid, but the heartbeat is ancient: treated as dead.
    assert dw.pidfile_is_live(tmp_path, dw.MCP) is False


# --- restart backoff -------------------------------------------------------------


def test_restart_backoff_grows_and_caps():
    backoff = dw.RestartBackoff(base_seconds=2.0, max_seconds=8.0)
    now = 1000.0
    assert backoff.allow("mcp", now=now) is True
    assert backoff.record_failure("mcp", now=now) == 2.0
    assert backoff.allow("mcp", now=now + 1) is False
    assert backoff.allow("mcp", now=now + 2) is True
    assert backoff.record_failure("mcp", now=now + 2) == 4.0
    assert backoff.record_failure("mcp", now=now + 4) == 8.0  # cap
    assert backoff.record_failure("mcp", now=now + 8) == 8.0
    backoff.reset("mcp")
    assert backoff.allow("mcp", now=now + 9) is True
    assert backoff.delay_for("mcp") == 0.0


# --- watchdog loops ---------------------------------------------------------------


def test_role_a_respawns_watchdog_b_and_mcp(tmp_path: Path):
    spawned: list[list[str]] = []
    report = dw.run_watchdog(
        dw.WATCHDOG_A,
        tmp_path,
        poll_seconds=1.0,
        sleep=lambda _s: None,
        spawn=spawned.append,
        max_iterations=1,
    )
    assert report["role"] == dw.WATCHDOG_A
    # Both a watchdog-b launch and the managed MCP launch happened.
    commands = [" ".join(c) for c in spawned]
    assert any("dual-watchdog" in c and '"--role"' not in c and "--role b" in c for c in commands)
    assert any("serve --managed" in c for c in commands)
    # The watchdog cleans up its own pidfile on exit.
    assert dw.read_pidfile(tmp_path, dw.WATCHDOG_A) is None


def test_role_b_respawns_only_watchdog_a(tmp_path: Path):
    spawned: list[list[str]] = []
    dw.run_watchdog(
        dw.WATCHDOG_B,
        tmp_path,
        poll_seconds=1.0,
        sleep=lambda _s: None,
        spawn=spawned.append,
        max_iterations=1,
    )
    assert len(spawned) == 1
    assert "--role" in spawned[0] and spawned[0][spawned[0].index("--role") + 1] == "a"
    assert not any("serve" in c for c in spawned)


def test_watchdog_exits_on_fresh_sentinel_without_respawning(tmp_path: Path):
    dw.write_stop_sentinel(tmp_path)
    spawned: list[list[str]] = []
    report = dw.run_watchdog(
        dw.WATCHDOG_A,
        tmp_path,
        poll_seconds=1.0,
        sleep=lambda _s: None,
        spawn=spawned.append,
        max_iterations=5,
    )
    assert report["action"] == "stopped"
    assert spawned == []
    assert dw.read_pidfile(tmp_path, dw.WATCHDOG_A) is None


def test_watchdog_single_instance_per_role(tmp_path: Path):
    existing = dw.write_pidfile(tmp_path, dw.WATCHDOG_A, pid=os.getpid())
    report = dw.run_watchdog(
        dw.WATCHDOG_A,
        tmp_path,
        poll_seconds=1.0,
        sleep=lambda _s: None,
        spawn=lambda _c: pytest.fail("must not spawn when already running"),
        max_iterations=1,
    )
    assert report["action"] == "already-running"
    assert report["pid"] == os.getpid()
    # The live holder's pidfile is untouched.
    assert dw.read_pidfile(tmp_path, dw.WATCHDOG_A)["pid"] == existing["pid"]


# --- coordinated stop / start ------------------------------------------------------


def test_stop_all_empty_store_is_a_clean_noop(tmp_path: Path):
    report = dw.stop_all(tmp_path)
    assert report["action"] == "stopped"
    assert report["sentinel_removed"] is True
    assert not dw.sentinel_path(tmp_path).exists()
    states = {role: info["state"] for role, info in report["processes"].items()}
    assert states == {"watchdog-a": "absent", "watchdog-b": "absent", "mcp": "absent"}


def test_stop_all_teardown_order_watchdogs_then_mcp(tmp_path: Path, monkeypatch):
    calls: list[tuple[str, bool]] = []
    original_wait = dw._wait_for_exit

    def fake_wait(root, role, **kwargs):
        # The sentinel must already exist when the first wait begins.
        calls.append((role, dw.sentinel_path(root).exists()))
        return {"state": "exited", "pid": 1}

    monkeypatch.setattr(dw, "_wait_for_exit", fake_wait)
    report = dw.stop_all(tmp_path)
    assert [role for role, _ in calls] == ["watchdog-a", "watchdog-b", "mcp"]
    assert all(sentinel_was_there for _, sentinel_was_there in calls)
    assert report["sentinel_removed"] is True
    assert original_wait is not None  # sanity: helper exists


def test_stop_all_waits_for_live_pids_then_deletes_sentinel(tmp_path: Path):
    dw.write_pidfile(tmp_path, dw.WATCHDOG_A, pid=_dead_pid())
    report = dw.stop_all(tmp_path, pid_alive=lambda _pid: False)
    states = {role: info["state"] for role, info in report["processes"].items()}
    assert states["watchdog-a"] == "exited"
    assert report["sentinel_removed"] is True


def test_stop_all_forces_a_hung_process(tmp_path: Path, monkeypatch):
    killed: list[int] = []
    monkeypatch.setattr(dw, "_force_kill", lambda pid: killed.append(pid) or True)
    dw.write_pidfile(tmp_path, dw.MCP, pid=424242)
    report = dw.stop_all(
        tmp_path, mcp_timeout=0.05, poll=0.01, pid_alive=lambda _pid: True
    )
    assert report["processes"]["mcp"]["state"] == "forced"
    assert killed == [424242]
    assert report["sentinel_removed"] is True


def test_start_all_clears_stale_sentinel_and_launches_both(tmp_path: Path):
    now = time.time()
    dw.write_stop_sentinel(tmp_path, at=now - 300)
    spawned: list[list[str]] = []
    report = dw.start_all(tmp_path, spawn=spawned.append)
    assert report["action"] == "started"
    assert report["sentinel"]["action"] == "cleared"
    assert not dw.sentinel_path(tmp_path).exists()
    roles = sorted(c[c.index("--role") + 1] for c in spawned)
    assert roles == ["a", "b"]


def test_start_all_refuses_while_stop_in_progress(tmp_path: Path):
    dw.write_stop_sentinel(tmp_path)
    spawned: list[list[str]] = []
    report = dw.start_all(tmp_path, spawn=spawned.append)
    assert report["action"] == "stop-in-progress"
    assert spawned == []
    assert dw.sentinel_path(tmp_path).exists()


# --- CLI surface -------------------------------------------------------------------


def test_cli_stop_noop(tmp_path: Path, capsys):
    rc = cli.main(["stop", "--data-dir", str(tmp_path / "data")])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["action"] == "stopped"
    assert out["sentinel_removed"] is True


def test_cli_dual_watchdog_exits_on_fresh_sentinel(tmp_path: Path, capsys):
    data = tmp_path / "data"
    dw.write_stop_sentinel(data)
    rc = cli.main(
        ["dual-watchdog", "--role", "a", "--data-dir", str(data), "--poll-seconds", "0.1"]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["action"] == "stopped"


def test_cli_start_exit_codes(tmp_path: Path, monkeypatch, capsys):
    started = {"action": "started"}
    monkeypatch.setattr(dw, "start_all", lambda root, **kwargs: started)
    assert cli.main(["start", "--data-dir", str(tmp_path / "data")]) == 0
    capsys.readouterr()
    monkeypatch.setattr(
        dw, "start_all", lambda root, **kwargs: {"action": "stop-in-progress"}
    )
    assert cli.main(["start", "--data-dir", str(tmp_path / "data")]) == 1


# --- MCP synmory_shutdown tool (real stdio client) ---------------------------------


def test_mcp_shutdown_tool_writes_sentinel_and_exits(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["SYNMORY_AGENT_ID"] = "agent:shutdown-test"
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "synmory", "serve", "--data-dir", str(data_dir)],
        env=env,
        cwd=str(REPO),
    )

    async def run() -> dict:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert "synmory_shutdown" in [t.name for t in tools.tools]
                response = await session.call_tool(
                    "synmory_shutdown", {"reason": "pytest"}
                )
                return json.loads(response.content[0].text)

    result = asyncio.run(run())
    assert result["ok"] is True
    assert result["reason"] == "pytest"
    # The sentinel is on disk; the server flushed and exited on its own
    # (~0.5 s after the tool returned), so the watchdogs would see it.
    assert dw.sentinel_path(data_dir).exists()
    assert dw.stop_requested(data_dir) is True