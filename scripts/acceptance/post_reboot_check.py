"""Post-reboot acceptance checks for the Synmory host and client configs.

Run after the machine restarts, before touching anything else:

  .\\.venv\\Scripts\\python.exe scripts\\acceptance\\post_reboot_check.py

It verifies that the SYSTEM startup task produced a fresh heartbeat after the
current boot, that the real data root is ready, and that every client config
still points at Synmory. It writes ``docs/evidence/post-reboot.json``.

Client *restart* proof is not fully automatable: each client must be opened
and call ``memory_status``. This script records the config/connection state
and leaves that final step explicit.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
PYTHON = REPO / ".venv" / "Scripts" / "python.exe"


def discover_data_dir() -> Path:
    """Resolve the engine's data root from the machine registration record.

    Never hardcodes a location: reads the same registration file the engine
    CLI uses (``synmory.registration``), or fails with instructions.
    """
    try:
        from synmory.registration import discover

        found = discover()
    except Exception:
        found = None
    if found is None:
        raise SystemExit(
            "no engine registration found; run `synmory install-engine` or "
            "pass --data-dir <root> explicitly"
        )
    return Path(found)


def find_codex() -> Path | None:
    """Locate a Codex CLI install without pinning a version-specific path."""
    import glob

    pattern = str(
        Path(r"C:\Program Files\WindowsApps")
        / "OpenAI.Codex_*"
        / "app"
        / "resources"
        / "codex.exe"
    )
    matches = sorted(glob.glob(pattern))
    return Path(matches[-1]) if matches else None


def run(cmd: list[str], timeout: int = 90) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            cwd=str(REPO),
        )
        return {
            "returncode": proc.returncode,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }
    except Exception as exc:  # command missing or timed out
        return {"returncode": None, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def boot_time() -> datetime | None:
    result = run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime"
            ".ToUniversalTime().ToString('o')",
        ],
        timeout=60,
    )
    return parse_time(result["stdout"])


def task_state() -> dict[str, Any]:
    result = run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "$t = Get-ScheduledTask -TaskName 'Synmory Memory Host' -ErrorAction Stop;"
            "$i = Get-ScheduledTaskInfo -TaskName 'Synmory Memory Host';"
            "[pscustomobject]@{state=$t.State;last_run=$i.LastRunTime;"
            "last_result=$i.LastTaskResult;principal=$t.Principal.UserId;"
            "logon=$t.Principal.LogonType;run_level=$t.Principal.RunLevel} "
            "| ConvertTo-Json -Compress",
        ],
        timeout=60,
    )
    if result["returncode"] != 0:
        error = result["stderr"] or result["stdout"]
        return {
            "available": False,
            "needs_elevation": True,
            "note": "non-admin shells cannot enumerate machine tasks; run the elevated verifier",
            "error": error,
        }
    try:
        data = json.loads(result["stdout"])
    except json.JSONDecodeError:
        return {"available": False, "error": result["stdout"]}
    return {"available": True, **data}


def client_checks() -> dict[str, Any]:
    checks: dict[str, Any] = {}

    opencode_path = Path.home() / ".config" / "opencode" / "opencode.json"
    try:
        doc = json.loads(opencode_path.read_text(encoding="utf-8-sig"))
        mcp = doc.get("mcp", {})
        # OpenCode V2 keeps servers under mcp.servers; fall back to the V1 shape.
        server = mcp.get("servers", {}).get("synmory") or mcp.get("synmory") or {}
        skill = opencode_path.parent / "skills" / "synmory" / "SKILL.md"
        checks["opencode"] = {
            "config": str(opencode_path),
            "present": bool(server),
            "agent": server.get("environment", {}).get("SYNMORY_AGENT_ID"),
            "enabled": bool(server) and not server.get("disabled", False),
            "skill_present": skill.is_file(),
        }
    except Exception as exc:
        checks["opencode"] = {"config": str(opencode_path), "present": False, "error": str(exc)}

    claude = run(["claude", "mcp", "get", "synmory"], timeout=90)
    checks["claude"] = {
        "config": str(Path.home() / ".claude.json"),
        "connected": "Connected" in claude["stdout"],
        "output": claude["stdout"][-1500:],
        "error": claude["stderr"][-500:],
    }

    hermes = run(["hermes", "mcp", "list"], timeout=90)
    checks["hermes"] = {
        "config": str(Path.home() / "AppData" / "Local" / "hermes" / "config.yaml"),
        "listed": "synmory" in hermes["stdout"],
        "enabled": "synmory" in hermes["stdout"] and "enabled" in hermes["stdout"],
        "output": hermes["stdout"][-1500:],
        "error": hermes["stderr"][-500:],
    }

    codex = find_codex()
    if codex is not None:
        codex_result = run([str(codex), "mcp", "list", "--json"], timeout=90)
        try:
            servers = json.loads(codex_result["stdout"])
            entry = next((item for item in servers if item.get("name") == "synmory"), None)
            checks["codex"] = {
                "config": str(Path.home() / ".codex" / "config.toml"),
                "present": entry is not None,
                "enabled": bool(entry and entry.get("enabled")),
            }
        except json.JSONDecodeError:
            checks["codex"] = {
                "config": str(Path.home() / ".codex" / "config.toml"),
                "present": False,
                "error": codex_result["stdout"][-500:] or codex_result["stderr"][-500:],
            }
    else:
        checks["codex"] = {"config": None, "present": False, "error": "codex.exe not found"}

    kiro_path = Path.home() / ".kiro" / "settings" / "mcp.json"
    try:
        doc = json.loads(kiro_path.read_text(encoding="utf-8-sig"))
        server = doc.get("mcpServers", {}).get("synmory", {})
        checks["kiro"] = {
            "config": str(kiro_path),
            "present": bool(server),
            "agent": server.get("env", {}).get("SYNMORY_AGENT_ID"),
            "disabled": server.get("disabled"),
        }
    except Exception as exc:
        checks["kiro"] = {"config": str(kiro_path), "present": False, "error": str(exc)}

    return checks


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    write = "--no-write" not in argv
    data = None
    if "--data-dir" in argv:
        data = Path(argv[argv.index("--data-dir") + 1])
    else:
        data = discover_data_dir()
    host_health = data / "diagnostics" / "host.json"
    out = REPO / "docs" / "evidence" / "post-reboot.json"

    booted = boot_time()
    host = json.loads(host_health.read_text(encoding="utf-8")) if host_health.exists() else {}
    started = parse_time(host.get("started_at"))
    heartbeat = parse_time(host.get("heartbeat_at"))

    status = run([str(PYTHON), "-m", "synmory", "status", "--data-dir", str(data)], timeout=120)
    try:
        status_doc = json.loads(status["stdout"])
    except json.JSONDecodeError:
        status_doc = {}

    clients = client_checks()
    task = task_state()

    checks = {
        "boot_time_known": booted is not None,
        "host_health_present": bool(host),
        "host_started_after_boot": bool(booted and started and started >= booted),
        "host_heartbeat_after_boot": bool(booted and heartbeat and heartbeat >= booted),
        "host_online_ready": host.get("state") == "ONLINE_READY",
        "host_ready": host.get("ready") is True,
        "status_ready": status_doc.get("ready") is True,
        "status_journal_wal": status_doc.get("stats", {}).get("journal_mode") == "wal",
        "opencode_config_present": clients["opencode"].get("present") is True,
        "claude_connected": clients["claude"].get("connected") is True,
        "hermes_listed": clients["hermes"].get("listed") is True,
        "codex_enabled": clients["codex"].get("enabled") is True,
        "kiro_config_present": clients["kiro"].get("present") is True,
    }
    transcript = {
        "schema": "synmory.post-reboot.v1",
        "checked_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "boot_time": booted.isoformat() if booted else None,
        "host_health": {
            "started_at": host.get("started_at"),
            "heartbeat_at": host.get("heartbeat_at"),
            "beat": host.get("beat"),
            "pid": host.get("pid"),
            "state": host.get("state"),
            "ready": host.get("ready"),
            "records": host.get("recovery", {}).get("records"),
            "integrity": host.get("recovery", {}).get("integrity_check"),
        },
        "task": task,
        "status": {
            "ready": status_doc.get("ready"),
            "journal_mode": status_doc.get("stats", {}).get("journal_mode"),
            "records": status_doc.get("stats", {}).get("records"),
        },
        "clients": clients,
        "checks": checks,
        "all_passed": all(checks.values()),
        "restart_proof_pending": [
            "Open each client and call memory_status; this script cannot prove a client restart by itself."
        ],
    }
    text = json.dumps(transcript, indent=2, sort_keys=True)
    print(text)
    if write:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        print(f"\nwrote {out}")
    return 0 if transcript["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
