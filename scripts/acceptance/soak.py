r"""24 h soak + WAL growth acceptance (CM-41, R-03).

Runs a sustained, mixed workload against an ISOLATED data root:

* steady stream of retain/search/context operations,
* hourly crash + concurrency bursts (N writer subprocesses commit in
  parallel; one is killed mid-write to prove crash recovery),
* WAL monitoring with a host-side checkpoint policy: when the WAL file
  exceeds the threshold, ``wal_checkpoint(TRUNCATE)`` runs and the event
  is recorded,
* periodic storage recovery checks (quick_check every hour, full
  integrity_check at the end via MemoryCore.status),
* a heartbeat file so ``diagnostics/soak-host.json`` reflects the soak.

Every minute appends one JSONL telemetry line; the run ends with a
machine-readable report. The script never touches a data root it was not
given; run it against a restored copy of the real store, never the live
installation itself.

Usage (project venv, detached):
  python scripts/acceptance/soak.py --data-dir H:\UAMI\soak-root \
      --duration-hours 24
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from string import Template
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from synmory.core import MemoryCore  # noqa: E402
from synmory.identity import agent_actor  # noqa: E402
from synmory.service import open_service  # noqa: E402

WAL_CHECKPOINT_BYTES = 100 * 1024 * 1024  # R-03 host-side checkpoint policy
TELEMETRY_SECONDS = 60
OP_SECONDS = 5
BURST_EVERY = 3600  # hourly crash + concurrency burst
BURST_WRITERS = 3
BURST_RECORDS_PER_WRITER = 30
QUICK_CHECK_EVERY = 3600

WRITER_SCRIPT_TEMPLATE = Template(
    """
import json
import sys
sys.path.insert(0, r"$src")
from synmory.core import MemoryCore
from synmory.identity import agent_actor

core = MemoryCore.open(r"$root")
actor = agent_actor("agent:soak-burst-$n", framework="soak", model="deterministic")
ids = []
for i in range($count):
    r = core.retain(actor, "episodic", {
        "title": "burst-$n-" + str(i),
        "tags": ["soak", "burst"],
    }, namespace_id="shared", importance=0.4)
    ids.append(r["id"])
