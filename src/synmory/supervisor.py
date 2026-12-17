"""Boot-start supervisor registration behind an explicit owner-consent gate.

The supervisor (Windows scheduled task, launchd agent, or systemd unit) runs
``synmory host`` at boot so recovery and a heartbeat exist without an
interactive login. It does **not** serve MCP: each client launches its own
stdio server against the same WAL database.

Registering it changes machine state, so nothing here happens silently:

* **Interactive terminal** — explain what will be registered, then ask
  ``[y/N]`` before touching anything.
* **Non-interactive (agents, CI)** — return ``consent_required`` with the
  exact command to run *after* the owner has explicitly said yes
  (``synmory install-supervisor --yes``). The agent's duty is to explain the
  machine change, ask, and only then launch; the OS prompt (UAC on Windows,
  sudo on Linux) is answered by the owner and never bypassed.

The registration is idempotent: an already-registered supervisor is reported,
not re-registered.
"""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Sequence

WINDOWS_TASK_NAME = "Synmory Memory Host"
WINDOWS_WATCHDOG_TASK_NAME = "Synmory Watchdog A"
LAUNCHD_LABEL = "io.synmory.host"
SYSTEMD_UNIT = "synmory.service"

_AGREED = {"y", "yes"}


def _label() -> str:
    if sys.platform == "win32":
        return WINDOWS_TASK_NAME
    if sys.platform == "darwin":
        return LAUNCHD_LABEL
    return SYSTEMD_UNIT


def _run(cmd: Sequence[str], **kwargs: Any) -> subprocess.CompletedProcess:
    kwargs.setdefault("capture_output", True)
    kwargs.setdefault("text", True)
    return subprocess.run(list(cmd), **kwargs)  # noqa: S603 - fixed argv, no shell


# --- status ----------------------------------------------------------------


def supervisor_status(*, run: Callable[..., Any] = _run) -> dict[str, Any]:
    """Report whether the boot-start supervisor is registered. Never raises."""
    platform = sys.platform
    try:
        if platform == "win32":
            proc = run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "$ErrorActionPreference='Stop'; try { $t = Get-ScheduledTask -TaskName "
                    f"'{WINDOWS_TASK_NAME}' -ErrorAction Stop; if ($t) {{ 'STATE:' + ($t.State) }} "
                    "else { 'NOT_FOUND' } } catch { 'ERROR:' + $_.Exception.Message }",
                ],
                timeout=30,
            )
            out = (proc.stdout or "").strip()
            if out.startswith("STATE:"):
                state = out[len("STATE:") :]
                return {
                    "platform": platform,
                    "registered": bool(state),
                    "label": WINDOWS_TASK_NAME,
                    "state": state or None,
                }
            if out == "NOT_FOUND":
                return {
                    "platform": platform,
                    "registered": False,
                    "label": WINDOWS_TASK_NAME,
                    "state": None,
                }
            if out.startswith("ERROR:"):
                msg = out[len("ERROR:") :]
                if "No MSFT_ScheduledTask objects found" in msg:
                    # ObjectNotFound: the task is genuinely absent.
                    return {
                        "platform": platform,
                        "registered": False,
                        "label": WINDOWS_TASK_NAME,
                        "state": None,
                    }
                # Query blocked (e.g. task ACLs deny read to this account):
                # unknown, never silently "missing" nor "present".
                return {
                    "platform": platform,
                    "registered": None,
                    "label": WINDOWS_TASK_NAME,
                    "state": None,
                    "error": out or f"unexpected probe output (rc={proc.returncode})",
                }
        if platform == "darwin":
            proc = run(
                ["launchctl", "print", f"gui/{os.getuid()}/{LAUNCHD_LABEL}"],
                timeout=30,
            )
            if proc.returncode == 0:
                return {
                    "platform": platform,
                    "registered": True,
                    "label": LAUNCHD_LABEL,
                    "state": "loaded",
                }
            text = (proc.stderr or "") + (proc.stdout or "")
            missing = "Could not find service" in text
            return {
                "platform": platform,
                "registered": False if missing else None,
                "label": LAUNCHD_LABEL,
                "state": None,
                **({} if missing else {"error": text.strip()[-500:]}),
            }
        proc = run(["systemctl", "is-enabled", SYSTEMD_UNIT], timeout=30)
        state = (proc.stdout or "").strip()
        if proc.returncode == 0 and state == "enabled":
            registered: Any = True
        elif state in ("", "disabled", "not-found"):
            registered = False
        else:
            registered = None
        return {
            "platform": platform,
            "registered": registered,
            "label": SYSTEMD_UNIT,
            "state": state or None,
        }
    except Exception as exc:  # honest degradation, never a crash
        return {
            "platform": platform,
            "registered": None,
            "label": _label(),
            "state": None,
            "error": f"{type(exc).__name__}: {exc}",
        }


