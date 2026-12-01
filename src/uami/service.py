"""Service lifecycle and the availability state machine.

Specification §12.3 lists twelve states. Phase 1.0 runs one host with no
remote endpoint, so the service exercises the local half of the machine:
startup probing, recovery, readiness, and the local-corruption block. The
remaining states are defined here so adapters and diagnostics use one
vocabulary instead of inventing their own.

Readiness is false until recovery has completed. Health checks never create
memory records and never schedule model work.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .canonical import now_iso
from .core import MemoryCore
from .errors import NotReady
from .ids import uuid7_str
from .outbox import Outbox

DISCOVERING = "DISCOVERING"
PROBING = "PROBING"
AUTHENTICATING = "AUTHENTICATING"
ONLINE_READY = "ONLINE_READY"
ONLINE_DEGRADED = "ONLINE_DEGRADED"
OFFLINE_QUEUING = "OFFLINE_QUEUING"
RECONNECTING = "RECONNECTING"
SYNC_BLOCKED_AUTH = "SYNC_BLOCKED_AUTH"
SYNC_BLOCKED_POLICY = "SYNC_BLOCKED_POLICY"
SYNC_BLOCKED_SCHEMA = "SYNC_BLOCKED_SCHEMA"
SYNC_BLOCKED_CONFLICT = "SYNC_BLOCKED_CONFLICT"
SYNC_BLOCKED_LOCAL_CORRUPTION = "SYNC_BLOCKED_LOCAL_CORRUPTION"

STATES = (
    DISCOVERING,
    PROBING,
    AUTHENTICATING,
    ONLINE_READY,
    ONLINE_DEGRADED,
    OFFLINE_QUEUING,
    RECONNECTING,
    SYNC_BLOCKED_AUTH,
    SYNC_BLOCKED_POLICY,
    SYNC_BLOCKED_SCHEMA,
    SYNC_BLOCKED_CONFLICT,
    SYNC_BLOCKED_LOCAL_CORRUPTION,
)

READY_STATES = frozenset({ONLINE_READY})
BLOCKED_STATES = frozenset(
    {
        SYNC_BLOCKED_AUTH,
        SYNC_BLOCKED_POLICY,
        SYNC_BLOCKED_SCHEMA,
        SYNC_BLOCKED_CONFLICT,
        SYNC_BLOCKED_LOCAL_CORRUPTION,
    }
)


class MemoryService:
    def __init__(self, core: MemoryCore, outbox: Outbox | None = None) -> None:
        self.core = core
        self.outbox = outbox
        self.state = DISCOVERING
        self.boot_id = uuid7_str()
        self.started_at = now_iso()
        self.state_since = self.started_at
        self.recovery: dict[str, Any] = {}
        self.outbox_report: dict[str, Any] = {}
        self.last_health_at: str | None = None
        self.history: list[dict[str, str]] = []

    # --- lifecycle --------------------------------------------------------

    def _transition(self, state: str, detail: str = "") -> None:
        if state not in STATES:
            raise ValueError(f"unknown availability state: {state}")
        self.state = state
        self.state_since = now_iso()
        self.history.append(
            {"state": state, "at": self.state_since, "detail": detail}
        )
        if len(self.history) > 100:
            del self.history[:-100]

    def start(self) -> dict[str, Any]:
        self._transition(DISCOVERING, "loading data root and configuration")
        self._transition(PROBING, "checking storage, event chain, and indexes")
        try:
            status = self.core.status()
        except Exception as exc:  # storage could not even be opened
            self.recovery = {"ok": False, "error": str(exc)}
            self._transition(ONLINE_DEGRADED, f"storage unavailable: {exc}")
            return self.health()

        self.recovery = status.get("recovery", {})
        self.outbox_report = self.outbox.validate() if self.outbox else {}

        if not self.recovery.get("ok"):
            self._transition(
                SYNC_BLOCKED_LOCAL_CORRUPTION,
                "storage recovery failed; refusing to serve memory",
            )
        elif self.outbox_report and not self.outbox_report.get("ok"):
            self._transition(
                SYNC_BLOCKED_LOCAL_CORRUPTION,
                "outbox integrity failed; valid prefix preserved",
            )
        else:
            self._transition(AUTHENTICATING, "local identity verified")
            self._transition(ONLINE_READY, "recovery complete")
        if self.state == ONLINE_READY and self.core.root is not None:
            self.core.store.set_meta("service.last_boot_id", self.boot_id)
        self.last_health_at = now_iso()
        return self.health()

    @property
    def ready(self) -> bool:
        return self.state in READY_STATES and bool(self.recovery.get("ok", False))

    def require_ready(self) -> None:
        if not self.ready:
            raise NotReady(
                f"UAMI service is not ready (state {self.state}); recovery must "
                "complete before memory operations are served",
                state=self.state,
                recovery=self.recovery,
            )

    # --- write routing ----------------------------------------------------

    def queue_write(
        self,
        op_type: str,
        *,
        target_record_id: str | None = None,
        payload: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Persist a write locally when the canonical service is unreachable."""
        if self.outbox is None:
            raise NotReady("no local outbox is configured")
        result = self.outbox.enqueue(
            op_type,
            target_record_id=target_record_id,
            payload=payload,
            **kwargs,
        )
        return result

    def health(self) -> dict[str, Any]:
        outbox_stats = self.outbox.stats() if self.outbox else {}
        self.last_health_at = now_iso()
        return {
            "service": "uami",
            "state": self.state,
            "ready": self.ready,
            "boot_id": self.boot_id,
            "started_at": self.started_at,
            "state_since": self.state_since,
            "last_health_at": self.last_health_at,
            "recovery": self.recovery,
            "outbox": outbox_stats,
            "outbox_validation": self.outbox_report,
            "data_dir": str(self.core.root) if self.core.root else None,
            "history": self.history[-8:],
        }

    def stop(self) -> None:
        if self.outbox is not None:
            self.outbox.close()
        self.core.close()


