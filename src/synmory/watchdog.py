"""Watchdog: detect silent worker death (CM-31).

The boot-start host (``HeartbeatHost``) rewrites ``diagnostics/host.json``
every pulse (default 15 s). A worker that hangs, crashes silently, or is
killed stops pulsing; this module makes that observable:

* ``healthy`` — a heartbeat exists and is younger than the staleness
  threshold;
* ``stale``   — the heartbeat is older than the threshold;
* ``missing`` — there is no heartbeat file (host never ran, or the
  diagnostics tree was removed);
* ``invalid`` — the file exists but is unreadable or malformed.

A fresh heartbeat whose pid no longer exists is reported with
``pid_alive: False``; that combination is the definitive signature of a
process that wrote its last pulse and then died (the threshold merely
bounds how long that signature stays silent).

Remediation is deliberately split: the watchdog can request a graceful
stop (the host watches its ``host.stop`` file) and can relaunch a detached
host process, but it never kills the worker itself — stopping a process is
an OS/scheduled-task action the watchdog only assists with.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import parse_iso, now_iso
from .service import host_health_path

DEFAULT_STALE_AFTER_SECONDS = 90.0


def check_heartbeat(
    root: Path, *, stale_after_seconds: float = DEFAULT_STALE_AFTER_SECONDS
) -> dict[str, Any]:
    """Evaluate the host heartbeat under ``root``."""
    path = host_health_path(root)
    report: dict[str, Any] = {
        "state": "missing",
        "ok": False,
        "heartbeat_at": None,
        "age_seconds": None,
        "threshold_seconds": stale_after_seconds,
        "beat": None,
        "pid": None,
        "pid_alive": None,
        "host_ready": None,
        "checked_at": now_iso(),
        "detail": "no heartbeat file",
    }
    if not path.exists():
        return report

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        report["state"] = "invalid"
        report["detail"] = f"heartbeat file unreadable: {err}"
        return report

    heartbeat_at = payload.get("heartbeat_at")
    pid = payload.get("pid")
    report["beat"] = payload.get("beat")
    report["pid"] = pid
    report["host_ready"] = payload.get("ready")
    if not isinstance(heartbeat_at, str):
        report["state"] = "invalid"
        report["detail"] = "heartbeat_at missing or not a string"
        return report
    report["heartbeat_at"] = heartbeat_at
    try:
        age = (
            datetime.now(timezone.utc) - parse_iso(heartbeat_at)
        ).total_seconds()
    except ValueError as err:
        report["state"] = "invalid"
        report["detail"] = f"heartbeat_at not parseable: {err}"
        return report

    report["age_seconds"] = round(max(0.0, age), 3)
    if isinstance(pid, int) and pid > 0:
        report["pid_alive"] = pid_alive(pid)

    if age > stale_after_seconds:
        report["state"] = "stale"
        report["detail"] = (
            f"heartbeat is {report['age_seconds']} s old "
            f"(threshold {stale_after_seconds} s)"
        )
    else:
        report["state"] = "healthy"
        report["ok"] = True
        report["detail"] = (
            f"heartbeat {report['age_seconds']} s old; beat "
            f"{payload.get('beat')} by pid {pid}"
        )
    return report


def pid_alive(pid: int) -> bool | None:
    """Best-effort liveness probe for a pid.

    Windows: ``OpenProcess`` + ``GetExitCodeProcess``. ``OpenProcess`` alone
    is not reliable: on this class of machine a monitoring agent keeps a
    handle to recently dead process objects, so OpenProcess still succeeds
    for a dead pid. A running process answers ``STILL_ACTIVE`` (259); a
    zombie object answers with its real exit code. Access-denied (error 5)
    means the process exists but is not ours (e.g. a SYSTEM worker).

    Other platforms return None (unknown) rather than guessing.
    """
    if os.name != "nt":
        return None
    import ctypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION, False, pid
    )
    if not handle:
        error = ctypes.GetLastError()
        return error == 5  # access denied: exists, just not ours
    try:
        exit_code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            # Handle valid but query failed: conservative — assume alive.
            return True
        return exit_code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def request_stop(root: Path) -> Path:
    """Touch the host stop file so a running host exits at its next tick."""
    stop_file = root / "diagnostics" / "host.stop"
    stop_file.parent.mkdir(parents=True, exist_ok=True)
    stop_file.touch()
    return stop_file


def relaunch_host(root: Path, *, interval_seconds: float = 15.0) -> dict[str, Any]:
    """Start a detached ``synmory host`` process against ``root``."""
    env = dict(os.environ)
    env["SYNMORY_DATA_DIR"] = str(root)
    popen = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "synmory",
            "host",
            "--data-dir",
            str(root),
            "--interval",
            str(interval_seconds),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        env=env,
        creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    pid = popen.pid
    # Fire-and-forget: the watchdog never waits on the detached child. Mark
    # it reaped so Popen.__del__ does not poll it, and detach the process
    # handle so GC neither closes it (WinError 6 double-close) nor leaves
    # the Popen object half-tracked. The kernel reclaims the handle when
    # the child exits.
    if os.name == "nt" and getattr(popen, "_handle", None) is not None:
        popen.returncode = 0
        popen._handle.Detach()
    return {
        "action": "relaunched",
        "pid": pid,
        "command": f"{sys.executable} -m synmory host --data-dir {root}",
    }


def watchdog(
    root: Path,
    *,
    stale_after_seconds: float = DEFAULT_STALE_AFTER_SECONDS,
    restart: bool = False,
) -> dict[str, Any]:
    """One watchdog pass, with optional remediation.

    With ``restart=True``: if the heartbeat is stale/missing/invalid the
    stop file is touched (so a hung-but-alive host can't double-run), and
    if the recorded pid is confirmed dead the stop file is removed again
    and a detached host is relaunched. The result carries ``action`` ∈
    {none, stop_requested, stop_requested+relaunched}.
    """
    report = check_heartbeat(root, stale_after_seconds=stale_after_seconds)
    report["action"] = "none"
    if report["ok"] or not restart:
        return report

    report["action"] = "stop_requested"
    request_stop(root)
    time.sleep(0.2)
    pid = report.get("pid")
    alive = report.get("pid_alive")
    if pid is not None and alive is False:
        # The stop file we just touched would also kill the fresh host on its
        # first loop pass (HeartbeatHost.run checks it after pulsing), so it
        # must be gone before the relaunch. The pid is confirmed dead, so a
        # hung-but-alive host cannot still be reading it.
        stop_file = root / "diagnostics" / "host.stop"
        try:
            stop_file.unlink()
        except FileNotFoundError:
            pass
        launch = relaunch_host(root)
        report.update(launch)
        report["action"] = "stop_requested+relaunched"
    elif pid is not None and alive is True:
        report["detail"] += (
            "; pid is alive but not pulsing — hung worker; stop requested, "
            "not relaunched (a live process may still be writing)"
        )
    else:
        report["detail"] += (
            "; pid unknown — stop requested, not relaunched (a hidden live "
            "host could double-run)"
        )
    return report