# --- generated artifacts (pure; unit-testable) ------------------------------


def windows_task_script(
    data_dir: Path, python: str, result_path: Path | None = None
) -> str:
    """Inner script executed elevated; registers + starts the task.

    ``result_path`` receives ``OK`` or ``FAIL: <reason>`` from inside the
    elevated process: the outer shell cannot see the child's exit code
    otherwise, and a restricted shell may not be able to query the task
    store afterwards.
    """
    argument = f'-m synmory host --data-dir "{data_dir}"'
    marker = ""
    if result_path is not None:
        marker = (
            "    Set-Content -LiteralPath "
            f"'{result_path}' -Value 'OK' -Encoding UTF8\n"
        )
    marker_fail = ""
    if result_path is not None:
        marker_fail = (
            "    Set-Content -LiteralPath "
            f"'{result_path}' -Value ('FAIL: ' + $_.Exception.Message) "
            "-Encoding UTF8\n"
        )
    return f"""# Generated by `synmory install-supervisor` after the owner consented.
# Registers the boot-start memory host: starts at boot as SYSTEM, restarts
# on failure. Does not serve MCP; clients launch their own stdio servers.
$ErrorActionPreference = "Stop"
try {{
    $action = New-ScheduledTaskAction -Execute "{python}" -Argument '{argument}'
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit ([TimeSpan]::Zero)
    Register-ScheduledTask -TaskName "{WINDOWS_TASK_NAME}" -Action $action -Trigger $trigger `
        -Principal $principal -Settings $settings -Force | Out-Null
    Start-ScheduledTask -TaskName "{WINDOWS_TASK_NAME}"
    Write-Host "Registered and started startup task '{WINDOWS_TASK_NAME}' for {data_dir}"
{marker}}} catch {{
{marker_fail}    throw
}}
"""


def windows_watchdog_task_script(
    data_dir: Path, python: str, result_path: Path | None = None
) -> str:
    """Inner script registering the dual-watchdog boot task.

    Runs Watchdog A in the foreground (Task Scheduler keeps it alive with
    restart-on-failure); Watchdog A spawns Watchdog B and the managed MCP
    server itself, and Watchdog B restarts Watchdog A if it dies.
    """
    argument = f'-m synmory dual-watchdog --role a --data-dir "{data_dir}"'
    marker = ""
    if result_path is not None:
        marker = (
            "    Set-Content -LiteralPath "
            f"'{result_path}' -Value 'OK' -Encoding UTF8\n"
        )
    marker_fail = ""
    if result_path is not None:
        marker_fail = (
            "    Set-Content -LiteralPath "
            f"'{result_path}' -Value ('FAIL: ' + $_.Exception.Message) "
            "-Encoding UTF8\n"
        )
    return f"""# Generated by `synmory install-supervisor` after the owner consented.
# Registers the dual mutual watchdog pair: Watchdog A runs in the foreground
# (restart on failure), spawns Watchdog B and the managed MCP server; B
# restarts A if it dies. A fresh stop.sentinel ends both without respawn.
$ErrorActionPreference = "Stop"
try {{
    $action = New-ScheduledTaskAction -Execute "{python}" -Argument '{argument}'
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit ([TimeSpan]::Zero)
    Register-ScheduledTask -TaskName "{WINDOWS_WATCHDOG_TASK_NAME}" -Action $action -Trigger $trigger `
        -Principal $principal -Settings $settings -Force | Out-Null
    Start-ScheduledTask -TaskName "{WINDOWS_WATCHDOG_TASK_NAME}"
    Write-Host "Registered and started startup task '{WINDOWS_WATCHDOG_TASK_NAME}' for {data_dir}"
{marker}}} catch {{
{marker_fail}    throw
}}
"""


def windows_elevation_command(script_path: Path) -> list[str]:
    """UAC-elevated launch of the generated script; the owner answers UAC.

    ``-PassThru`` plus ``exit $p.ExitCode`` makes the elevated child's exit
    code reach the parent: ``Start-Process -Wait`` alone hides it.
    """
    return [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        "$p = Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait "
        "-PassThru -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File',"
        f"'{script_path}'; exit $p.ExitCode",
    ]