def open_service(
    data_dir: str | Path | None = None,
    *,
    client_id: str | None = None,
    create: bool = True,
) -> MemoryService:
    core = MemoryCore.open(data_dir, create=create)
    outbox: Outbox | None = None
    root = core.root
    if root is not None:
        client = client_id or "local-agent"
        outbox = Outbox(root / "sync" / "outbox.db", client)
    service = MemoryService(core, outbox)
    service.start()
    return service


def host_health_path(root: Path) -> Path:
    return root / "diagnostics" / "host.json"


class HeartbeatHost:
    """Long-lived local supervisor for a boot-start task or service wrapper.

    In Phase 1.0 the MCP transport is stdio, so each client launches a
    short-lived server process against the shared WAL database. This host
    performs recovery once, records readiness, and keeps a heartbeat so
    operations can tell a running installation from an abandoned one. It
    never serves the MCP protocol itself; that changes only in an authorized
    remote phase.
    """

    def __init__(
        self,
        service: MemoryService,
        *,
        interval_seconds: float = 15.0,
        stop_file: Path | None = None,
    ) -> None:
        if service.core.root is None:
            raise ValueError("host requires a resolved data directory")
        self.service = service
        self.root = service.core.root
        self.health_path = host_health_path(self.root)
        self.interval_seconds = max(0.01, float(interval_seconds))
        self.stop_file = stop_file or (self.root / "diagnostics" / "host.stop")
        self.beats = 0

    def pulse(self) -> dict[str, Any]:
        health = self.service.health()
        payload = {
            **health,
            "pid": os.getpid(),
            "beat": self.beats,
            "heartbeat_at": now_iso(),
            "transport": "stdio-per-client",
            "host_mode": "supervisor",
        }
        self.health_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.health_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
        )
        os.replace(temporary, self.health_path)
        self.beats += 1
        return payload

    def run(self, *, max_beats: int | None = None) -> dict[str, Any]:
        last = self.pulse()
        while max_beats is None or self.beats < max_beats:
            if self.stop_file.exists():
                break
            time.sleep(self.interval_seconds)
            last = self.pulse()
        return last
