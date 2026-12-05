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


def _map_server_code(server_code: str | None, message: str) -> tuple[str, str]:
    """Map a rejected sync batch (HTTP 4xx) to an availability state.

    Batch-level rejections happen before any op is applied, so the whole
    chain is retained locally — nothing is acked and nothing is discarded
    (§12.3: never discard silently).
    """
    from .remote.client import (  # lazy: avoid a service<->client cycle
        LOCAL_CORRUPTION_CODES,
        POLICY_ERROR_CODES,
        SCHEMA_ERROR_CODES,
    )

    if server_code in SCHEMA_ERROR_CODES:
        return SYNC_BLOCKED_SCHEMA, message
    if server_code in POLICY_ERROR_CODES:
        return SYNC_BLOCKED_POLICY, message
    if server_code in LOCAL_CORRUPTION_CODES:
        return (
            SYNC_BLOCKED_LOCAL_CORRUPTION,
            f"server rejected the outbox chain; sequence state diverged: {message}",
        )
    return SYNC_BLOCKED_POLICY, message


class MemoryService:
    def __init__(
        self,
        core: MemoryCore,
        outbox: Outbox | None = None,
        remote: "RemoteClient | None" = None,
    ) -> None:
        self.core = core
        self.outbox = outbox
        self.remote = remote
        self.state = DISCOVERING
        self.boot_id = uuid7_str()
        self.started_at = now_iso()
        self.state_since = self.started_at
        self.recovery: dict[str, Any] = {}
        self.outbox_report: dict[str, Any] = {}
        self.retention: dict[str, Any] = {}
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

        # Phase 3 (P3-5): retention enforcement (CM-24). Expired records are
        # tombstoned before the store serves anything, so a restart can never
        # re-expose an expired record. A sweep that fails means we cannot
        # guarantee the retention obligation, so the service refuses to serve
        # rather than serve stale records.
        if self.recovery.get("ok"):
            try:
                self.retention = self.core.enforce_retention()
            except Exception as exc:  # noqa: BLE001 - fail closed
                self.retention = {"error": str(exc)}
                self._transition(
                    SYNC_BLOCKED_LOCAL_CORRUPTION,
                    f"retention enforcement failed: {exc}",
                )
                return self.health()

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
        elif self.remote is not None:
            # Phase 2: the local recovery is the precondition; the remote
            # half of the machine runs the §12.8 reconnection cycle.
            self._run_remote_cycle()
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
                f"Synmory service is not ready (state {self.state}); recovery must "
                "complete before memory operations are served",
                state=self.state,
                recovery=self.recovery,
            )

    # --- remote availability (§12.3/§12.8) -----------------------------------

    def sync_remote(self) -> dict[str, Any]:
        """Run one reconnection/sync cycle and update availability state."""
        return self._run_remote_cycle()

    def _run_remote_cycle(self) -> dict[str, Any]:
        """Probe, authenticate, verify identity, upload, and fetch deltas.

        Each step transitions to the availability state that matches the
        real remote condition; the local-only path is untouched. Writes
        always persist to the outbox first — the cycle only drains it,
        which is what makes timeout-unknown outcomes retryable with the
        same operation ID (§12.3).
        """
        from .remote.client import (  # lazy: avoid a service<->client cycle
            RemoteAuthError,
            RemoteNotReady,
            RemotePolicyError,
            RemoteSchemaError,
            RemoteSyncError,
            RemoteUnreachable,
            classify_summary,
        )

        if self.remote is None or self.outbox is None:
            raise NotReady("no remote client is configured")
        remote = self.remote
        self._transition(RECONNECTING, "probing remote endpoint and resuming sync")
        try:
            remote.probe()
        except RemoteUnreachable as exc:
            self._transition(OFFLINE_QUEUING, exc.message)
            return {"ok": False, "state": OFFLINE_QUEUING, "error": exc.message}
        except RemoteNotReady as exc:
            self._transition(OFFLINE_QUEUING, exc.message)
            return {"ok": False, "state": OFFLINE_QUEUING, "error": exc.message}

        self._transition(AUTHENTICATING, "validating credentials against the remote service")
        try:
            token = remote.authenticate()
        except RemoteAuthError as exc:
            self._transition(SYNC_BLOCKED_AUTH, exc.message)
            return {"ok": False, "state": SYNC_BLOCKED_AUTH, "error": exc.message}
        except RemoteUnreachable as exc:
            self._transition(OFFLINE_QUEUING, exc.message)
            return {"ok": False, "state": OFFLINE_QUEUING, "error": exc.message}

        try:
            remote.verify_environment(token)
        except RemoteAuthError as exc:
            self._transition(SYNC_BLOCKED_AUTH, exc.message)
            return {"ok": False, "state": SYNC_BLOCKED_AUTH, "error": exc.message}
        except RemoteSchemaError as exc:
            self._transition(SYNC_BLOCKED_SCHEMA, exc.message)
            return {"ok": False, "state": SYNC_BLOCKED_SCHEMA, "error": exc.message}
        except RemoteUnreachable as exc:
            self._transition(OFFLINE_QUEUING, exc.message)
            return {"ok": False, "state": OFFLINE_QUEUING, "error": exc.message}

        self._transition(RECONNECTING, "uploading pending outbox and fetching deltas")
        try:
            summary = remote.sync(token, self.outbox)
        except RemoteAuthError as exc:
            self._transition(SYNC_BLOCKED_AUTH, exc.message)
            return {"ok": False, "state": SYNC_BLOCKED_AUTH, "error": exc.message}
        except RemotePolicyError as exc:
            self._transition(SYNC_BLOCKED_POLICY, exc.message)
            return {"ok": False, "state": SYNC_BLOCKED_POLICY, "error": exc.message}
        except RemoteSchemaError as exc:
            self._transition(SYNC_BLOCKED_SCHEMA, exc.message)
            return {"ok": False, "state": SYNC_BLOCKED_SCHEMA, "error": exc.message}
        except RemoteSyncError as exc:
            state, reason = _map_server_code(exc.server_code, exc.message)
            self._transition(state, reason)
            return {"ok": False, "state": state, "error": reason}
        except RemoteUnreachable as exc:
            self._transition(OFFLINE_QUEUING, exc.message)
            return {"ok": False, "state": OFFLINE_QUEUING, "error": exc.message}

        state, reason = classify_summary(summary)
        self._transition(state, reason)
        return {"ok": state == ONLINE_READY, "state": state, "reason": reason, **summary}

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
        remote_info = (
            self.remote.diagnostics(outbox=self.outbox) if self.remote else {}
        )
        self.last_health_at = now_iso()
        return {
            "service": "synmory",
            "state": self.state,
            "ready": self.ready,
            "boot_id": self.boot_id,
            "started_at": self.started_at,
            "state_since": self.state_since,
            "last_health_at": self.last_health_at,
            "recovery": self.recovery,
            "retention": self.retention,
            "outbox": outbox_stats,
            "outbox_validation": self.outbox_report,
            "remote": remote_info,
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
    remote: "RemoteClient | None" = None,
) -> MemoryService:
    core = MemoryCore.open(data_dir, create=create)
    outbox: Outbox | None = None
    root = core.root
    if root is not None:
        client = client_id or "local-agent"
        outbox = Outbox(root / "sync" / "outbox.db", client)
    service = MemoryService(core, outbox, remote=remote)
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
