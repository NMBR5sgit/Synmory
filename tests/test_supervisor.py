"""Boot-start supervisor registration: consent gate, elevation, idempotency.

Registering the supervisor changes machine state, so these tests pin the
owner-consent protocol (explain -> ask -> elevate -> verify) and the
generated artifacts, without ever touching the real machine: every test
injects a fake ``run`` for subprocess calls.
"""

from __future__ import annotations

import json
import plistlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

from synmory import cli, supervisor


def _proc(cmd, returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)


class FakeRun:
    """Records every subprocess call; fakes the supervisor status probe.

    ``status_mode`` mirrors the three probe outcomes: ``ready`` (task exists),
    ``missing`` (NOT_FOUND), ``denied`` (query blocked by ACLs -> unknown).
    A successful elevation also simulates the elevated child: it writes
    ``self.marker`` to the ``Set-Content -LiteralPath`` target embedded in the
    generated script, exactly like the real elevated process does.
    """

    def __init__(
        self,
        registered: bool = False,
        elevation_rc: int = 0,
        status_mode: str | None = None,
        marker: str = "OK",
        write_marker: bool = True,
        event_log_output: str = "NONE",
    ):
        self.registered = registered
        self.elevation_rc = elevation_rc
        self.status_mode = status_mode or ("ready" if registered else "missing")
        self.marker = marker
        self.write_marker = write_marker
        self.event_log_output = event_log_output
        self.calls: list[list[str]] = []

    def __call__(self, cmd, **kwargs):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        joined = " ".join(cmd)
        if "Get-WinEvent" in joined:
            return _proc(cmd, 0, self.event_log_output)
        if "Get-ScheduledTask" in joined:
            if self.status_mode == "ready":
                return _proc(cmd, 0, "STATE:Ready")
            if self.status_mode == "denied":
                return _proc(cmd, 0, "ERROR:Access is denied.")
            return _proc(cmd, 0, "NOT_FOUND")
        if "launchctl print" in joined:
            if self.status_mode == "ready":
                return _proc(cmd, 0, "")
            if self.status_mode == "denied":
                return _proc(cmd, 1, "", "some other failure")
            return _proc(cmd, 1, "", "Could not find service /io.synmory.host")
        if "systemctl is-enabled" in joined:
            if self.status_mode == "ready":
                return _proc(cmd, 0, "enabled")
            if self.status_mode == "denied":
                return _proc(cmd, 2, "", "systemctl unavailable")
            return _proc(cmd, 1, "not-found")
        if "-Verb" in joined and "RunAs" in joined:
            if self.elevation_rc == 0:
                self.registered = True
                self.status_mode = "ready"  # the task now exists
                if self.write_marker:
                    self._write_elevated_marker(joined)
            return _proc(cmd, self.elevation_rc)
        return _proc(cmd, 0)

    def _write_elevated_marker(self, joined: str) -> None:
        # Find the script the elevation launches, then the marker file the
        # generated script writes its outcome to.
        script_match = re.search(r"-File','([^']+)'", joined)
        if not script_match:
            return
        script = Path(script_match.group(1)).read_text(encoding="utf-8")
        marker_match = re.search(r"Set-Content -LiteralPath '([^']+)' -Value 'OK'", script)
        if not marker_match:
            return
        Path(marker_match.group(1)).write_text(self.marker, encoding="utf-8-sig")

    @property
    def elevations(self) -> list[list[str]]:
        return [c for c in self.calls if any("RunAs" in a for a in c)]


# --- generated artifacts -----------------------------------------------------


def test_windows_task_script_registers_system_boot_task(tmp_path: Path):
    script = supervisor.windows_task_script(tmp_path / "store", r"C:\py\python.exe")
    assert "Register-ScheduledTask" in script
    assert supervisor.WINDOWS_TASK_NAME in script
    assert '"SYSTEM"' in script
    assert "AtStartup" in script
    assert str(tmp_path / "store") in script
    assert r"C:\py\python.exe" in script
    assert "Start-ScheduledTask" in script
    # The generated script runs only after an explicit owner yes.
    assert "owner consented" in script


