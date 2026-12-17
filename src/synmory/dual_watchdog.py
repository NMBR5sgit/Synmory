"""Dual mutual watchdogs and race-free coordinated shutdown.

Architecture (minimal memory footprint, stdlib only):

* **Watchdog A** monitors the managed MCP server *and* Watchdog B; it
  restarts either when it dies.
* **Watchdog B** monitors Watchdog A (the MCP server is Watchdog A's job —
  letting both respawn it would race).
* Both poll every few seconds, keep a pidfile with a heartbeat under
  ``diagnostics/``, and back off exponentially when a restart keeps failing
  so a broken startup never spins at 100% CPU.

Race-free graceful shutdown (``synmory stop`` / the ``synmory_shutdown``
MCP tool):

1. A ``stop.sentinel`` file (epoch timestamp) is written *before* any
   process is signalled. Both watchdogs check it at the top of every poll
   loop: present and younger than 60 s → do not respawn anything, exit.
2. Teardown is ordered A → B → MCP: the sentinel write is the signal for
   the watchdogs (they poll it themselves, so no signal can race a
   respawn); ``stop`` waits for their pids to exit, then waits for the
   managed MCP server (its sentinel watcher flushes the outbox and the
   WAL store before exiting).
3. Once all three are gone the sentinel is deleted. ``synmory start``
   clears any sentinel older than 60 s so an interrupted stop never
   blocks a future boot.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Sequence

from .canonical import now_iso

# --- roles, paths, tunables ---------------------------------------------------

WATCHDOG_A = "watchdog-a"
WATCHDOG_B = "watchdog-b"
MCP = "mcp"

#: Teardown order: the watchdogs first (so neither can race a respawn),
#: then the MCP server last (it flushes writes on the way out).
TEARDOWN_ORDER = (WATCHDOG_A, WATCHDOG_B, MCP)

SENTINEL_FRESH_SECONDS = 60.0
DEFAULT_POLL_SECONDS = 3.0
#: A pidfile whose heartbeat is older than this is treated as dead even if
#: the pid still answers (hung process): 5 missed polls at 3 s.
PIDFILE_STALE_AFTER_SECONDS = 15.0
BACKOFF_BASE_SECONDS = 2.0
BACKOFF_MAX_SECONDS = 60.0


def diagnostics_dir(root: Path) -> Path:
    return Path(root) / "diagnostics"


def sentinel_path(root: Path) -> Path:
    return diagnostics_dir(root) / "stop.sentinel"


def pidfile_path(root: Path, role: str) -> Path:
    return diagnostics_dir(root) / f"{role}.pid.json"


# --- stop.sentinel ------------------------------------------------------------


def write_stop_sentinel(root: Path, *, at: float | None = None) -> Path:
    """Create the sentinel with the current epoch timestamp (atomic)."""
    path = sentinel_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        repr(float(time.time() if at is None else at)), encoding="utf-8"
    )
    os.replace(temporary, path)
    return path


def read_stop_sentinel(root: Path, *, now: float | None = None) -> float | None:
    """Epoch seconds recorded in the sentinel, or None when absent/unreadable."""
    path = sentinel_path(root)
    if not path.exists():
        return None
    try:
        return float(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        # Unreadable content: fall back to the modification time.
        try:
            return path.stat().st_mtime
        except OSError:
            return None


def sentinel_age(root: Path, *, now: float | None = None) -> float | None:
    written = read_stop_sentinel(root, now=now)
    if written is None:
        return None
    return max(0.0, (time.time() if now is None else now) - written)


def stop_requested(
    root: Path, *, fresh_seconds: float = SENTINEL_FRESH_SECONDS, now: float | None = None
) -> bool:
    """True when a stop is in flight: sentinel present and younger than the
    freshness window. An older sentinel is a stale leftover and is ignored."""
    age = sentinel_age(root, now=now)
    return age is not None and age < fresh_seconds


def clear_stale_sentinel(
    root: Path, *, fresh_seconds: float = SENTINEL_FRESH_SECONDS, now: float | None = None
) -> dict[str, Any]:
    """Delete a sentinel older than the freshness window; keep a fresh one."""
    age = sentinel_age(root, now=now)
    if age is None:
        return {"action": "absent"}
    if age < fresh_seconds:
        return {"action": "kept", "age_seconds": round(age, 3)}
    try:
        sentinel_path(root).unlink()
    except FileNotFoundError:
        return {"action": "absent"}
    return {"action": "cleared", "age_seconds": round(age, 3)}


# --- pidfiles -----------------------------------------------------------------


def write_pidfile(root: Path, role: str, *, pid: int | None = None, token: str | None = None) -> dict[str, Any]:
    """Atomically record this process as the live holder of ``role``."""
    payload = {
        "role": role,
        "pid": os.getpid() if pid is None else pid,
        "token": token or uuid.uuid4().hex,
        "started_at": now_iso(),
        "heartbeat_at": now_iso(),
    }
    path = pidfile_path(root, role)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temporary, path)
    return payload


def read_pidfile(root: Path, role: str) -> dict[str, Any] | None:
    path = pidfile_path(root, role)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def remove_pidfile(root: Path, role: str, *, token: str | None = None) -> bool:
    """Remove the pidfile; with ``token`` only when it is still ours."""
    path = pidfile_path(root, role)
    if not path.exists():
        return False
    if token is not None:
        payload = read_pidfile(root, role)
        if not payload or payload.get("token") != token:
            return False
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False


def touch_pidfile_heartbeat(root: Path, role: str) -> None:
    payload = read_pidfile(root, role)
    if payload is None or payload.get("pid") != os.getpid():
        return
    payload["heartbeat_at"] = now_iso()
    path = pidfile_path(root, role)
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        pass


def pidfile_is_live(
    root: Path,
    role: str,
    *,
    stale_after: float = PIDFILE_STALE_AFTER_SECONDS,
    pid_alive: Callable[[int], "bool | None"] | None = None,
) -> bool:
    """A pidfile counts as live when its pid answers *and* its heartbeat is
    fresh. A fresh heartbeat with a dead pid is the definitive dead-worker
    signature; a stale heartbeat means a hung process we must not wait for."""
    payload = read_pidfile(root, role)
    if payload is None:
        return False
    pid = payload.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return False
    heartbeat_at = payload.get("heartbeat_at")
    if isinstance(heartbeat_at, str):
        from .canonical import parse_iso
        from datetime import datetime, timezone

        try:
            age = (datetime.now(timezone.utc) - parse_iso(heartbeat_at)).total_seconds()
        except ValueError:
            age = float("inf")
        if age > stale_after:
            return False
    probe = pid_alive
    if probe is None:
        from .watchdog import pid_alive as probe  # noqa: PLC0414
    alive = probe(pid)
    if alive is None:
        # Platform without a liveness probe: trust the heartbeat alone.
        return True
    return bool(alive)


# --- spawning -----------------------------------------------------------------

#: stdin pipes this process holds open for managed children (see
#: spawn_detached). Released when the watchdog itself exits.
_KEEPALIVE: list[Any] = []


def watchdog_command(role: str, data_dir: Path, *, poll_seconds: float) -> list[str]:
    return [
        sys.executable,
        "-m",
        "synmory",
        "dual-watchdog",
        "--role",
        "a" if role == WATCHDOG_A else "b",
        "--data-dir",
        str(data_dir),
        "--poll-seconds",
        str(poll_seconds),
    ]


def managed_mcp_command(data_dir: Path) -> list[str]:
    return [sys.executable, "-m", "synmory", "serve", "--managed", "--data-dir", str(data_dir)]


def spawn_detached(command: Sequence[str]) -> int:
    """Launch a fully detached process; return its pid. Fire-and-forget.

    The watchdog runs under Task Scheduler (no console) or a terminal
    (pipes). A child that inherits the watchdog's stdout/stderr dies the
    moment those handles close, so every spawn here detaches its own
    console and redirects stdio: the managed MCP server keeps a live stdin
    pipe (a stdio server exits on EOF) held by this process for the
    child's lifetime; everything else gets NUL handles. When the watchdog
    itself exits, its pipes close and the children end with it.
    """
    managed_mcp = "serve" in command and "--managed" in command
    popen = subprocess.Popen(
        list(command),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.PIPE if managed_mcp else subprocess.DEVNULL,
        creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    pid = popen.pid
    if managed_mcp and popen.stdin is not None:
        # Keep a reference so garbage collection cannot close the pipe.
        _KEEPALIVE.append(popen.stdin)
    # Detach the handle so GC neither closes it (WinError 6) nor half-tracks
    # the Popen; the kernel reclaims it when the child exits.
    if os.name == "nt" and getattr(popen, "_handle", None) is not None:
        popen.returncode = 0
        popen._handle.Detach()
    return pid


def _force_kill(pid: int) -> bool:
    """Last-resort termination for a process that ignored the sentinel."""
    if os.name == "nt":
        proc = subprocess.run(
            ["taskkill", "/PID", str(pid), "/F"],
            capture_output=True,
            text=True,
        )
        return proc.returncode == 0
    try:
        os.kill(pid, 15)
        return True
    except OSError:
        return False


# --- restart backoff ------------------------------------------------------------


class RestartBackoff:
    """Per-target exponential backoff so a broken startup cannot spin."""

    def __init__(
        self,
        *,
        base_seconds: float = BACKOFF_BASE_SECONDS,
        max_seconds: float = BACKOFF_MAX_SECONDS,
    ) -> None:
        self._base = base_seconds
        self._max = max_seconds
        self._failures: dict[str, int] = {}
        self._next_allowed: dict[str, float] = {}

    def allow(self, target: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        return now >= self._next_allowed.get(target, 0.0)

    def record_failure(self, target: str, now: float | None = None) -> float:
        now = time.time() if now is None else now
        failures = self._failures.get(target, 0) + 1
        self._failures[target] = failures
        delay = min(self._max, self._base * (2 ** (failures - 1)))
        self._next_allowed[target] = now + delay
        return delay

    def reset(self, target: str) -> None:
        self._failures.pop(target, None)
        self._next_allowed.pop(target, None)

    def delay_for(self, target: str) -> float:
        failures = self._failures.get(target, 0)
        if not failures:
            return 0.0
        return min(self._max, self._base * (2 ** (failures - 1)))


# --- the watchdog loop ----------------------------------------------------------


def run_watchdog(
    role: str,
    data_dir: Path,
    *,
    poll_seconds: float = DEFAULT_POLL_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    spawn: Callable[[Sequence[str]], int] = spawn_detached,
    max_iterations: int | None = None,
) -> dict[str, Any]:
    """Run one watchdog in the foreground until a stop is requested.

    Role ``a`` watches Watchdog B and the managed MCP server; role ``b``
    watches Watchdog A only (the MCP server is Watchdog A's responsibility —
    two respawners would race). A fresh ``stop.sentinel`` at the top of any
    poll loop ends the watchdog without respawning anything.
    """
    if role not in (WATCHDOG_A, WATCHDOG_B):
        raise ValueError(f"unknown watchdog role: {role}")
    root = Path(data_dir)
    token = uuid.uuid4().hex

    # Single instance per role: a live holder (fresh heartbeat, live pid)
    # means this launch is redundant.
    existing = read_pidfile(root, role)
    if existing and existing.get("token") != token and pidfile_is_live(root, role):
        return {"action": "already-running", "pid": existing.get("pid"), "role": role}
    write_pidfile(root, role, token=token)

    targets = (WATCHDOG_B, MCP) if role == WATCHDOG_A else (WATCHDOG_A,)
    backoff = RestartBackoff()
    report: dict[str, Any] = {"role": role, "pid": os.getpid(), "respawns": []}
    iterations = 0
    try:
        while True:
            # Sentinel first: never respawn while a stop is in flight.
            if stop_requested(root):
                report["action"] = "stopped"
                return report
            # If another instance took over this role, defer to it.
            holder = read_pidfile(root, role)
            if holder and holder.get("token") not in (token, None):
                report["action"] = "superseded"
                return report
            touch_pidfile_heartbeat(root, role)

            for target in targets:
                if pidfile_is_live(root, target):
                    backoff.reset(target)
                    continue
                if not backoff.allow(target):
                    continue
                command = (
                    managed_mcp_command(root)
                    if target == MCP
                    else watchdog_command(target, root, poll_seconds=poll_seconds)
                )
                try:
                    pid = spawn(command)
                except OSError:
                    backoff.record_failure(target)
                    continue
                backoff.reset(target)
                report["respawns"].append({"target": target, "pid": pid})
                report["action"] = "watching"

            iterations += 1
            if max_iterations is not None and iterations >= max_iterations:
                report["action"] = report.get("action", "watching")
                return report
            sleep(poll_seconds)
    finally:
        remove_pidfile(root, role, token=token)


# --- coordinated start / stop ----------------------------------------------------


def start_all(
    data_dir: Path,
    *,
    poll_seconds: float = DEFAULT_POLL_SECONDS,
    spawn: Callable[[Sequence[str]], int] = spawn_detached,
) -> dict[str, Any]:
    """``synmory start``: clear a stale sentinel, then launch both watchdogs.

    The managed MCP server is Watchdog A's job (it spawns it on its first
    poll), so a start never races a respawn.
    """
    root = Path(data_dir)
    report: dict[str, Any] = {"sentinel": clear_stale_sentinel(root), "watchdogs": {}}
    if report["sentinel"]["action"] == "kept":
        report["action"] = "stop-in-progress"
        report["detail"] = (
            "a fresh stop.sentinel exists; wait for 'synmory stop' to finish "
            "(or >60 s for it to go stale) before starting"
        )
        return report
    for role in (WATCHDOG_A, WATCHDOG_B):
        if pidfile_is_live(root, role):
            report["watchdogs"][role] = {
                "action": "already-running",
                "pid": (read_pidfile(root, role) or {}).get("pid"),
            }
            continue
        try:
            pid = spawn(watchdog_command(role, root, poll_seconds=poll_seconds))
        except OSError as exc:
            report["watchdogs"][role] = {"action": "failed", "error": str(exc)}
            continue
        report["watchdogs"][role] = {"action": "launched", "pid": pid}
    report["action"] = "started"
    return report


def _wait_for_exit(
    root: Path,
    role: str,
    *,
    timeout: float,
    poll: float = 0.25,
    sleep: Callable[[float], None] = time.sleep,
    pid_alive: Callable[[int], "bool | None"] | None = None,
) -> dict[str, Any]:
    """Wait (bounded) for the pidfile holder of ``role`` to exit; force-kill
    only after the timeout (it ignored the sentinel — hung or broken)."""
    payload = read_pidfile(root, role)
    if payload is None:
        return {"state": "absent"}
    pid = payload.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return {"state": "invalid"}
    probe = pid_alive
    if probe is None:
        from .watchdog import pid_alive as probe  # noqa: PLC0414
    deadline = time.time() + timeout
    while probe(pid):
        if time.time() >= deadline:
            killed = _force_kill(pid)
            return {"state": "forced", "pid": pid, "killed": killed}
        sleep(poll)
    return {"state": "exited", "pid": pid}


def stop_all(
    data_dir: Path,
    *,
    watchdog_timeout: float = 15.0,
    mcp_timeout: float = 15.0,
    poll: float = 0.25,
    sleep: Callable[[float], None] = time.sleep,
    pid_alive: Callable[[int], "bool | None"] | None = None,
) -> dict[str, Any]:
    """``synmory stop``: race-free ordered teardown.

    1. write ``stop.sentinel`` (the signal — watchdogs poll it themselves,
       so nothing can race a respawn);
    2. wait for Watchdog A, then Watchdog B, then the managed MCP server
       (which flushes the outbox + WAL before exiting);
    3. delete the sentinel once all three are gone.
    """
    root = Path(data_dir)
    sentinel = write_stop_sentinel(root)
    report: dict[str, Any] = {"sentinel": str(sentinel), "processes": {}}
    timeouts = {WATCHDOG_A: watchdog_timeout, WATCHDOG_B: watchdog_timeout, MCP: mcp_timeout}
    for role in TEARDOWN_ORDER:
        report["processes"][role] = _wait_for_exit(
            root, role, timeout=timeouts[role], poll=poll, sleep=sleep, pid_alive=pid_alive
        )
    try:
        sentinel.unlink()
        report["sentinel_removed"] = True
    except FileNotFoundError:
        report["sentinel_removed"] = False
    report["action"] = "stopped"
    return report


__all__ = [
    "BACKOFF_BASE_SECONDS",
    "BACKOFF_MAX_SECONDS",
    "DEFAULT_POLL_SECONDS",
    "MCP",
    "PIDFILE_STALE_AFTER_SECONDS",
    "SENTINEL_FRESH_SECONDS",
    "TEARDOWN_ORDER",
    "WATCHDOG_A",
    "WATCHDOG_B",
    "RestartBackoff",
    "clear_stale_sentinel",
    "diagnostics_dir",
    "managed_mcp_command",
    "pidfile_is_live",
    "pidfile_path",
    "read_pidfile",
    "read_stop_sentinel",
    "remove_pidfile",
    "run_watchdog",
    "sentinel_age",
    "sentinel_path",
    "spawn_detached",
    "start_all",
    "stop_all",
    "stop_requested",
    "touch_pidfile_heartbeat",
    "watchdog_command",
    "write_pidfile",
    "write_stop_sentinel",
]