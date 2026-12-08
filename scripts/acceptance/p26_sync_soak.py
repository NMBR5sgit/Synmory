"""P2-6 two-client loopback sync soak (detached, self-contained).

Runs a real remote service under uvicorn on loopback and drives two
independent client installations (agent-a / agent-b), each with its own
data root, outbox, and OAuth registration. The soak interleaves:

* normal writes (memory_retain) with per-tick sync cycles — concurrent
  two-installation pushes against one server;
* explicit idempotent replays: the exact last-pushed envelope is re-pushed
  through the raw push API and must resolve to ``duplicate`` with the
  original outcome;
* a periodic offline phase for agent-b (endpoint pointed at a dead port)
  to verify OFFLINE_QUEUING, local-durable queueing, and ONLINE_READY
  recovery with a full drain;
* a periodic conflict round where both clients revise the same record from
  the same base revision (never last-write-wins; SYNC_BLOCKED_CONFLICT).

All durable state lives under the given root; nothing outside it is touched.
A JSON report + JSONL cycle log are written at the end.

Usage:
  python scripts/acceptance/p26_sync_soak.py --duration 900 --root <scratch-root>
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import uvicorn

from synmory.core import open_core
from synmory.outbox import Outbox
from synmory.remote.client import RemoteClient
from synmory.remote.app import build_remote_app
from synmory.service import (
    MemoryService,
    OFFLINE_QUEUING,
    ONLINE_READY,
    SYNC_BLOCKED_CONFLICT,
)

ENV = "local"
DEAD_PORT = 1  # nothing listens here
TICK_SECONDS = 2.0
OFFLINE_EVERY = 15
CONFLICT_EVERY = 20
REPLAY_EVERY = 10


def free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class ClientRunner:
    """One client installation: core + outbox + remote + service."""

    def __init__(self, agent_id: str, root: Path, base: str) -> None:
        self.agent_id = agent_id
        self.base = base
        self.client = RemoteClient(
            root, agent_id=agent_id, endpoint=base, environment_id=ENV
        )
        self.core = open_core(root / "data")
        self.outbox = Outbox(root / "sync" / "outbox.db", agent_id)
        self.service = MemoryService(self.core, self.outbox, remote=self.client)
        self.stats = {
            "writes_queued": 0,
            "sync_cycles": 0,
            "acked": 0,
            "errors": 0,
            "conflicts": 0,
            "fetched_events": 0,
            "replays_verified": 0,
            "states": {},
        }
        self.last_envelope: dict | None = None

    def start(self) -> dict:
        return self.service.health()

    def state(self) -> str:
        return self.service.state

    def queue_retain(self, counter: int) -> None:
        result = self.service.queue_write(
            "memory_retain",
            payload={
                "record_type": "semantic",
                "payload": {
                    "text": f"soak-{self.agent_id}-{counter}",
                    "counter": counter,
                },
            },
            agent_id=self.agent_id,
            environment_id=ENV,
        )
        self.stats["writes_queued"] += 1
        self.last_envelope = result["op"]

    def queue_revise(self, record_id: str, base_revision: int, winner: str) -> None:
        self.service.queue_write(
            "memory_revise",
            target_record_id=record_id,
            base_revision=base_revision,
            payload={"patch": {"winner": winner}, "reason": "soak conflict round"},
            agent_id=self.agent_id,
            environment_id=ENV,
        )
        self.stats["writes_queued"] += 1

    def sync(self) -> dict:
        result = self.service.sync_remote()
        self.stats["sync_cycles"] += 1
        self.stats["acked"] += int(result.get("acked", 0))
        self.stats["errors"] += len(result.get("errors") or [])
        self.stats["conflicts"] += len(result.get("conflicts") or [])
        self.stats["fetched_events"] += int(result.get("fetched_events", 0))
        state = self.service.state
        self.stats["states"][state] = self.stats["states"].get(state, 0) + 1
        return result

    def verify_replay(self) -> dict:
        """Re-push the exact last envelope; it must resolve as duplicate."""
        assert self.last_envelope is not None
        token = self.client.authenticate()
        body = self.client.push(token, [self.last_envelope])
        results = body.get("results") or []
        ok = bool(results) and all(
            r.get("status") == "duplicate" for r in results
        )
        if ok:
            self.stats["replays_verified"] += 1
        return {"ok": ok, "status": results[0].get("status") if results else None}

    def close(self) -> None:
        self.core.close()
        self.outbox.close()
        self.client.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration", type=int, default=900, help="seconds")
    parser.add_argument("--root", type=str, required=True, help="isolated scratch root (never the live store)")
    parser.add_argument("--port", type=int, default=0, help="0 = free port")
    args = parser.parse_args()

    root = Path(args.root)
    root.mkdir(parents=True, exist_ok=True)
    log_path = root / "soak-log.jsonl"
    report_path = root / "soak-report.json"
    logf = open(log_path, "a", encoding="utf-8")

    def log(entry: dict) -> None:
        entry["at"] = time.time()
        logf.write(json.dumps(entry) + "\n")
        logf.flush()

    port = args.port or free_port()
    server_root = root / "server"
    app, state = build_remote_app(server_root, host="127.0.0.1", port=port)
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, lifespan="on", log_level="error"
    )
    server = uvicorn.Server(config)
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    deadline = time.time() + 30
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("server did not start within 30s")
        time.sleep(0.02)
    base = f"http://127.0.0.1:{port}"
    log({"kind": "server_up", "base": base, "port": port})

    runners = {
        "agent-a": ClientRunner("agent-a", root / "client-a", base),
        "agent-b": ClientRunner("agent-b", root / "client-b", base),
    }
    for name, runner in runners.items():
        runner.service.start()
        log(
            {
                "kind": "client_up",
                "agent": name,
                "state": runner.state(),
                "ready": runner.service.ready,
            }
        )

    ok = True
    errors: list[str] = []
    counter = 0
    tick = 0
    record_id: str | None = None
    conflict_rounds = 0
    replay_rounds = 0
    offline_rounds = 0
    start = time.time()

    try:
        while time.time() < start + args.duration:
            tick += 1
            counter += 1
            for name in ("agent-a", "agent-b"):
                runner = runners[name]

                # --- conflict round: both revise the same record -------------
                # Runs once per tick (on agent-a) so each client queues exactly
                # one revise; leaving it unguarded would double-queue and leave
                # the other client's op pending, crossing into later ticks.
                if tick % CONFLICT_EVERY == 0 and name == "agent-a":
                    if record_id is None:
                        # Seed a shared record via agent-a.
                        runner.queue_retain(counter)
                        result = runner.sync()
                        results = result.get("results") or []
                        record_id = results[0].get("record_id") if results else None
                        if not record_id:
                            raise RuntimeError("conflict seed failed: no record_id")
                        continue
                    # Both clients read the record at revision 1 and both
                    # revise from that base: one wins, the other conflicts.
                    for r in runners.values():
                        r.queue_revise(record_id, base_revision=1, winner=r.agent_id)
                    conflict_rounds += 1
                # --- offline phase for agent-b -------------------------------
                elif tick % OFFLINE_EVERY == 0 and name == "agent-b":
                    runner.client.endpoint = f"http://127.0.0.1:{DEAD_PORT}"
                    runner.queue_retain(counter)
                    runner.queue_retain(counter)
                    result = runner.sync()
                    offline_ok = result.get("state") == OFFLINE_QUEUING
                    runner.client.endpoint = base
                    recovered = runner.sync()
                    # ONLINE_READY is the normal recovery. SYNC_BLOCKED_CONFLICT
                    # with a drained outbox is the correct §12.3 state when the
                    # offline phase collided with a conflict round: the queued
                    # conflict-revise was pushed and produced a conflict record
                    # (never last-write-won); explicit reconciliation is the
                    # required follow-up, and pending_count must be 0.
                    recovered_ok = (
                        recovered.get("state") in (ONLINE_READY, SYNC_BLOCKED_CONFLICT)
                        and runner.outbox.stats()["pending_count"] == 0
                    )
                    offline_rounds += 1
                    if not (offline_ok and recovered_ok):
                        ok = False
                        errors.append(
                            f"offline phase failed: offline={offline_ok} "
                            f"recovered={recovered_ok} "
                            f"state={recovered.get('state')}"
                        )
                    log(
                        {
                            "kind": "offline_phase",
                            "agent": name,
                            "offline_ok": offline_ok,
                            "recovered_ok": recovered_ok,
                            "state_after": recovered.get("state"),
                        }
                    )
                    continue
                else:
                    runner.queue_retain(counter)

                # --- sync cycle ----------------------------------------------
                result = runner.sync()
                if result.get("errors"):
                    ok = False
                    errors.append(f"tick {tick} {name}: {result['errors'][:2]}")
                if (
                    result.get("conflicts")
                    and name == "agent-b"
                    and tick % CONFLICT_EVERY == 0
                ):
                    if result.get("state") != SYNC_BLOCKED_CONFLICT:
                        ok = False
                        errors.append(
                            f"conflict round: agent-b state {result.get('state')}"
                        )

                # --- explicit idempotent replay -------------------------------
                if tick % REPLAY_EVERY == 0 and runner.last_envelope:
                    replay = runner.verify_replay()
                    replay_rounds += 1
                    if not replay["ok"]:
                        ok = False
                        errors.append(
                            f"replay tick {tick} {name}: {replay}"
                        )

            log(
                {
                    "kind": "tick",
                    "tick": tick,
                    "states": {
                        name: runner.state() for name, runner in runners.items()
                    },
                }
            )
            time.sleep(TICK_SECONDS)

        # --- final verification ------------------------------------------------
        for name, runner in runners.items():
            pending = runner.outbox.stats()["pending_count"]
            if pending != 0:
                ok = False
                errors.append(f"{name}: {pending} ops still pending at end")
            # If the last tick was a conflict round, agent-b legitimately ends
            # in SYNC_BLOCKED_CONFLICT with a drained outbox (§12.3: explicit
            # reconciliation is the required follow-up).
            if runner.state() not in (ONLINE_READY, SYNC_BLOCKED_CONFLICT):
                ok = False
                errors.append(f"{name}: final state {runner.state()}")
            if runner.state() == SYNC_BLOCKED_CONFLICT and pending != 0:
                ok = False
                errors.append(f"{name}: blocked with {pending} pending ops")

        # Cross-client visibility: both clients must have fetched the other's
        # events through the change stream.
        for name, runner in runners.items():
            if runner.stats["fetched_events"] == 0:
                ok = False
                errors.append(f"{name}: never fetched any remote events")

        # Server-side sanity: records exist and the ledger has activity.
        store = state.engine.core.store
        event = store.latest_event()
        log({"kind": "final_event", "event_present": event is not None})

        report = {
            "ok": ok,
            "errors": errors,
            "started_at": start,
            "ended_at": time.time(),
            "duration_requested": args.duration,
            "port": port,
            "root": str(root),
            "ticks": tick,
            "conflict_rounds": conflict_rounds,
            "offline_rounds": offline_rounds,
            "replay_rounds": replay_rounds,
            "clients": {
                name: {**runner.stats, "final_state": runner.state()}
                for name, runner in runners.items()
            },
        }
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        log({"kind": "report_written", "ok": ok})
    except Exception:
        ok = False
        errors.append(traceback.format_exc())
        report = {"ok": False, "errors": errors, "port": port, "root": str(root)}
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        log({"kind": "exception", "errors": errors})
    finally:
        for runner in runners.values():
            try:
                runner.close()
            except Exception:
                pass
        server.should_exit = True
        server_thread.join(timeout=10)
        state.close()
        logf.close()

    print(f"soak finished ok={ok} errors={errors[:5]}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