def test_windows_elevation_command_uses_uac(tmp_path: Path):
    cmd = supervisor.windows_elevation_command(tmp_path / "s.ps1")
    assert cmd[0] == "powershell"
    assert "-Verb RunAs" in cmd[-1]
    assert "-File" in cmd[-1]
    assert str(tmp_path / "s.ps1") in cmd[-1]
    # The owner answers the UAC prompt; the command never disables it.
    assert "-NonInteractive" not in cmd[-1]


def test_windows_task_script_writes_result_marker(tmp_path: Path):
    marker = tmp_path / "result.txt"
    script = supervisor.windows_task_script(
        tmp_path / "store", r"C:\py\python.exe", result_path=marker
    )
    assert str(marker) in script
    assert "-Value 'OK'" in script
    assert "'FAIL: ' + $_.Exception.Message" in script
    # Without a marker path the script stays clean (no dangling Set-Content).
    plain = supervisor.windows_task_script(tmp_path / "store", "py")
    assert "Set-Content" not in plain


def test_windows_elevation_command_propagates_exit_code(tmp_path: Path):
    cmd = supervisor.windows_elevation_command(tmp_path / "s.ps1")
    # Start-Process -Wait alone hides the child's exit code; -PassThru plus
    # an explicit exit makes registration failures visible to the parent.
    assert "-PassThru" in cmd[-1]
    assert "exit $p.ExitCode" in cmd[-1]


def test_launchd_plist_is_valid_and_points_at_host(tmp_path: Path):
    raw = supervisor.launchd_plist(tmp_path / "store", "/usr/bin/python3")
    plist = plistlib.loads(raw.encode("utf-8"))
    assert plist["Label"] == supervisor.LAUNCHD_LABEL
    assert plist["ProgramArguments"][-3:] == ["host", "--data-dir", str(tmp_path / "store")]
    assert plist["RunAtLoad"] is True


def test_systemd_unit_points_at_host(tmp_path: Path):
    unit = supervisor.systemd_unit(tmp_path / "store", "/usr/bin/python3")
    assert "ExecStart=/usr/bin/python3 -m synmory host --data-dir" in unit
    assert f"--data-dir {tmp_path / 'store'}" in unit
    assert "WantedBy=multi-user.target" in unit


# --- consent protocol --------------------------------------------------------


def test_already_registered_short_circuits(tmp_path: Path):
    fake = FakeRun(registered=True)
    result = supervisor.install_supervisor(tmp_path, yes=True, run=fake)
    assert result["action"] == "already_registered"
    assert result["registered"] is True
    assert fake.elevations == []


def test_non_interactive_without_yes_requires_consent(tmp_path: Path):
    fake = FakeRun(registered=False)
    result = supervisor.install_supervisor(
        tmp_path, yes=False, stdin_is_tty=False, run=fake
    )
    assert result["action"] == "consent_required"
    assert result["install_command"] == "synmory install-supervisor --yes"
    protocol = result["agent_protocol"]
    assert protocol["ask_owner_first"] is True
    assert protocol["on_yes"] == "synmory install-supervisor --yes"
    assert "never" in protocol["never"].lower()
    # Nothing was elevated: consent comes before any machine change.
    assert fake.elevations == []


def test_interactive_no_answer_declines(tmp_path: Path):
    fake = FakeRun(registered=False)
    result = supervisor.install_supervisor(
        tmp_path, yes=False, stdin_is_tty=True, input_fn=lambda _p: "n", run=fake
    )
    assert result["action"] == "declined"
    assert fake.elevations == []


def test_prompt_eof_is_declined_not_a_crash(tmp_path: Path):
    # An agent pipe that reports as a TTY but carries no input must decline
    # cleanly instead of raising EOFError.
    def boom(_prompt: str) -> str:
        raise EOFError

    fake = FakeRun(registered=False)
    result = supervisor.install_supervisor(
        tmp_path, yes=False, stdin_is_tty=True, input_fn=boom, run=fake
    )
    assert result["action"] == "declined"
    assert fake.elevations == []