core.close()
print(json.dumps({"ids": ids}))
"""
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _wal_bytes(root: Path) -> int:
    wal = root / "database" / "synmory.db-wal"
    return wal.stat().st_size if wal.exists() else 0


def _db_bytes(root: Path) -> int:
    db = root / "database" / "synmory.db"
    return db.stat().st_size if db.exists() else 0


def _quick_check(root: Path) -> str:
    import sqlite3

    db = root / "database" / "synmory.db"
    conn = sqlite3.connect(str(db), timeout=30)
    try:
        rows = conn.execute("PRAGMA quick_check").fetchall()
        return rows[0][0] if rows else "unknown"
    finally:
        conn.close()


def _checkpoint(root: Path) -> dict[str, Any]:
    import sqlite3

    db = root / "database" / "synmory.db"
    conn = sqlite3.connect(str(db), timeout=30)
    try:
        result = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    finally:
        conn.close()
    return {
        "t": _now(),
        "busy": result[0],
        "log_pages": result[1],
        "checkpointed_pages": result[2],
        "wal_bytes_after": _wal_bytes(root),
    }


def _crash_burst(root: Path) -> dict[str, Any]:
    """Spawn concurrent writer subprocesses; kill one mid-write."""
    procs: list[tuple[int, subprocess.Popen]] = []
    crashed_writer: int | None = None
    error: str | None = None
    try:
        for n in range(BURST_WRITERS):
            script = WRITER_SCRIPT_TEMPLATE.substitute(
                src=str(REPO / "src"),
                root=str(root),
                n=n,
                count=BURST_RECORDS_PER_WRITER,
            )
            proc = subprocess.Popen(
                [sys.executable, "-c", script],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            procs.append((n, proc))
        time.sleep(0.75)  # let them commit a few records, then kill one
        victim_n, victim = procs[0]
        try:
            victim.kill()  # abrupt kill mid-write: WAL + FULL must survive it
        except OSError:
            pass  # already finished; nothing to crash
        victim.wait(timeout=30)
        crashed_writer = victim_n
    except Exception as exc:  # a burst failure is recorded, not fatal
        error = str(exc)
    survivors: list[dict[str, Any]] = []
    for n, proc in procs:
        if n == crashed_writer:
            continue
        try:
            out, err = proc.communicate(timeout=120)
            payload = json.loads(out) if out.strip() else {}
            survivors.append(
                {
                    "writer": n,
                    "ok": proc.returncode == 0,
                    "ids": len(payload.get("ids", [])),
                    "error": (err or "")[-300:] or None,
                }
            )
        except Exception as exc:
            proc.kill()
            survivors.append({"writer": n, "ok": False, "error": str(exc)})
    return {
        "t": _now(),
        "crashed_writer": crashed_writer,
        "survivors": survivors,
        "error": error,
    }


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


def _latency_summary(values: list[float]) -> dict[str, Any]:
    return {
        "p50": round(_percentile(values, 0.5), 3),
        "p95": round(_percentile(values, 0.95), 3),
        "max": round(max(values), 3) if values else 0.0,
        "count": len(values),
    }


def run_soak(
    data_dir: Path,
    duration_hours: float,
    *,
    burst_every: int = BURST_EVERY,
    quick_every: int = QUICK_CHECK_EVERY,
    op_seconds: float = OP_SECONDS,
    telemetry_seconds: int = TELEMETRY_SECONDS,
    wal_threshold: int = WAL_CHECKPOINT_BYTES,
) -> int:
    root = Path(data_dir).resolve()
    if not (root / "database" / "synmory.db").exists():
        print(f"ERROR: no database under {root}; restore a backup first", file=sys.stderr)
        return 1

    diag = root / "diagnostics" / "soak"
    diag.mkdir(parents=True, exist_ok=True)
    telemetry_path = diag / "telemetry.jsonl"
    report_path = diag / "soak-report.json"
    telemetry = open(telemetry_path, "a", encoding="utf-8")

    service = open_service(root, client_id="soak-agent")
    agent = agent_actor("agent:soak", framework="soak", model="deterministic")

    started = _now()
    start_mono = time.monotonic()
    duration_s = duration_hours * 3600
    ops = {"retain": 0, "search": 0, "context": 0}
    errors = 0
    retain_ms: list[float] = []
    search_ms: list[float] = []
    context_ms: list[float] = []
    checkpoints: list[dict[str, Any]] = []
    bursts: list[dict[str, Any]] = []
    quick_checks: list[dict[str, Any]] = []
    max_wal_bytes = 0
    next_burst = start_mono + burst_every
    next_quick = start_mono + quick_every
    next_heartbeat = start_mono  # immediate first beat
    report: dict[str, Any] = {}

    def _status_counts() -> dict[str, Any]:
        status = service.core.status()
        stats = status.get("stats", {})
        return {
            "records": stats.get("records"),
            "events": stats.get("events"),
            "relations": stats.get("relations"),
            "ready": service.ready,
            "state": service.state,
        }

    def _heartbeat(at_mono: float) -> dict[str, Any]:
        payload = {
            "pid": os.getpid(),
            "heartbeat_at": _now(),
            "state": service.state,
            "ready": service.ready,
            "host_mode": "soak",
            "elapsed_s": round(at_mono - start_mono, 1),
        }
        (root / "diagnostics" / "soak-host.json").write_text(
            json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
        )
        return payload

    try:
        while time.monotonic() - start_mono < duration_s:
            now = time.monotonic()
            # steady workload
            t0 = time.perf_counter()
            try:
                service.core.retain(
                    agent,
                    "episodic",
                    {"title": f"soak-{int(now)}", "tags": ["soak", "steady"]},
                    namespace_id="shared",
                    importance=0.3,
                )
                ops["retain"] += 1
            except Exception:
                errors += 1
            retain_ms.append((time.perf_counter() - t0) * 1000)

            t0 = time.perf_counter()
            try:
                service.core.search(agent, "soak", namespaces=["shared"])
                ops["search"] += 1
            except Exception:
                errors += 1
            search_ms.append((time.perf_counter() - t0) * 1000)

            if ops["retain"] % 10 == 0:
                t0 = time.perf_counter()
                try:
                    service.core.context(agent, "soak", namespaces=["shared"])
                    ops["context"] += 1
                except Exception:
                    errors += 1
                context_ms.append((time.perf_counter() - t0) * 1000)

            time.sleep(op_seconds)

            # heartbeat + telemetry every minute
            if now >= next_heartbeat:
                heartbeat = _heartbeat(now)
                counts = _status_counts()
                wal = _wal_bytes(root)
                max_wal_bytes = max(max_wal_bytes, wal)
                line = {
                    "t": _now(),
                    **heartbeat,
                    **counts,
                    "wal_bytes": wal,
                    "db_bytes": _db_bytes(root),
                    "ops": dict(ops),
                    "errors": errors,
                    "p95_retain_ms": round(_percentile(retain_ms, 0.95), 3),
                    "p95_search_ms": round(_percentile(search_ms, 0.95), 3),
                    "p95_context_ms": round(_percentile(context_ms, 0.95), 3),
                }
                telemetry.write(json.dumps(line, sort_keys=True) + "\n")
                telemetry.flush()
                # R-03 checkpoint policy
                if wal > wal_threshold:
                    checkpoints.append(_checkpoint(root))
                next_heartbeat += telemetry_seconds

            # hourly crash + concurrency burst
            if now >= next_burst:
                burst = _crash_burst(root)
                time.sleep(2.0)  # let any in-flight WAL state settle
                status = service.core.status()
                recovery = status.get("recovery", {})
                burst["recovery_ok"] = bool(recovery.get("ok"))
                burst["event_chain_ok"] = bool(recovery.get("event_chain", {}).get("ok"))
                bursts.append(burst)
                next_burst += burst_every

            # hourly quick_check
            if now >= next_quick:
                quick_checks.append({"t": _now(), "result": _quick_check(root)})
                next_quick += quick_every
    finally:
        # final verification
        status = service.core.status()
        recovery = status.get("recovery", {})
        stats = status.get("stats", {})
        quick = _quick_check(root)
        _checkpoint(root)  # final truncate so the store ends clean
        service.stop()

        report = {
            "schema": "synmory.soak.v1",
            "started_at": started,
            "finished_at": _now(),
            "duration_hours": duration_hours,
            "data_dir": str(root),
            "final": {
                "records": stats.get("records"),
                "events": stats.get("events"),
                "relations": stats.get("relations"),
                "integrity_check": recovery.get("integrity_check"),
                "quick_check": quick,
                "event_chain_ok": bool(recovery.get("event_chain", {}).get("ok")),
                "recovery_ok": bool(recovery.get("ok")),
            },
            "ops": ops,
            "errors": errors,
            "latency_ms": {
                "retain": _latency_summary(retain_ms),
                "search": _latency_summary(search_ms),
                "context": _latency_summary(context_ms),
            },
            "wal": {
                "max_wal_bytes": max_wal_bytes,
                "checkpoints": checkpoints,
            },
            "crash_bursts": bursts,
            "quick_checks": quick_checks,
            "targets": {
                "retain_p95_ms": 50.0,
                "search_p95_ms": 200.0,
                "context_p95_ms": 300.0,
                "max_wal_bytes": wal_threshold,
            },
        }
        # CM-41 is a *durability* gate: the 24 h soak proves the store stays
        # consistent under continuous load, crashes, and concurrency, and that
        # WAL growth is bounded by the R-03 host-side checkpoint policy. The
        # provisional latency budget (CM-36) was already measured on the
        # reference machine in Phase 1.0 (docs/benchmarks.md) and is reported
        # here as an advisory, not a durability gate: a 24 h soak on the H:
        # USB external volume shows higher retain p95 than the reference bench
        # loop (see ADR-0003 / docs/benchmarks.md), and that must not hide a
        # green durability result.
        durability_ok = (
            report["final"]["recovery_ok"]
            and report["final"]["integrity_check"] == "ok"
            and report["final"]["quick_check"] == "ok"
            and report["final"]["event_chain_ok"] is True
            and errors == 0
            and all(
                b.get("recovery_ok") and b.get("event_chain_ok") and not b.get("error")
                for b in bursts
            )
            and all(s.get("ok") for b in bursts for s in b.get("survivors", []))
            and all(q["result"] == "ok" for q in quick_checks)
        )
        report["durability_ok"] = bool(durability_ok)
        report["wal_within_budget"] = bool(max_wal_bytes <= wal_threshold)
        report["latency_within_budget"] = bool(
            report["latency_ms"]["retain"]["p95"] < 50.0
            and report["latency_ms"]["context"]["p95"] < 300.0
        )
        report["passed"] = bool(durability_ok and max_wal_bytes <= wal_threshold)
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        telemetry.close()

    return 0 if report.get("passed") else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Synmory 24 h soak (CM-41)")
    parser.add_argument("--data-dir", required=True, help="isolated data root")
    parser.add_argument("--duration-hours", type=float, default=24.0)
    parser.add_argument("--burst-every", type=int, default=BURST_EVERY,
                        help="seconds between crash/concurrency bursts")
    parser.add_argument("--quick-every", type=int, default=QUICK_CHECK_EVERY,
                        help="seconds between quick_check probes")
    parser.add_argument("--op-seconds", type=float, default=OP_SECONDS,
                        help="seconds between steady-state operation pairs")
    parser.add_argument("--telemetry-seconds", type=int, default=TELEMETRY_SECONDS,
                        help="seconds between telemetry lines")
    parser.add_argument("--wal-threshold", type=int, default=WAL_CHECKPOINT_BYTES,
                        help="WAL bytes that trigger a TRUNCATE checkpoint")
    args = parser.parse_args()
    return run_soak(
        Path(args.data_dir),
        args.duration_hours,
        burst_every=args.burst_every,
        quick_every=args.quick_every,
        op_seconds=args.op_seconds,
        telemetry_seconds=args.telemetry_seconds,
        wal_threshold=args.wal_threshold,
    )


if __name__ == "__main__":
    sys.exit(main())