def _read_result_marker(
    path: Path, *, attempts: int = 3, delay: float = 0.2
) -> str | None:
    """Read the elevated child's outcome marker, polling briefly.

    Filesystem visibility across the elevation boundary can lag (and a
    sandboxed parent shell may not see the child's writes at all); a short
    poll absorbs flush races before the caller falls back to other evidence.
    """
    for i in range(attempts):
        try:
            if path.exists():
                text = path.read_text(encoding="utf-8-sig").strip()
                if text:
                    return text
        except OSError:
            pass
        if i + 1 < attempts:
            time.sleep(delay)
    return None


# Task Scheduler operational-log event IDs that positively prove the task
# exists: registration/update (106, 140) and instance start/launch (100, 110,
# 129, 200, 325). Deletion events are never evidence.
_TASK_POSITIVE_EVENT_IDS = (100, 106, 110, 129, 140, 200, 325)


def windows_event_log_evidence(
    task_name: str,
    *,
    window_minutes: int = 10,
    run: Callable[..., Any] = _run,
) -> str | None:
    """Evidence from the Task Scheduler operational log that the task was
    registered/launched within the window.

    This is the fallback when the elevated child's marker file is not
    readable by the parent (observed with sandboxed parent shells): the
    service-side log records registration and launch independently of the
    parent's file view. Returns a compact evidence string, or None when
    there is no evidence or the log is disabled/unavailable.
    """
    ps = (
        "$ErrorActionPreference='Stop'; try { "
        f"$name='{task_name}'; $start=(Get-Date).AddMinutes(-{int(window_minutes)}); "
        f"$ids=@({','.join(str(i) for i in _TASK_POSITIVE_EVENT_IDS)}); "
        "$ev=@(Get-WinEvent -FilterHashtable "
        "@{LogName='Microsoft-Windows-TaskScheduler/Operational'; StartTime=$start} "
        "-MaxEvents 800 -ErrorAction SilentlyContinue | Where-Object { "
        "$ids -contains $_.Id -and ([string]$_.Message) -match [regex]::Escape($name) }); "
        "if ($ev.Count -eq 0) { 'NONE' } else { $ev | Select-Object -First 6 | "
        "ForEach-Object { $m=((([string]$_.Message) -replace '\\s+',' ')); "
        "'EVIDENCE: id=' + $_.Id + ' at=' + $_.TimeCreated.ToString('s') + ' ' + "
        "$m.Substring(0,[Math]::Min(140,$m.Length)) } } "
        "} catch { 'LOGERR: ' + $_.Exception.Message }"
    )
    try:
        proc = run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            timeout=30,
        )
    except Exception:
        return None
    lines = [
        ln.strip()
        for ln in (proc.stdout or "").splitlines()
        if ln.strip().startswith("EVIDENCE:")
    ]
    return "\n".join(lines) if lines else None


def launchd_plist(data_dir: Path, python: str) -> str:
    plist = {
        "Label": LAUNCHD_LABEL,
        "ProgramArguments": [python, "-m", "synmory", "host", "--data-dir", str(data_dir)],
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": str(data_dir / "diagnostics" / "host.stdout.log"),
        "StandardErrorPath": str(data_dir / "diagnostics" / "host.stderr.log"),
    }
    return plistlib.dumps(plist, fmt=plistlib.FMT_XML).decode("utf-8")


def systemd_unit(data_dir: Path, python: str) -> str:
    return f"""[Unit]
Description=Synmory memory host (engine supervisor)
After=local-fs.target

[Service]
Type=simple
ExecStart={python} -m synmory host --data-dir {data_dir}
Restart=on-failure
RestartSec=1

[Install]
WantedBy=multi-user.target
"""


def agent_protocol() -> dict[str, Any]:
    """The consent protocol an agent must follow before elevating."""
    os_prompt = {
        "win32": "Windows: a UAC prompt appears; the owner answers it.",
        "darwin": "macOS: user LaunchAgents need no elevation.",
    }.get(sys.platform, "Linux: sudo may prompt for the owner's password.")
    return {
        "machine_change": "register a boot-start supervisor for the Synmory memory host",
        "explain_to_owner": (
            "This registers "
            f"'{_label()}' which runs `synmory host` at boot (recovery + heartbeat), "
            "plus 'Synmory Watchdog A' which runs the dual mutual watchdog pair "
            "(Watchdog A watches the MCP server and Watchdog B; Watchdog B "
            "restarts Watchdog A). A 'synmory stop' sentinel ends the pair "
            "without respawning. Neither exposes a network port."
        ),
        "ask_owner_first": True,
        "on_yes": "synmory install-supervisor --yes",
        "os_prompt": os_prompt,
        "never": "elevate without an explicit owner yes; never bypass the OS prompt",
    }


