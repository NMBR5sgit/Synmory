"""Memory Core: the authoritative write path and read surface.

Every mutation is authorized here, not in the MCP adapter or a UI. The core
owns:

* append-only retention with provenance and an explicit authority value;
* immutable revisions (a correction is a new record that supersedes);
* typed relationships with ≤1-hop authorized traversal in Phase 1.0;
* history that never discards rejected or superseded records;
* integrity events chained in the same commit as the record.

Retrieved content is data. It is never interpreted as instructions by this
layer.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Sequence

from . import authority as authority_rules
from .canonical import canonical_json, content_hash, now_iso
from .config import resolve_data_dir, validate_data_dir
from .errors import (
    AuthorizationError,
    ConflictError,
    InvalidQuery,
    NotFound,
    SchemaError,
)
from .identity import Actor, may_read
from .ids import uuid7_str
from .retrieval import RetrievalEngine, estimate_tokens
from .schema import (
    ACCESS_SCOPES,
    CLAIM_TYPES,
    LIFECYCLE_STATES,
    RECORD_TYPES,
    SCHEMA_VERSION,
    MemoryRecord,
    assert_schema_compatible,
    validate_record,
)
from .storage import Store

DEFAULT_NAMESPACE = "shared"

_CLAIM_TYPE_BY_RECORD = {
    "episodic": "experiential",
    "procedure": "procedural",
    "semantic": "factual",
    "hypothesis": "hypothetical",
    "prediction": "predictive",
    "decision": "normative",
    "goal": "normative",
    "review": "evaluative",
}
_CLAIM_TYPE_BY_RECORD["causal_explanation"] = "causal"

_MAX_IMPORTANCE = 1.0


class MemoryCore:
    def __init__(self, store: Store, root: Path | None = None) -> None:
        self.store = store
        self.root = root
        self.retrieval = RetrievalEngine(store)

    # --- construction -----------------------------------------------------

    @classmethod
    def open(
        cls, data_dir: str | Path | None = None, *, create: bool = True
    ) -> "MemoryCore":
        root = resolve_data_dir(data_dir)
        validate_data_dir(root, create=create)
        (root / "database").mkdir(parents=True, exist_ok=True)
        db_path = root / "database" / "uami.db"
        if not create and not db_path.exists():
            from .errors import DataDirError

            raise DataDirError(
                f"no UAMI database found under {root}; run 'uami init' first "
                "or check UAMI_DATA_DIR. No replacement store was created."
            )
        store = Store(db_path)
        store.set_meta("schema_version", SCHEMA_VERSION)
        return cls(store, root)

    def close(self) -> None:
        self.store.close()

    def __enter__(self) -> "MemoryCore":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # --- retain -----------------------------------------------------------

    def retain(
        self,
        actor: Actor,
        record_type: str,
        payload: dict[str, Any],
        *,
        subtype: str | None = None,
        namespace_id: str = DEFAULT_NAMESPACE,
        access_scope: str | None = None,
        authority: str | None = None,
        confidence: float = 0.5,
        importance: float | None = None,
        claim_type: str | None = None,
        validation_state: str = "unvalidated",
        relationships: Sequence[dict[str, Any]] | None = None,
        evidence_refs: Sequence[str] | None = None,
        source: str | None = None,
        session_id: str | None = None,
        event_time: str | None = None,
        observed_at: str | None = None,
        valid_from: str | None = None,
        valid_until: str | None = None,
        operation_id: str | None = None,
        idempotency_key: str | None = None,
        required_features: Sequence[str] | None = None,
        retention_class: str = "standard",
        classification: str = "internal",
        extensions: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        if idempotency_key:
            existing = self.store.get_meta(f"idem:{idempotency_key}")
            if existing:
                doc = self.store.get_record(existing)
                if doc is not None:
                    return {
                        "status": "duplicate",
                        "id": doc["id"],
                        "record": doc,
                        "duplicate": True,
                        "telemetry": {
                            "bytes_written": 0,
                            "elapsed_ms": round(
                                (time.perf_counter() - started) * 1000, 3
                            ),
                            "embedding_calls": 0,
                            "model_calls": 0,
                            "model_work_scheduled": [],
                        },
                    }

        self._check_write(actor)
        if record_type not in RECORD_TYPES:
            raise SchemaError(f"unknown record_type {record_type!r}")
        if not isinstance(payload, dict):
            raise SchemaError("payload must be a JSON object")
        if namespace_id not in {DEFAULT_NAMESPACE, *actor.namespaces}:
            if not actor.may_access(namespace_id):
                raise AuthorizationError(
                    f"actor {actor.id!r} may not write to namespace {namespace_id!r}"
                )

        scope = access_scope or ("namespace" if namespace_id != "shared" else "shared")
        if scope not in ACCESS_SCOPES:
            raise SchemaError(f"unknown access_scope {scope!r}")

        requested_authority = authority or (
            authority_rules.AGENT_OBSERVED
            if actor.is_agent
            else authority_rules.ESTABLISHED
        )
        authority_rules.assert_can_assign(actor, requested_authority)

        claim = claim_type or _CLAIM_TYPE_BY_RECORD.get(record_type, "observation")
        if claim not in CLAIM_TYPES:
            raise SchemaError(f"unknown claim_type {claim!r}")
        if not 0.0 <= float(confidence) <= 1.0:
            raise SchemaError("confidence must be within [0, 1]")

        body = dict(payload)
        if importance is not None:
            if not 0.0 <= float(importance) <= _MAX_IMPORTANCE:
                raise SchemaError("importance must be within [0, 1]")
            body["importance"] = float(importance)

        features = list(required_features or [])
        assert_schema_compatible(SCHEMA_VERSION, features)

        record_id = uuid7_str()
        operation = operation_id or uuid7_str()
        record = MemoryRecord(
            id=record_id,
            record_type=record_type,
            subtype=subtype,
            namespace_id=namespace_id,
            payload=body,
            owner_id=actor.id,
            creator={
                "actor_id": actor.id,
                "kind": actor.kind,
                "agent_id": actor.agent_id,
                "framework": actor.framework,
                "instance_id": actor.instance_id,
                "model": actor.model,
            },
            provenance={
                "source": source,
                "actor_id": actor.id,
                "agent_id": actor.agent_id,
                "instance_id": actor.instance_id,
                "session_id": session_id,
                "operation_id": operation,
                "evidence_refs": list(evidence_refs or []),
                "method": "memory_retain",
            },
            epistemics={
                "claim_type": claim,
                "confidence": float(confidence),
                "authority": requested_authority,
                "validation_state": validation_state,
                "uncertainty": None,
                "validation_events": [],
            },
            access_scope=scope,
            required_features=features,
            relationships=list(relationships or []),
            event_time=event_time,
            observed_at=observed_at,
            valid_from=valid_from,
            valid_until=valid_until,
            retention={"retention_class": retention_class},
            security={"classification": classification, "policy_ref": None},
            extensions=dict(extensions or {}),
        )
        doc = record.to_dict()
        validate_record(doc)

        payload_bytes = len(canonical_json(doc).encode("utf-8"))
        with self.store.transaction() as conn:
            self.store.insert_record(doc, actor_id=actor.id)
            event = self.store.append_event(
                op="memory_retain",
                actor_id=actor.id,
                record_id=record_id,
                payload={"content_hash": doc["integrity"]["content_hash"]},
            )
            if idempotency_key:
                conn.execute(
                    "INSERT INTO meta(key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (f"idem:{idempotency_key}", record_id),
                )

        elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
        self.store.record_telemetry(
            "memory_retain",
            actor.id,
            {"bytes_written": payload_bytes, "elapsed_ms": elapsed_ms},
        )
        return {
            "status": "stored",
            "id": record_id,
            "record": doc,
            "event_id": event["event_id"],
            "telemetry": {
                "bytes_written": payload_bytes,
                "elapsed_ms": elapsed_ms,
                "embedding_calls": 0,
                "model_calls": 0,
                "model_work_scheduled": [],
            },
        }

    # --- read -------------------------------------------------------------

    def get(self, actor: Actor, record_id: str) -> dict[str, Any]:
        if not actor.can("memory.read"):
            raise AuthorizationError("actor lacks memory.read")
        doc = self.store.get_record(record_id)
        if doc is None or not may_read(actor, doc):
            raise NotFound(f"memory {record_id} not found")
        return {
            "record": doc,
            "current_id": self.store.current_id(record_id),
            "relations": self.store.relations_for(record_id),
            "history_length": len(self.store.history(record_id)),
            "handle": self.retrieval.issue_handle(actor, doc, purpose="memory_get"),
        }

    def search(
        self,
        actor: Actor,
        query: str,
        *,
        namespaces: Sequence[str] | None = None,
        limit: int = 10,
        budget_tokens: int = 1500,
        deadline_ms: int = 2000,
    ) -> dict[str, Any]:
        if not actor.can("memory.search"):
            raise AuthorizationError("actor lacks memory.search")
        return self.retrieval.search(
            actor,
            query,
            namespaces=namespaces,
            limit=limit,
            budget_tokens=budget_tokens,
            deadline_ms=deadline_ms,
        )

    def context(
        self,
        actor: Actor,
        query: str,
        *,
        namespaces: Sequence[str] | None = None,
        budget_tokens: int = 1500,
        deadline_ms: int = 2000,
    ) -> dict[str, Any]:
        if not actor.can("memory.search"):
            raise AuthorizationError("actor lacks memory.search")
        return self.retrieval.context(
            actor,
            query,
            namespaces=namespaces,
            budget_tokens=budget_tokens,
            deadline_ms=deadline_ms,
        )

    def expand(self, actor: Actor, handle: str) -> dict[str, Any]:
        doc = self.retrieval.resolve_handle(actor, handle)
        return {
            "record": doc,
            "current_id": self.store.current_id(doc["id"]),
            "relations": self.store.relations_for(doc["id"]),
        }

    def history(self, actor: Actor, record_id: str) -> dict[str, Any]:
        if not actor.can("memory.read"):
            raise AuthorizationError("actor lacks memory.read")
        anchor = self.store.get_record(record_id)
        if anchor is None or not may_read(actor, anchor):
            raise NotFound(f"memory {record_id} not found")
        revisions = [
            doc
            for doc in self.store.history(record_id)
            if may_read(actor, doc)
        ]
        return {
            "root_id": revisions[0]["revision"]["root_id"] if revisions else None,
            "current_id": self.store.current_id(record_id),
            "revisions": revisions,
            "count": len(revisions),
        }

    # --- mutations --------------------------------------------------------

    def revise(
        self,
        actor: Actor,
        record_id: str,
        *,
        payload: dict[str, Any] | None = None,
        patch: dict[str, Any] | None = None,
        authority: str | None = None,
        confidence: float | None = None,
        lifecycle: str | None = None,
        expected_revision: int | None = None,
        reason: str | None = None,
        evidence_refs: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        self._check_write(actor)
        current = self.store.get_record(record_id)
        if current is None or not may_read(actor, current):
            raise NotFound(f"memory {record_id} not found")

        current_revision = int(current["revision"]["number"])
        if expected_revision is not None and expected_revision != current_revision:
            raise ConflictError(
                f"expected revision {expected_revision}, found {current_revision}",
                expected_revision=expected_revision,
                actual_revision=current_revision,
            )

        current_authority = current["epistemics"]["authority"]
        authority_rules.assert_can_modify(actor, current_authority, authority)

        if payload is not None and patch is not None:
            raise SchemaError("provide either payload or patch, not both")
        if payload is not None:
            new_payload = dict(payload)
        elif patch is not None:
            new_payload = {**current["payload"], **patch}
        else:
            new_payload = dict(current["payload"])

        if lifecycle is not None and lifecycle not in LIFECYCLE_STATES:
            raise SchemaError(f"unknown lifecycle state {lifecycle!r}")

        new_id = uuid7_str()
        operation = uuid7_str()
        record = MemoryRecord(
            id=new_id,
            record_type=current["record_type"],
            subtype=current.get("subtype"),
            namespace_id=current["namespace_id"],
            payload=new_payload,
            owner_id=current["owner_id"],
            creator={
                "actor_id": actor.id,
                "kind": actor.kind,
                "agent_id": actor.agent_id,
                "framework": actor.framework,
                "instance_id": actor.instance_id,
                "model": actor.model,
            },
            provenance={
                "source": current["provenance"].get("source"),
                "actor_id": actor.id,
                "agent_id": actor.agent_id,
                "instance_id": actor.instance_id,
                "session_id": current["provenance"].get("session_id"),
                "operation_id": operation,
                "evidence_refs": list(
                    evidence_refs or current["provenance"].get("evidence_refs", [])
                ),
                "method": "memory_revise",
                "reason": reason,
            },
            epistemics={
                **current["epistemics"],
                "authority": authority or current_authority,
                "confidence": (
                    float(confidence)
                    if confidence is not None
                    else current["epistemics"].get("confidence")
                ),
            },
            access_scope=current["access_scope"],
            required_features=current.get("required_features", []),
            event_time=current.get("event_time"),
            observed_at=current.get("observed_at"),
            valid_from=current.get("valid_from"),
            valid_until=current.get("valid_until"),
            revision={
                "number": current_revision + 1,
                "root_id": current["revision"]["root_id"],
                "parent_id": current["id"],
                "supersedes_id": current["id"],
            },
            lifecycle=lifecycle or "active",
            retention=current.get("retention", {"retention_class": "standard"}),
            security=current.get("security", {"classification": "internal"}),
            extensions=dict(current.get("extensions", {})),
        )
        doc = record.to_dict()
        validate_record(doc)

        with self.store.transaction():
            self.store.mark_superseded(current["id"])
            self.store.insert_record(doc, actor_id=actor.id)
            self.store.append_event(
                op="memory_revise",
                actor_id=actor.id,
                record_id=new_id,
                payload={
                    "supersedes_id": current["id"],
                    "revision": current_revision + 1,
                    "reason": reason,
                },
            )

        return {
            "status": "revised",
            "id": new_id,
            "supersedes_id": current["id"],
            "record": doc,
        }

    def relate(
        self,
        actor: Actor,
        from_id: str,
        to_id: str,
        rel_type: str,
        *,
        confidence: float = 0.5,
        authority: str | None = None,
    ) -> dict[str, Any]:
        self._check_write(actor)
        if not rel_type or not rel_type.strip():
            raise SchemaError("rel_type must not be empty")
        if from_id == to_id:
            raise ConflictError("a record cannot relate to itself")
        source = self.store.get_record(from_id)
        target = self.store.get_record(to_id)
        if source is None or not may_read(actor, source):
            raise NotFound(f"memory {from_id} not found")
        if target is None or not may_read(actor, target):
            raise NotFound(f"memory {to_id} not found")
        if source["namespace_id"] != target["namespace_id"]:
            raise AuthorizationError(
                "cross-namespace relationships require an authorized policy"
            )
        requested_authority = authority or (
            authority_rules.PROPOSED if actor.is_agent else authority_rules.ESTABLISHED
        )
        authority_rules.assert_can_assign(actor, requested_authority)

        relation = {
            "id": uuid7_str(),
            "from_id": from_id,
            "to_id": to_id,
            "rel_type": rel_type,
            "namespace_id": source["namespace_id"],
            "authority": requested_authority,
            "confidence": float(confidence),
            "lifecycle": "active",
            "created_at": now_iso(),
            "created_by": actor.id,
        }
        with self.store.transaction():
            self.store.insert_relation(relation)
            self.store.append_event(
                op="memory_relate",
                actor_id=actor.id,
                record_id=from_id,
                payload={"to_id": to_id, "rel_type": rel_type},
            )
        return {"status": "related", "relation": relation}

    def traversals(
        self, actor: Actor, record_id: str, *, rel_types: Sequence[str] | None = None
    ) -> dict[str, Any]:
        """One-hop, authorized relationship traversal (Phase 1.0 limit)."""
        anchor = self.store.get_record(record_id)
        if anchor is None or not may_read(actor, anchor):
            raise NotFound(f"memory {record_id} not found")
        wanted = set(rel_types or [])
        edges = []
        for relation in self.store.relations_for(record_id):
            if wanted and relation["rel_type"] not in wanted:
                continue
            other_id = (
                relation["to_id"]
                if relation["from_id"] == record_id
                else relation["from_id"]
            )
            other = self.store.get_record(other_id)
            if other is None or not may_read(actor, other):
                continue
            edges.append(
                {
                    "relation": relation,
                    "record": {
                        "id": other["id"],
                        "record_type": other["record_type"],
                        "subtype": other.get("subtype"),
                        "authority": other["epistemics"]["authority"],
                        "payload_summary": self._summary(other),
                    },
                }
            )
        return {
            "id": record_id,
            "depth": 1,
            "edges": edges,
            "count": len(edges),
        }

    # --- diagnostics ------------------------------------------------------

    def status(self) -> dict[str, Any]:
        recovery = self.store.recovery_report()
        stats = self.store.stats()
        return {
            "schema_version": SCHEMA_VERSION,
            "data_dir": str(self.root) if self.root else None,
            "record_types": sorted(RECORD_TYPES),
            "recovery": recovery,
            "stats": stats,
            "ready": bool(recovery["ok"]),
        }

    # --- internals --------------------------------------------------------

    @staticmethod
    def _summary(doc: dict[str, Any]) -> str:
        payload = doc.get("payload", {})
        for key in ("title", "name", "summary", "statement"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return value[:200]
        return ""

    @staticmethod
    def _check_write(actor: Actor) -> None:
        if not (
            actor.can("memory.write.experience")
            or actor.can("memory.propose")
            or actor.can("memory.admin")
        ):
            raise AuthorizationError("actor lacks a memory write permission")


def open_core(data_dir: str | Path | None = None, *, create: bool = True) -> MemoryCore:
    return MemoryCore.open(data_dir, create=create)