def test_interactive_yes_elevates_then_verifies(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    fake = FakeRun(registered=False)
    result = supervisor.install_supervisor(
        tmp_path, yes=True, stdin_is_tty=False, run=fake
    )
    assert result["action"] == "registered"
    assert len(fake.elevations) == 1
    assert "-Verb RunAs" in fake.elevations[0][-1]
    # The elevated child's marker is surfaced for audit.
    assert result["registration_output"] == "OK"
    # The exact script that ran elevated is reported for audit.
    assert "Register-ScheduledTask" in result["script"]
    assert sys.executable in result["script"]
    assert str(tmp_path) in result["script"]


def test_blocked_status_probe_is_unknown_not_missing(tmp_path: Path):
    # ACLs deny the query (observed on real machines): the probe must report
    # unknown, so the flow still asks for consent instead of claiming either
    # "already registered" or "not installed".
    fake = FakeRun(status_mode="denied")
    status = supervisor.supervisor_status(run=fake)
    assert status["registered"] is None
    result = supervisor.install_supervisor(
        tmp_path, yes=False, stdin_is_tty=False, run=fake
    )
    assert result["action"] == "consent_required"
    assert fake.elevations == []


def test_absent_task_probe_is_missing_not_unknown():
    # Get-ScheduledTask -ErrorAction Stop raises ObjectNotFound for a missing
    # task; that means "not registered", not "unknown".
    class _Absent(FakeRun):
        def __call__(self, cmd, **kwargs):
            self.calls.append([str(c) for c in cmd])
            return _proc(
                cmd,
                0,
                "ERROR:No MSFT_ScheduledTask objects found with property "
                "'TaskName' equal to 'Synmory Memory Host'.",
            )

    status = supervisor.supervisor_status(run=_Absent())
    assert status["registered"] is False


def test_elevation_failure_is_reported_honestly(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    # Owner declined the UAC prompt: Start-Process surfaces a failure.
    fake = FakeRun(registered=False, elevation_rc=1)
    result = supervisor.install_supervisor(
        tmp_path, yes=True, stdin_is_tty=False, run=fake
    )
    assert result["action"] == "elevation_failed"
    assert result["registered"] is False


def test_fail_marker_is_reported_even_with_rc_zero(tmp_path: Path, monkeypatch):
    # The observed failure mode: the elevated shell exits 0 while the
    # registration inside it failed. The child's FAIL marker must be
    # surfaced instead of a silent "registered".
    monkeypatch.setattr(sys, "platform", "win32")
    fake = FakeRun(registered=False, marker="FAIL: Register-ScheduledTask denied")
    result = supervisor.install_supervisor(
        tmp_path, yes=True, stdin_is_tty=False, run=fake
    )
    assert result["action"] == "elevation_failed"
    assert result["registered"] is False
    assert result["registration_output"].startswith("FAIL:")
    assert "denied" in result["error"]


def test_missing_marker_with_rc_zero_stays_unverified(tmp_path: Path, monkeypatch):
    # rc 0 but the child never wrote a marker, the event log has no evidence,
    # and the probe cannot see the task: the result must stay
    # registered_unverified, never a bare "registered".
    monkeypatch.setattr(sys, "platform", "win32")

    class _SilentChild(FakeRun):
        def __call__(self, cmd, **kwargs):
            self.calls.append([str(c) for c in cmd])
            if any("RunAs" in str(c) for c in cmd):
                return _proc(cmd, 0)  # ran, but no task and no marker
            return super().__call__(cmd, **kwargs)

    fake = _SilentChild(registered=False, status_mode="denied")
    result = supervisor.install_supervisor(
        tmp_path, yes=True, stdin_is_tty=False, run=fake
    )
    assert result["action"] == "registered_unverified"
    assert result["registered"] is False
    assert result["registration_output"] is None


def test_missing_marker_falls_back_to_event_log_evidence(
    tmp_path: Path, monkeypatch
):
    # Observed live: the parent (sandboxed shell) could not see the elevated
    # child's OK marker, yet the Task Scheduler service logged the
    # registration. The event-log fallback must upgrade the result.
    monkeypatch.setattr(sys, "platform", "win32")

    class _NoMarker(FakeRun):
        def __call__(self, cmd, **kwargs):
            self.calls.append([str(c) for c in cmd])
            if any("RunAs" in str(c) for c in cmd):
                return _proc(cmd, 0)  # registered per the service log
            return super().__call__(cmd, **kwargs)

    fake = _NoMarker(registered=False, status_mode="missing")
    fake.event_log_output = (
        'EVIDENCE: id=140 at=2026-12-07T15:39:06 User "U" updated Task '
        'Scheduler task "\\Synmory Memory Host"'
    )
    result = supervisor.install_supervisor(
        tmp_path, yes=True, stdin_is_tty=False, run=fake
    )
    assert result["action"] == "registered"
    assert result["registered"] is True
    assert result["registration_output"].startswith("EVIDENCE:")
    assert result["verify"]["registered"] is True
    assert "evidence" in result["verify"]


def test_marker_ok_upgrades_blind_probe(tmp_path: Path, monkeypatch):
    # The child's OK marker is written only after Register+Start succeeded;
    # it must outweigh a probe that cannot see the task.
    monkeypatch.setattr(sys, "platform", "win32")

    class _BlindProbe(FakeRun):
        def __call__(self, cmd, **kwargs):
            self.calls.append([str(c) for c in cmd])
            if "Get-ScheduledTask" in " ".join(str(c) for c in cmd):
                return _proc(cmd, 0, "NOT_FOUND")  # blind, task is there
            return super().__call__(cmd, **kwargs)

    fake = _BlindProbe(registered=False)
    result = supervisor.install_supervisor(
        tmp_path, yes=True, stdin_is_tty=False, run=fake
    )
    assert result["action"] == "registered"
    assert result["registration_output"] == "OK"
    assert result["verify"]["registered"] is True
    assert result["verify"]["state"] == "elevated_marker"


def test_windows_event_log_evidence_parsing():
    def fake_run(output):
        def run(cmd, **kwargs):
            return _proc(cmd, 0, output)

        return run

    ev = supervisor.windows_event_log_evidence(
        "Synmory Memory Host",
        run=fake_run("EVIDENCE: id=140 at=2026-12-07T15:39:06 updated task\n"),
    )
    assert ev is not None and ev.startswith("EVIDENCE:")
    assert supervisor.windows_event_log_evidence("T", run=fake_run("NONE")) is None
    assert (
        supervisor.windows_event_log_evidence("T", run=fake_run("LOGERR: off"))
        is None
    )

    def boom(cmd, **kwargs):
        raise OSError("powershell missing")

    assert supervisor.windows_event_log_evidence("T", run=boom) is None


# --- CLI surface -------------------------------------------------------------


def test_cli_install_supervisor_exit_codes(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(
        cli,
        "install_supervisor",
        lambda root, *, yes: {
            "action": "consent_required",
            "registered": False,
            "install_command": "synmory install-supervisor --yes",
        },
    )
    assert cli.main(["install-supervisor", "--data-dir", str(tmp_path)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert "summary" in out

    monkeypatch.setattr(
        cli,
        "install_supervisor",
        lambda root, *, yes: {"action": "registered", "label": "x", "registered": True},
    )
    assert cli.main(["install-supervisor", "--data-dir", str(tmp_path), "--yes"]) == 0


def test_cli_install_engine_reports_supervisor_and_protocol(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.setattr(cli, "supervisor_status", lambda: {"registered": True, "state": "Ready"})
    monkeypatch.setattr(
        cli, "install_supervisor", lambda *a, **k: pytest.fail("must not prompt non-TTY")
    )
    store = tmp_path / "store"
    rc = cli.main(["install-engine", "--data-dir", str(store)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["supervisor"]["registered"] is True
    steps = out["next_steps"]
    assert "install-supervisor" in steps["install"]
    assert steps["agent_protocol"]["ask_owner_first"] is True
    assert "install-supervisor --yes" in steps["agent_protocol"]["on_yes"]