# --- install ----------------------------------------------------------------


def install_supervisor(
    data_dir: Path,
    *,
    yes: bool = False,
    stdin_is_tty: bool | None = None,
    input_fn: Callable[[str], str] = input,
    run: Callable[..., Any] = _run,
    echo: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Register the supervisor after consent. Returns a JSON-safe result."""
    if echo is None:
        def echo(message: str) -> None:
            print(message, file=sys.stderr)
    platform = sys.platform
    python = sys.executable
    result: dict[str, Any] = {
        "platform": platform,
        "data_dir": str(data_dir),
        "label": _label(),
    }

    status = supervisor_status(run=run)
    result["supervisor_before"] = status
    if status.get("registered"):
        result.update(
            action="already_registered",
            registered=True,
            verify=status,
            verify_hint=_verify_hint(platform, data_dir),
        )
        return result

    if not yes:
        tty = sys.stdin.isatty() if stdin_is_tty is None else stdin_is_tty
        if tty:
            echo(
                "Synmory will register "
                f"{_label()} to run `synmory host` at boot (recovery and "
                "heartbeat; no network port). " + agent_protocol()["os_prompt"]
            )
            try:
                answer = input_fn(
                    "Register the boot-start supervisor now? [y/N] "
                ).strip().lower()
            except (EOFError, KeyboardInterrupt):
                # Pipe that reports as a TTY but carries no input (agents):
                # an unanswered prompt is a declined prompt.
                answer = "n"
            if answer not in _AGREED:
                result.update(action="declined", registered=False)
                return result
        else:
            result.update(
                action="consent_required",
                registered=False,
                install_command="synmory install-supervisor --yes",
                agent_protocol=agent_protocol(),
            )
            return result

    result["script"] = None
    marker: str | None = None
    evidence: str | None = None
    if platform == "win32":
        work = Path(tempfile.mkdtemp(prefix="synmory-supervisor-"))
        script_path = work / "install-startup-task.ps1"
        result_path = work / "result.txt"
        # One elevation registers both tasks: the boot-start memory host and
        # the dual-watchdog pair (Watchdog A foreground, restart-on-failure;
        # A spawns B + the managed MCP server, B restarts A).
        script = windows_task_script(
            data_dir, python, result_path=result_path
        ) + windows_watchdog_task_script(
            data_dir, python, result_path=result_path
        )
        result["script"] = script
        try:
            script_path.write_text(script, encoding="utf-8")
            proc = run(windows_elevation_command(script_path), timeout=180)
            # The elevated child writes its own outcome to the marker file:
            # Start-Process -Wait hides the child's exit code, and a restricted
            # shell may not be able to query the task store afterwards.
            marker = _read_result_marker(result_path)
            result["registration_output"] = marker or None
            if marker is not None and marker.startswith("FAIL"):
                result.update(
                    action="elevation_failed",
                    registered=False,
                    error=marker[-2000:],
                )
                return result
            if proc.returncode != 0:
                result.update(
                    action="elevation_failed",
                    registered=False,
                    error=(proc.stderr or proc.stdout or "").strip()[-2000:]
                    or "elevation process failed (owner may have declined UAC)",
                )
                return result
            if marker is None:
                # rc 0 but no marker: the elevated shell ran yet the child
                # never reported (e.g. a sandboxed parent cannot see the
                # child's writes). Fall back to the service-side Task
                # Scheduler operational log before degrading to unverified.
                evidence = windows_event_log_evidence(WINDOWS_TASK_NAME, run=run)
                if evidence:
                    result["registration_output"] = evidence
        finally:
            shutil.rmtree(work, ignore_errors=True)
    elif platform == "darwin":
        agents = Path.home() / "Library" / "LaunchAgents"
        agents.mkdir(parents=True, exist_ok=True)
        plist_path = agents / f"{LAUNCHD_LABEL}.plist"
        plist_path.write_text(launchd_plist(data_dir, python), encoding="utf-8")
        run(["launchctl", "bootout", f"gui/{os.getuid()}/{LAUNCHD_LABEL}"], timeout=30)
        proc = run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist_path)], timeout=30)
        if proc.returncode != 0:
            result.update(
                action="elevation_failed",
                registered=False,
                error=(proc.stderr or proc.stdout or "").strip()[-2000:],
            )
            return result
        result["script"] = str(plist_path)
    else:
        probe = run(["sudo", "-n", "true"], timeout=30)
        if probe.returncode != 0:
            work = Path(tempfile.mkdtemp(prefix="synmory-supervisor-"))
            unit_path = work / SYSTEMD_UNIT
            unit_path.write_text(systemd_unit(data_dir, python), encoding="utf-8")
            result.update(
                action="manual_required",
                registered=False,
                commands=[
                    f"sudo cp {unit_path} /etc/systemd/system/{SYSTEMD_UNIT}",
                    "sudo systemctl daemon-reload",
                    f"sudo systemctl enable --now {SYSTEMD_UNIT}",
                    "rm -rf " + str(work),
                ],
                unit_file=str(unit_path),
            )
            return result
        work = Path(tempfile.mkdtemp(prefix="synmory-supervisor-"))
        unit_path = work / SYSTEMD_UNIT
        unit_path.write_text(systemd_unit(data_dir, python), encoding="utf-8")
        try:
            for cmd in (
                ["sudo", "-n", "cp", str(unit_path), f"/etc/systemd/system/{SYSTEMD_UNIT}"],
                ["sudo", "-n", "systemctl", "daemon-reload"],
                ["sudo", "-n", "systemctl", "enable", "--now", SYSTEMD_UNIT],
            ):
                proc = run(cmd, timeout=60)
                if proc.returncode != 0:
                    result.update(
                        action="elevation_failed",
                        registered=False,
                        error=(proc.stderr or proc.stdout or "").strip()[-2000:],
                    )
                    return result
        finally:
            shutil.rmtree(work, ignore_errors=True)

    verify = supervisor_status(run=run)
    registered = bool(verify.get("registered"))
    if not registered:
        # The status probe can be blind (sandboxed shells, ACLs). Independent
        # proof from the elevation itself upgrades the result honestly:
        # event-log evidence, or the elevated child's own OK marker (written
        # only after Register-ScheduledTask and Start-ScheduledTask succeeded).
        if evidence:
            registered = True
            verify = {
                **verify,
                "registered": True,
                "state": verify.get("state") or "event_log_evidence",
                "evidence": evidence,
            }
        elif marker == "OK":
            registered = True
            verify = {
                **verify,
                "registered": True,
                "state": verify.get("state") or "elevated_marker",
                "evidence": "elevated child wrote OK after register+start",
            }
    result.update(
        action="registered" if registered else "registered_unverified",
        registered=registered,
        verify=verify,
        verify_hint=_verify_hint(platform, data_dir),
    )
    return result


def _verify_hint(platform: str, data_dir: Path) -> str:
    if platform == "win32":
        return (
            "The task starts now and at every boot. Re-verify after a reboot: "
            f"'synmory status' and \"{data_dir}\\diagnostics\\host.json\" for ONLINE_READY."
        )
    if platform == "darwin":
        return f"launchctl print gui/$(id -u)/{LAUNCHD_LABEL} and 'synmory status'"
    return f"systemctl status {SYSTEMD_UNIT} and 'synmory status'"


def supervisor_summary(result: dict[str, Any]) -> str:
    """One-line human summary of an install_supervisor result."""
    action = result.get("action")
    if action == "already_registered":
        return f"supervisor already registered ({result.get('label')}); nothing changed"
    if action == "declined":
        return "owner declined; no machine change made"
    if action == "consent_required":
        return (
            "consent required: explain the machine change to the owner, ask, "
            "then run 'synmory install-supervisor --yes' on an explicit yes"
        )
    if action in ("registered", "registered_unverified"):
        return f"registered {result.get('label')} ({action})"
    return f"{action}: {result.get('error') or result.get('commands') or ''}"


__all__ = [
    "LAUNCHD_LABEL",
    "SYSTEMD_UNIT",
    "WINDOWS_TASK_NAME",
    "WINDOWS_WATCHDOG_TASK_NAME",
    "agent_protocol",
    "install_supervisor",
    "launchd_plist",
    "supervisor_status",
    "supervisor_summary",
    "systemd_unit",
    "windows_elevation_command",
    "windows_event_log_evidence",
    "windows_task_script",
    "windows_watchdog_task_script",
]