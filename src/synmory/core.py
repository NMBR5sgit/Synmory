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

import time
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from . import authority as authority_rules
from .canonical import canonical_json, content_hash, now_iso, parse_iso, sha256_hex
from .config import resolve_data_dir, validate_data_dir
from .derivation import (
    CONDITIONAL_DEPENDENCY_TYPES,
    DERIVED_FROM,
    REPRODUCIBILITY_VALUES,
    compute_source_fingerprint,
    find_cycle,
    record_inputs,
)
from .semantics import (
    CREATIVE_ALLOWED_AUTHORITIES,
    OUTCOME_VALUE,
    OUTCOME_VALUES,
    PROMOTED_AUTHORITIES,
    goal_status,
    is_goal_done,
    validate_generalization,
    validate_negative_state,
)
from .errors import (
    AuthorityError,
    AuthorizationError,
    ConflictError,
    InvalidQuery,
    NotFound,
    SchemaError,
    SynmoryError,
)
from .identity import Actor, may_read
from .ids import uuid7_str
from .payloads import COGNITIVE_RECORD_TYPES, validate_payload
from .retrieval import FEEDBACK_SIGNALS, RetrievalEngine
from .schema import (
    ACCESS_SCOPES,
    CLAIM_TYPES,
    LIFECYCLE_STATES,
    LIFECYCLE_TRANSITIONS,
    RETENTION_CLASSES,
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
    # Phase 3 (P3-1): the seven cognitive families.
    "self_model": "experiential",
    "reflective": "evaluative",
    "social": "factual",
    "environmental": "factual",
    "meta_memory": "evaluative",
    "negative": "experiential",
    "creative": "hypothetical",
}
_CLAIM_TYPE_BY_RECORD["causal_explanation"] = "causal"

_MAX_IMPORTANCE = 1.0


def _validate_retention(retention_class: str, expires_at: str | None) -> dict[str, Any]:
    """Phase 3 (P3-5): validate the retention class and expiry, return block.

    ``permanent`` and ``legal_hold`` never auto-expire, so an explicit
    ``expires_at`` on either is a contradiction. An ``expires_at`` must be a
    parseable RFC 3339 / ISO 8601 timestamp.
    """
    if retention_class not in RETENTION_CLASSES:
        raise SchemaError(
            f"unknown retention_class {retention_class!r}; expected one of "
            f"{list(RETENTION_CLASSES)}"
        )
    if expires_at is not None:
        try:
            datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise SchemaError(f"expires_at is not a valid timestamp: {expires_at!r}") from exc
        if retention_class in ("permanent", "legal_hold"):
            raise SchemaError(
                f"retention_class {retention_class!r} never auto-expires; "
                "expires_at must be null"
            )
    return {"retention_class": retention_class, "expires_at": expires_at}

# CM-19 validation state machine. Actions are reviewer verbs; states live in
# ``epistemics.validation_state``. A record can only move along the edges
# below, and every move is recorded in ``validation_events`` plus a
# ``memory_validate:<action>`` event.
_VALIDATION_TRANSITIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "unvalidated": (("review", "in_review"),),
    "in_review": (
        ("validate", "validated"),
        ("refute", "refuted"),
        ("drop", "unvalidated"),
    ),
    "validated": (("expire", "expired"),),
    "refuted": (("review", "in_review"),),
    "expired": (("review", "in_review"),),
}

# Phase 4 (P4-3, §11.1): entity resolution helpers. Entity resolution is
# distinct from record deduplication (CM-17 payload-hash capture dedupe):
# it links DIFFERENT records that refer to the same real-world entity.

_PROMOTED_AUTHORITIES = frozenset({"user_confirmed", "verified", "established"})


def _normalize_name(value: Any) -> str:
    """Casefold + collapse whitespace; the name identity used for matches."""
    import re

    return re.sub(r"\s+", " ", str(value or "").casefold()).strip()


def _entity_names(doc: dict[str, Any]) -> set[str]:
    """All normalized identity strings carried by an entity record."""
    payload = doc.get("payload") or {}
    names: set[str] = set()
    for key in ("name", "label"):
        normalized = _normalize_name(payload.get(key))
        if normalized:
            names.add(normalized)
    for key in ("aliases", "identifiers"):
        values = payload.get(key)
        if isinstance(values, list):
            for value in values:
                normalized = _normalize_name(value)
                if normalized:
                    names.add(normalized)
    return names


def _source_class(doc: dict[str, Any]) -> str:
    """The provenance source class of a record: its explicit source, else
    the capture method. Two records in different source classes cannot be
    auto-merged (§11.1)."""
    provenance = doc.get("provenance") or {}
    return str(provenance.get("source") or provenance.get("method") or "unknown")


# Phase 4 (P4-4, §11.2/§11.3): the consolidation engine.
#
# Deterministic candidate detection (observation consolidation, contradiction
# detection, temporal reconciliation, stale derived-view invalidation,
# mental-model refresh) feeds a prioritized job queue. The queue carries the
# worker discipline §11.2 mandates: leases, heartbeats, retries with
# exponential backoff, bounded concurrency, and dead-letter handling. The
# deterministic engine never invents derived content: where a correction
# needs new content it emits a review proposal instead, and where a source
# fingerprint proves the inputs unchanged it revalidates the stale record.

CONSOLIDATION_KINDS = (
    "observation_consolidation",
    "contradiction",
    "temporal_reconciliation",
    "stale_derived",
    "mental_model_refresh",
    # Phase 4 (P4-5, §11.4/§11.5): generalization pipeline and cross-agent
    # learning.
    "skill_extraction",
    "cross_agent_pattern",
    "generalization_candidate",
)

# §11.2 prioritization: expected utility, affected records, agents impacted,
# freshness risk, and compute cost, expressed as a deterministic base weight
# per kind. Freshness risk dominates: a stale derived view MUST NOT be
# presented as current (§11.3).
_CONSOLIDATION_BASE_PRIORITY = {
    "stale_derived": 5.0,
    "mental_model_refresh": 4.5,
    "contradiction": 4.0,
    "cross_agent_pattern": 3.5,
    "generalization_candidate": 3.0,
    "temporal_reconciliation": 3.0,
    "skill_extraction": 2.5,
    "observation_consolidation": 2.0,
}

_CONSOLIDATION_CONTENT_KEYS = (
    "text",
    "statement",
    "summary",
    "content",
    "belief",
    "name",
    "label",
    "title",
    "description",
    "note",
    "question",
)


def _consolidation_tokens(doc: dict[str, Any]) -> frozenset[str]:
    """Normalized content tokens for deterministic overlap detection."""
    import re

    payload = doc.get("payload") or {}
    bits: list[str] = []
    for key in _CONSOLIDATION_CONTENT_KEYS:
        value = payload.get(key)
        if isinstance(value, str):
            bits.append(value)
    steps = payload.get("steps")
    if isinstance(steps, list):
        for step in steps:
            if isinstance(step, dict):
                for value in step.values():
                    if isinstance(value, str):
                        bits.append(value)
    tokens: set[str] = set()
    for bit in bits:
        for tok in re.findall(r"[a-z0-9]+", bit.casefold()):
            if len(tok) >= 3:
                tokens.add(tok)
    return frozenset(tokens)


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    union = len(a | b)
    if not union:
        return 0.0
    return len(a & b) / union


def _jaccard_clusters(
    docs: Sequence[dict[str, Any]], *, threshold: float = 0.5
) -> list[list[dict[str, Any]]]:
    """Union-find clusters of docs whose content overlap is >= threshold.

    Clustering is namespace-scoped (same rule as observation
    consolidation): records in different namespaces never merge into one
    cluster, so every candidate's namespace_id stays unambiguous. Returns
    clusters of size >= 1 sorted by smallest member id.
    """
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        root = x
        while parent.get(root, root) != root:
            root = parent.get(root, root)
        while parent.get(x, x) != x:
            parent[x], x = root, parent.get(x, x)
        return root

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for i in range(len(docs)):
        for j in range(i + 1, len(docs)):
            a, b = docs[i], docs[j]
            if a["namespace_id"] != b["namespace_id"]:
                continue
            if _jaccard(_consolidation_tokens(a), _consolidation_tokens(b)) >= threshold:
                union(a["id"], b["id"])
    clusters: dict[str, list[dict[str, Any]]] = {}
    for d in docs:
        clusters.setdefault(find(d["id"]), []).append(d)
    return sorted(clusters.values(), key=lambda m: min(x["id"] for x in m))


def _agent_id_of(doc: dict[str, Any]) -> str:
    """The logical agent that produced a record (§8.1: agent identity is
    separate from runtime instance; provenance is the audit surface)."""
    provenance = doc.get("provenance") or {}
    return (
        provenance.get("agent_id")
        or (doc.get("creator") or {}).get("agent_id")
        or "unknown"
    )


def _reflect_statement(doc: dict[str, Any]) -> str:
    """The verbatim content statement of a record: the first non-empty
    content field in a fixed order. Deterministic — reflect never
    paraphrases, so the statement is always exact source text."""
    payload = doc.get("payload") or {}
    for key in (
        "text",
        "statement",
        "summary",
        "prediction",
        "lesson",
        "title",
        "name",
        "content",
        "description",
        "model",
    ):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _candidate_key(kind: str, refs: Sequence[str]) -> str:
    """Stable dedupe identity for one consolidation candidate."""
    return sha256_hex(canonical_json({"kind": kind, "refs": sorted(set(refs))}))


def _shift_iso(ts: str, seconds: int) -> str:
    """Add seconds to an RFC 3339 timestamp (keeps millisecond 'Z' form)."""
    from datetime import timedelta

    return (
        parse_iso(ts) + timedelta(seconds=seconds)
    ).isoformat(timespec="milliseconds").replace("+00:00", "Z")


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
        db_path = root / "database" / "synmory.db"
        if not create and not db_path.exists():
            from .errors import DataDirError

            raise DataDirError(
                f"no Synmory database found under {root}; run 'synmory init' first "
                "or check SYNMORY_DATA_DIR. No replacement store was created."
            )
        # Only now may the layout be created: a failed open must leave the
        # filesystem untouched (restore/import target checks rely on it).
        (root / "database").mkdir(parents=True, exist_ok=True)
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
        expires_at: str | None = None,
        classification: str = "internal",
        extensions: dict[str, Any] | None = None,
        derivation: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        if idempotency_key:
            existing = self.store.get_meta(f"idem:{idempotency_key}")
            if existing:
                # Resolve to the current revision: the key was registered at
                # first store time, and the record may have been revised since.
                current_id = self.store.current_id(existing) or existing
                doc = self.store.get_record(current_id)
                if doc is not None:
                    return {
                        "status": "duplicate",
                        "id": current_id,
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
        validate_payload(record_type, subtype, payload)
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

        # Phase 3 (P3-4, §11.7/§11.8): semantic authority rules.
        if (
            record_type == "creative"
            and requested_authority not in CREATIVE_ALLOWED_AUTHORITIES
        ):
            raise AuthorityError(
                "creative/associative records carry hypothetical authority "
                f"only until validated; use one of {sorted(CREATIVE_ALLOWED_AUTHORITIES)}"
            )
        if (
            record_type == "hypothesis"
            and requested_authority in PROMOTED_AUTHORITIES
            and not (payload.get("evaluation") or evidence_refs)
        ):
            raise AuthorityError(
                "a prediction cannot be promoted to fact without validation "
                "evidence (evaluation result or evidence_refs)"
            )

        claim = claim_type or _CLAIM_TYPE_BY_RECORD.get(record_type, "observation")
        if claim not in CLAIM_TYPES:
            raise SchemaError(f"unknown claim_type {claim!r}")
        if not 0.0 <= float(confidence) <= 1.0:
            raise SchemaError("confidence must be within [0, 1]")

        # Phase 3 (P3-5): retention class and expiry semantics.
        retention = _validate_retention(retention_class, expires_at)

        body = dict(payload)
        if importance is not None:
            if not 0.0 <= float(importance) <= _MAX_IMPORTANCE:
                raise SchemaError("importance must be within [0, 1]")
            body["importance"] = float(importance)

        # Phase 3 (P3-4, §11.6): negative-knowledge state completeness.
        if record_type == "negative":
            validate_negative_state(body, evidence_refs=evidence_refs)

        # Phase 3 (P3-6, §11.4): non-linear evidence progression — advancing
        # the generalization ladder requires a validation method fit to the
        # claim type.
        validate_generalization(
            None,
            body,
            requested_authority=requested_authority,
            evidence_refs=evidence_refs,
        )

        features = list(required_features or [])
        # Phase 3 (P3-1): records of the seven cognitive record types declare
        # the capability so older consumers quarantine them with a structured
        # compatibility error instead of misinterpreting them.
        if record_type in COGNITIVE_RECORD_TYPES and (
            "synmory.cognitive.families" not in features
        ):
            features.append("synmory.cognitive.families")

        # Phase 3 (P3-3, §11.3): a record carrying a derivation block is a
        # derived record — provenance rules apply: a reproducibility value,
        # at least one cited input, a traceable path to canonical evidence,
        # and an acyclic derivation DAG.
        derivation_block: dict[str, Any] | None = None
        derived_inputs: list[str] = []
        if derivation is not None:
            if not isinstance(derivation, dict):
                raise SchemaError("derivation must be a JSON object")
            derivation_block = dict(derivation)
            reproducibility = derivation_block.get("reproducibility")
            if reproducibility not in REPRODUCIBILITY_VALUES:
                raise SchemaError(
                    "derivation.reproducibility must be one of "
                    f"{list(REPRODUCIBILITY_VALUES)}"
                )
            derived_inputs = [
                str(ref) for ref in (derivation_block.get("input_refs") or [])
            ]
            for rel in relationships or []:
                if rel.get("rel_type") == DERIVED_FROM and rel.get("target_id"):
                    derived_inputs.append(str(rel["target_id"]))
            if not derived_inputs and reproducibility != "lost":
                raise SchemaError(
                    "a derived record must cite at least one input "
                    "reference (derivation.input_refs or a derived_from "
                    "relationship)"
                )
            if reproducibility == "lost":
                derivation_block["rederivation_required"] = True
            if "synmory.derivation.immutable" not in features:
                features.append("synmory.derivation.immutable")
            derivation_block["source_fingerprint"] = self._compute_fingerprint(
                derived_inputs
            )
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
            derivation=derivation_block,
            retention=retention,
            security={"classification": classification, "policy_ref": None},
            extensions=dict(extensions or {}),
        )
        doc = record.to_dict()
        validate_record(doc)

        if derivation_block is not None:
            # "lost" means required inputs are unavailable (§11.3): the
            # record is flagged rederivation_required instead of asserting a
            # path that cannot exist.
            if derivation_block.get("reproducibility") != "lost":
                self._assert_canonical_path(derived_inputs)
            adjacency = self._derivation_adjacency(include_doc=doc)
            cycle = find_cycle(adjacency)
            if cycle:
                raise ConflictError(
                    "derivation dependency cycle: " + " -> ".join(cycle),
                    cycle=cycle,
                )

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
        stakes: str = "standard",
        filters: dict[str, Any] | None = None,
        as_of: str | None = None,
        rerank: bool = False,
        exclude_ids: Sequence[str] | None = None,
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
            stakes=stakes,
            filters=filters,
            as_of=as_of,
            rerank=rerank,
            exclude_ids=exclude_ids,
        )

    def context(
        self,
        actor: Actor,
        query: str,
        *,
        namespaces: Sequence[str] | None = None,
        budget_tokens: int = 1500,
        deadline_ms: int = 2000,
        stakes: str = "standard",
        filters: dict[str, Any] | None = None,
        as_of: str | None = None,
        rerank: bool = False,
        exclude_ids: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        if not actor.can("memory.search"):
            raise AuthorizationError("actor lacks memory.search")
        return self.retrieval.context(
            actor,
            query,
            namespaces=namespaces,
            budget_tokens=budget_tokens,
            deadline_ms=deadline_ms,
            stakes=stakes,
            filters=filters,
            as_of=as_of,
            rerank=rerank,
            exclude_ids=exclude_ids,
        )

    def synthesize_view(
        self,
        actor: Actor,
        question: str,
        summary: str,
        inputs: Sequence[str],
        *,
        namespace_id: str = "shared",
        scope: str | None = None,
        model: str | None = None,
        pipeline_version: str = "mental-model/1",
        authority: str | None = None,
        confidence: float = 0.5,
        event_time: str | None = None,
        observed_at: str | None = None,
    ) -> dict[str, Any]:
        """§11.10: precompute a scoped synthesis (mental model / materialized
        view) over cited evidence.

        A synthesized view is a derived cache, never a canonical fact: it
        carries the full derivation contract (input citations, canonical
        path, acyclic DAG, source revision fingerprint) and is marked stale
        transitively when any source is revised or deleted. The view may
        not cite itself, a prior revision of itself, or a descendant in
        its own dependency chain — those form derivation cycles and are
        rejected.
        """
        payload: dict[str, Any] = {"question": question, "summary": summary}
        if scope is not None:
            payload["scope"] = scope
        if model is not None:
            payload["model"] = model
        return self.retain(
            actor,
            "mental_model",
            payload,
            namespace_id=namespace_id,
            derivation={
                "reproducibility": "best_effort",
                "input_refs": [str(ref) for ref in inputs],
                "pipeline_version": pipeline_version,
            },
            authority=authority,
            confidence=confidence,
            event_time=event_time,
            observed_at=observed_at,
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

    def retrieval_feedback(
        self,
        actor: Actor,
        record_id: str,
        signal: str,
        *,
        detail: str | None = None,
    ) -> dict[str, Any]:
        """P4-2 (§10.4): record a retrieval feedback signal.

        Signals: used/not_used, relevant/irrelevant, helped/prevented_error,
        outcome_success/outcome_failure, correction, explicit. Feedback is an
        append-only audit ledger: it NEVER elevates truth or popularity — no
        code path reads feedback back into authority, confidence, lifecycle,
        or any ranking score.
        """
        if signal not in FEEDBACK_SIGNALS:
            raise InvalidQuery(
                f"signal must be one of {sorted(FEEDBACK_SIGNALS)}"
            )
        doc = self.store.get_record(record_id)
        if doc is None or not may_read(actor, doc):
            raise NotFound(f"memory {record_id} not found")
        feedback_id = uuid7_str()
        ts = now_iso()
        self.store.insert_feedback(
            {
                "feedback_id": feedback_id,
                "record_id": record_id,
                "actor_id": actor.id,
                "signal": signal,
                "detail": detail,
                "created_at": ts,
            }
        )
        event = self.store.append_event(
            op="retrieval_feedback",
            actor_id=actor.id,
            record_id=record_id,
            payload={"feedback_id": feedback_id, "signal": signal},
        )
        return {
            "status": "recorded",
            "feedback_id": feedback_id,
            "record_id": record_id,
            "signal": signal,
            "detail": detail,
            "created_at": ts,
            "event_id": event["event_id"],
        }

    # --- entity resolution (P4-3, §11.1) ----------------------------------
    #
    # Automatic merges are restricted to candidates within the same namespace,
    # source class, and authority tier. Anything crossing an agent, namespace,
    # scope, or authority boundary becomes a `merge_proposal` review record
    # and is never applied automatically.

    def _visible_entity(self, actor: Actor, record_id: str) -> dict[str, Any]:
        doc = self.store.get_record(record_id)
        if doc is None or not may_read(actor, doc):
            raise NotFound(f"memory {record_id} not found")
        if doc["record_type"] != "entity":
            raise SchemaError(
                f"memory {record_id} is a {doc['record_type']}, not an entity"
            )
        return doc

    def entity_candidates(
        self, actor: Actor, entity_id: str, *, limit: int = 50
    ) -> dict[str, Any]:
        """Deterministic entity-resolution candidates for one entity.

        A candidate is a live entity record in the SAME namespace whose
        normalized name/alias/identifier set intersects the target's. This is
        resolution of identity, not record dedupe: distinct records that
        refer to the same real-world thing.
        """
        if not actor.can("memory.read"):
            raise AuthorizationError("actor lacks memory.read")
        doc = self._visible_entity(actor, entity_id)
        target_names = _entity_names(doc)
        candidates: list[dict[str, Any]] = []
        for other in self.store.entity_records(namespace_id=doc["namespace_id"]):
            if other["id"] == doc["id"]:
                continue
            matched = sorted(target_names & _entity_names(other))
            if not matched:
                continue
            candidates.append(
                {
                    "id": other["id"],
                    "name": (other.get("payload") or {}).get("name"),
                    "matched_names": matched,
                    "authority": (other.get("epistemics") or {}).get("authority"),
                    "source_class": _source_class(other),
                    "access_scope": other.get("access_scope"),
                    "already_merged": self.store.find_same_as(
                        doc["id"], other["id"]
                    )
                    is not None,
                }
            )
        # Deterministic ordering: most identity overlap first, then id.
        candidates.sort(key=lambda c: (-len(c["matched_names"]), c["id"]))
        return {
            "status": "ok",
            "entity_id": doc["id"],
            "namespace_id": doc["namespace_id"],
            "name": (doc.get("payload") or {}).get("name"),
            "authority": (doc.get("epistemics") or {}).get("authority"),
            "source_class": _source_class(doc),
            "access_scope": doc.get("access_scope"),
            "candidates": candidates[:limit],
        }

    def resolve_entities(
        self,
        actor: Actor,
        entity_a: str,
        entity_b: str,
        *,
        evidence_refs: Sequence[str] | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Resolve two entity records to one identity (§11.1).

        Same-boundary candidates (same namespace + source class + authority
        tier + access scope, with an overlapping normalized name) are merged
        automatically with a ``same_as`` relation. Any cross-boundary pair
        produces a ``merge_proposal`` review record instead — never an
        automatic merge — and is quarantined when it looks adversarial
        (authority tiers differ while one side carries a promoted authority,
        or a non-human requester crosses a namespace boundary).
        """
        self._check_write(actor)
        if entity_a == entity_b:
            raise SchemaError("an entity cannot resolve against itself")
        doc_a = self._visible_entity(actor, entity_a)
        doc_b = self._visible_entity(actor, entity_b)

        existing = self.store.find_same_as(entity_a, entity_b)
        if existing is not None:
            return {
                "status": "already_merged",
                "entity_a": entity_a,
                "entity_b": entity_b,
                "relation": existing,
            }

        matched = sorted(_entity_names(doc_a) & _entity_names(doc_b))
        boundary = {
            "namespace": doc_a["namespace_id"] == doc_b["namespace_id"],
            "source_class": _source_class(doc_a) == _source_class(doc_b),
            "authority": (doc_a.get("epistemics") or {}).get("authority")
            == (doc_b.get("epistemics") or {}).get("authority"),
            "scope": doc_a.get("access_scope") == doc_b.get("access_scope"),
        }
        same_boundary = all(boundary.values())

        if same_boundary and matched:
            # Deterministic edge direction: lower id -> higher id.
            source, target = sorted((entity_a, entity_b))
            relation = self.relate(
                actor, source, target, "same_as", confidence=0.9
            )["relation"]
            return {
                "status": "merged",
                "entity_a": entity_a,
                "entity_b": entity_b,
                "matched_names": matched,
                "boundary": boundary,
                "relation": relation,
            }

        authority_a = (doc_a.get("epistemics") or {}).get("authority")
        authority_b = (doc_b.get("epistemics") or {}).get("authority")
        quarantined = (
            boundary["authority"] is False
            and (authority_a in _PROMOTED_AUTHORITIES or authority_b in _PROMOTED_AUTHORITIES)
        ) or (boundary["namespace"] is False and not actor.is_human)
        text = reason or (
            "Entity merge proposal between two records with overlapping "
            "identities" if matched else "Entity merge proposal requested"
        )
        proposal = self.retain(
            actor,
            "review",
            {
                "text": text,
                "summary": text,
                "resolution": (
                    "approve: create a same_as relation between the two "
                    "entities; reject: keep them distinct"
                ),
                "entity_a": entity_a,
                "entity_b": entity_b,
                "name_a": (doc_a.get("payload") or {}).get("name"),
                "name_b": (doc_b.get("payload") or {}).get("name"),
                "matched_names": matched,
                "boundaries": boundary,
                "quarantined": quarantined,
                "requesting_actor": actor.id,
                "requesting_kind": actor.kind,
            },
            subtype="merge_proposal",
            namespace_id=doc_a["namespace_id"],
            evidence_refs=list(evidence_refs or []),
            required_features=["synmory.entity.merge_proposal"],
        )
        return {
            "status": "proposal_created",
            "proposal_id": proposal["id"],
            "entity_a": entity_a,
            "entity_b": entity_b,
            "matched_names": matched,
            "boundaries": boundary,
            "quarantined": quarantined,
        }

    def resolve_merge_proposal(
        self,
        actor: Actor,
        proposal_id: str,
        decision: str,
        *,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Decide a merge proposal. Approve applies the merge as a ``same_as``
        relation (same namespace required); reject keeps the entities
        distinct. Decisions are recorded as a new proposal revision, so both
        approved and rejected proposals remain auditable.
        """
        if decision not in ("approve", "reject"):
            raise InvalidQuery("decision must be 'approve' or 'reject'")
        if not actor.can("memory.admin"):
            raise AuthorizationError("actor lacks memory.admin")
        # Resolve to the CURRENT revision: a proposal may have been revised
        # (e.g. a prior decision attempt) without the caller knowing.
        current_id = self.store.current_id(proposal_id)
        if current_id is None:
            raise NotFound(f"memory {proposal_id} not found")
        proposal = self.store.get_record(current_id)
        if (
            proposal is None
            or proposal["record_type"] != "review"
            or proposal.get("subtype") != "merge_proposal"
            or not may_read(actor, proposal)
        ):
            raise NotFound(f"memory {proposal_id} not found")
        if proposal["payload"].get("verdict"):
            raise ConflictError("merge proposal already decided")
        payload = proposal["payload"]
        entity_a = str(payload.get("entity_a"))
        entity_b = str(payload.get("entity_b"))
        quarantined = bool(payload.get("quarantined"))
        if quarantined and not actor.is_human:
            raise AuthorizationError(
                "a quarantined merge proposal can only be decided by a human"
            )
        if decision == "reject":
            resolved = self.revise(
                actor,
                current_id,
                patch={"verdict": "reject", "resolution": reason or "rejected"},
                reason=reason or "merge proposal rejected",
                expected_revision=int(proposal["revision"]["number"]),
            )
            return {
                "status": "rejected",
                "proposal_id": proposal_id,
                "decision": "reject",
                "revision": resolved["id"],
            }
        # Approve: create the same_as relation, then record the verdict.
        doc_a = self.store.get_record(entity_a)
        doc_b = self.store.get_record(entity_b)
        if (
            doc_a is None
            or doc_b is None
            or doc_a["namespace_id"] != doc_b["namespace_id"]
        ):
            raise AuthorizationError(
                "a cross-namespace merge cannot be applied as a relation; "
                "the proposal stays open for audit"
            )
        source, target = sorted((entity_a, entity_b))
        relation = self.relate(
            actor, source, target, "same_as", confidence=0.9
        )["relation"]
        resolved = self.revise(
            actor,
            current_id,
            patch={
                "verdict": "approve",
                "resolution": f"same_as {source} -> {target}",
            },
            reason=reason or "merge proposal approved",
            expected_revision=int(proposal["revision"]["number"]),
        )
        return {
            "status": "approved",
            "proposal_id": proposal_id,
            "decision": "approve",
            "relation": relation,
            "revision": resolved["id"],
        }

    # --- P4-4: consolidation engine (§11.2/§11.3) --------------------------

    def consolidation_candidates(
        self, actor: Actor, *, limit: int = 50
    ) -> dict[str, Any]:
        """Deterministic consolidation candidates (§11.1/§11.3).

        Scans the visible store for stale derived views needing review or
        re-derivation, stale mental models needing refresh, contradiction
        pairs, temporal refinement pairs, and near-duplicate observation
        clusters. Pure: writes nothing. Each candidate carries a deterministic
        ``candidate_id`` so enqueuing is idempotent.
        """
        if not actor.can("memory.read"):
            raise AuthorizationError("actor lacks memory.read")
        docs = [d for d in self.store.iter_live_docs() if may_read(actor, d)]
        by_id = {d["id"]: d for d in docs}

        candidates: list[dict[str, Any]] = []
        seen_keys: set[str] = set()

        def add(kind: str, refs: Sequence[str], detail: dict[str, Any]) -> None:
            key = _candidate_key(kind, refs)
            if key in seen_keys:
                return
            seen_keys.add(key)
            first = by_id[refs[0]]
            candidates.append(
                {
                    "candidate_id": key,
                    "kind": kind,
                    "refs": sorted(set(refs)),
                    "namespace_id": first["namespace_id"],
                    "detail": detail,
                }
            )

        # 1. stale derived views → review / re-derivation queue (§11.3)
        for doc in docs:
            if doc["lifecycle"] == "stale" and doc.get("derivation") is not None:
                add(
                    "stale_derived",
                    [doc["id"]],
                    {
                        "record_type": doc["record_type"],
                        "pipeline_version": (doc.get("derivation") or {}).get(
                            "pipeline_version"
                        ),
                        "source_fingerprint": (doc.get("derivation") or {}).get(
                            "source_fingerprint"
                        ),
                    },
                )

        # 2. mental-model refresh (stale mental models, own kind)
        for doc in docs:
            if (
                doc["record_type"] == "mental_model"
                and doc.get("derivation") is not None
                and doc["lifecycle"] == "stale"
            ):
                add(
                    "mental_model_refresh",
                    [doc["id"]],
                    {
                        "pipeline_version": (doc.get("derivation") or {}).get(
                            "pipeline_version"
                        ),
                        "source_fingerprint": (doc.get("derivation") or {}).get(
                            "source_fingerprint"
                        ),
                    },
                )

        # 3. contradiction detection
        for row in self.store.iter_relation_rows():
            if row["rel_type"] not in ("contradicts", "refutes"):
                continue
            a, b = by_id.get(row["from_id"]), by_id.get(row["to_id"])
            if a is not None and b is not None:
                add(
                    "contradiction",
                    [a["id"], b["id"]],
                    {"rel_type": row["rel_type"], "basis": "explicit_relation"},
                )
        anchors: dict[str, list[dict[str, Any]]] = {}
        for doc in docs:
            payload = doc.get("payload") or {}
            for key in ("name", "label", "title"):
                anchor = _normalize_name(payload.get(key))
                if anchor:
                    anchors.setdefault(anchor, []).append(doc)
                    break
        for anchor, group in sorted(anchors.items()):
            refuted = [
                d
                for d in group
                if (d.get("epistemics") or {}).get("validation_state")
                in ("refuted", "expired")
            ]
            others = [d for d in group if d not in refuted]
            for r in refuted:
                for o in others:
                    if r["namespace_id"] == o["namespace_id"]:
                        add(
                            "contradiction",
                            [r["id"], o["id"]],
                            {
                                "subject": anchor,
                                "basis": "validation_conflict",
                                "refuted": r["id"],
                                "challenger": o["id"],
                            },
                        )

        # 4. temporal reconciliation: a later observation sharing subject
        #    tokens with an earlier one refines it (§11.3: new evidence
        #    refines; it does not erase its history).
        token_groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for doc in docs:
            if not doc.get("event_time"):
                continue
            for tok in sorted(_consolidation_tokens(doc)):
                token_groups.setdefault(
                    (doc["namespace_id"], tok), []
                ).append(doc)
        for (_ns, _tok), group in sorted(token_groups.items()):
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    older, newer = sorted(
                        (group[i], group[j]), key=lambda d: d["event_time"]
                    )
                    if newer["event_time"] == older["event_time"]:
                        continue
                    older_tokens = _consolidation_tokens(older)
                    newer_tokens = _consolidation_tokens(newer)
                    shared = older_tokens & newer_tokens
                    if (
                        len(shared) >= 2
                        and _jaccard(older_tokens, newer_tokens) >= 0.34
                    ):
                        add(
                            "temporal_reconciliation",
                            [older["id"], newer["id"]],
                            {
                                "older": older["id"],
                                "newer": newer["id"],
                                "shared_tokens": sorted(shared)[:8],
                                "basis": "later_observation",
                            },
                        )

        # 5. observation consolidation clusters (near-duplicate observations)
        obs = [
            d
            for d in docs
            if d["record_type"] == "observation" and d["lifecycle"] == "active"
        ]
        parent: dict[str, str] = {}

        def find(x: str) -> str:
            root = x
            while parent.get(root, root) != root:
                root = parent.get(root, root)
            while parent.get(x, x) != x:
                parent[x], x = root, parent.get(x, x)
            return root

        def union(a: str, b: str) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[ra] = rb

        for i in range(len(obs)):
            for j in range(i + 1, len(obs)):
                a, b = obs[i], obs[j]
                if a["namespace_id"] != b["namespace_id"]:
                    continue
                if (
                    _jaccard(_consolidation_tokens(a), _consolidation_tokens(b))
                    >= 0.5
                ):
                    union(a["id"], b["id"])
        clusters: dict[str, list[dict[str, Any]]] = {}
        for d in obs:
            clusters.setdefault(find(d["id"]), []).append(d)
        for members in sorted(
            clusters.values(), key=lambda m: min(x["id"] for x in m)
        ):
            if len(members) >= 2:
                add(
                    "observation_consolidation",
                    [d["id"] for d in members],
                    {
                        "record_type": "observation",
                        "basis": "content_overlap",
                        "member_count": len(members),
                    },
                )

        # 6. skill extraction (§11.4): repeated episodes with shared content.
        episodic = [
            d
            for d in docs
            if d["record_type"] == "episodic"
            and d["lifecycle"] == "active"
            and d.get("event_time")
        ]
        for members in _jaccard_clusters(episodic):
            if len(members) >= 2 and len(
                {m["event_time"] for m in members}
            ) >= 2:
                add(
                    "skill_extraction",
                    [d["id"] for d in members],
                    {
                        "record_type": "episodic",
                        "basis": "repeated_episodes",
                        "member_count": len(members),
                        "procedure_followed_present": any(
                            (m.get("payload") or {}).get("procedure_followed")
                            for m in members
                        ),
                    },
                )

        # 7. cross-agent pattern discovery (§11.5): the same problem seen by
        #    multiple agents, with an independence assessment per pair.
        linked_pairs = self._relation_link_pairs()
        pattern_docs = [
            d
            for d in docs
            if d["record_type"] in (
                "episodic",
                "observation",
                "semantic",
                "negative",
            )
            and d["lifecycle"] == "active"
        ]
        for members in _jaccard_clusters(pattern_docs):
            if len(members) < 2:
                continue
            agents = sorted({_agent_id_of(m) for m in members})
            if len(agents) < 2:
                continue
            pairs: list[dict[str, Any]] = []
            any_independent = False
            for i in range(len(agents)):
                for j in range(i + 1, len(agents)):
                    docs_a = [m for m in members if _agent_id_of(m) == agents[i]]
                    docs_b = [m for m in members if _agent_id_of(m) == agents[j]]
                    pair_independent = any(
                        self._agents_independent(
                            a, b, linked_pairs=linked_pairs
                        )
                        for a in docs_a
                        for b in docs_b
                    )
                    any_independent = any_independent or pair_independent
                    pairs.append(
                        {
                            "agent_a": agents[i],
                            "agent_b": agents[j],
                            "independent": pair_independent,
                        }
                    )
            add(
                "cross_agent_pattern",
                [d["id"] for d in members],
                {
                    "basis": "multi_agent_overlap",
                    "agents": agents,
                    "agent_pairs": pairs,
                    "any_independent_pair": any_independent,
                },
            )

        # 8. generalization candidates (§11.4): repeated evidence at the same
        #    declared stage, or a single promoted-authority record.
        staged = [
            d
            for d in docs
            if (d.get("payload") or {}).get("generalization_stage")
            and d["lifecycle"] == "active"
        ]
        clustered_ids: set[str] = set()
        by_stage: dict[str, list[dict[str, Any]]] = {}
        for d in staged:
            by_stage.setdefault(
                str(d["payload"]["generalization_stage"]), []
            ).append(d)
        for stage, group in sorted(by_stage.items()):
            for members in _jaccard_clusters(group):
                if len(members) < 2:
                    continue
                distinct_times = {
                    m.get("event_time") for m in members if m.get("event_time")
                }
                distinct_agents = {_agent_id_of(m) for m in members}
                if len(distinct_times) >= 2 or len(distinct_agents) >= 2:
                    clustered_ids.update(m["id"] for m in members)
                    add(
                        "generalization_candidate",
                        [d["id"] for d in members],
                        {
                            "stage": stage,
                            "basis": "repeated_evidence",
                            "member_count": len(members),
                        },
                    )
        for doc in staged:
            if doc["id"] in clustered_ids:
                continue
            stage = str(doc["payload"]["generalization_stage"])
            authority = (doc.get("epistemics") or {}).get("authority")
            if (
                authority in PROMOTED_AUTHORITIES
                and stage in ("observation", "candidate_pattern", "hypothesis")
            ):
                add(
                    "generalization_candidate",
                    [doc["id"]],
                    {
                        "stage": stage,
                        "basis": "authoritative_source",
                        "authority": authority,
                    },
                )

        candidates.sort(key=lambda c: (c["kind"], c["candidate_id"]))
        return {
            "status": "ok",
            "generated_at": now_iso(),
            "candidates": candidates[:limit],
            "counts": {
                kind: sum(1 for c in candidates if c["kind"] == kind)
                for kind in CONSOLIDATION_KINDS
            },
        }

    def enqueue_consolidation(
        self,
        actor: Actor,
        kind: str,
        refs: Sequence[str],
        *,
        reason: str | None = None,
        priority: float | None = None,
        namespace_id: str | None = None,
        max_attempts: int = 3,
    ) -> dict[str, Any]:
        """Queue one consolidation job. Idempotent per candidate key: a
        candidate already in the queue returns its existing job.

        Refs are visibility-checked: a hidden record raises NotFound instead
        of leaking its id into the queue.
        """
        if kind not in CONSOLIDATION_KINDS:
            raise SchemaError(f"unknown consolidation kind {kind!r}")
        if not refs:
            raise SchemaError("a consolidation job needs at least one ref")
        if not actor.can("memory.read"):
            raise AuthorizationError("actor lacks memory.read")
        docs: list[dict[str, Any]] = []
        for ref in refs:
            doc = self.store.get_record(ref)
            if doc is None or not may_read(actor, doc):
                raise NotFound(f"memory {ref} not found")
            docs.append(doc)
        if priority is None:
            priority = self._consolidation_priority(kind, docs)
        key = _candidate_key(kind, refs)
        job_id = uuid7_str()
        job = self.store.insert_consolidation_job(
            {
                "job_id": job_id,
                "candidate_id": key,
                "kind": kind,
                "namespace_id": namespace_id or docs[0]["namespace_id"],
                "refs": [str(r) for r in refs],
                "priority": float(priority),
                "reason": reason,
                "max_attempts": int(max_attempts),
                "created_at": now_iso(),
            }
        )
        if job["job_id"] == job_id:
            with self.store.transaction():
                self.store.append_event(
                    op="memory_consolidation_enqueue",
                    actor_id=actor.id,
                    record_id=docs[0]["id"],
                    payload={"job_id": job_id, "kind": kind, "candidate_id": key},
                )
        return job

    @staticmethod
    def _consolidation_priority(
        kind: str, docs: Sequence[dict[str, Any]]
    ) -> float:
        """§11.2 deterministic priority: base kind weight + 0.5 per affected
        record + 0.25 per high-confidence (≥0.7) affected record, an impact
        proxy standing in for agents/projects affected."""
        p = _CONSOLIDATION_BASE_PRIORITY[kind]
        p += 0.5 * len(docs)
        p += 0.25 * sum(
            1
            for d in docs
            if ((d.get("epistemics") or {}).get("confidence") or 0.0) >= 0.7
        )
        return round(p, 4)

    # --- consolidation queue worker (§11.2) --------------------------------

    def reap_consolidation_leases(self, *, now: str | None = None) -> list[str]:
        """Expired leases return to pending (the worker crashed or wedged)."""
        return self.store.reap_expired_consolidation_jobs(now or now_iso())

    def claim_consolidation_jobs(
        self,
        holder: str,
        *,
        lease_ttl_seconds: int = 300,
        limit: int = 5,
        now: str | None = None,
    ) -> list[dict[str, Any]]:
        """Lease up to ``limit`` due jobs in priority order (bounded
        concurrency). Reaps expired leases first."""
        ts = now or now_iso()
        self.reap_consolidation_leases(now=ts)
        lease_until = _shift_iso(ts, lease_ttl_seconds)
        claimed: list[dict[str, Any]] = []
        for job in self.store.due_consolidation_jobs(ts, limit=limit):
            if self.store.lease_consolidation_job(job["job_id"], holder, lease_until):
                claimed.append(self.store.consolidation_job(job["job_id"]))
        return claimed

    def heartbeat_consolidation_job(
        self, holder: str, job_id: str, *, lease_ttl_seconds: int = 300
    ) -> bool:
        ts = now_iso()
        return self.store.heartbeat_consolidation_job(
            job_id, holder, _shift_iso(ts, lease_ttl_seconds)
        )

    def complete_consolidation_job(
        self,
        holder: str,
        job_id: str,
        *,
        result: dict[str, Any] | None = None,
    ) -> bool:
        return self.store.complete_consolidation_job(
            job_id, holder, result, now_iso()
        )

    def fail_consolidation_job(
        self,
        holder: str,
        job_id: str,
        error: str,
        *,
        backoff_base_seconds: int = 60,
    ) -> dict[str, Any]:
        """Retry with exponential backoff; dead-letter past max_attempts."""
        ts = now_iso()
        job = self.store.consolidation_job(job_id)
        if job is None:
            raise NotFound(f"consolidation job {job_id} not found")
        dead_letter = job["attempts"] + 1 >= job["max_attempts"]
        next_at = (
            None
            if dead_letter
            else _shift_iso(ts, backoff_base_seconds * (2 ** job["attempts"]))
        )
        ok = self.store.fail_consolidation_job(
            job_id,
            holder,
            error=error,
            next_attempt_at=next_at,
            dead_letter=dead_letter,
            ts=ts,
        )
        if not ok:
            raise ConflictError(f"job {job_id} is not leased by this holder")
        return self.store.consolidation_job(job_id)

    def consolidation_queue_status(self, *, now: str | None = None) -> dict[str, Any]:
        """Queue observability (§11.2): states, open work, idle window."""
        ts = now or now_iso()
        last_activity = self.store.latest_activity_ts()
        idle_seconds: int | None = None
        if last_activity is not None:
            idle_seconds = int(
                (parse_iso(ts) - parse_iso(last_activity)).total_seconds()
            )
        return {
            "status": "ok",
            "as_of": ts,
            "queue": self.store.consolidation_job_stats(),
            "last_activity": last_activity,
            "idle_seconds": idle_seconds,
        }

    def process_consolidation_queue(
        self,
        actor: Actor,
        *,
        worker_id: str,
        now: str | None = None,
        limit: int = 5,
        min_idle_seconds: int = 30,
        lease_ttl_seconds: int = 300,
        backoff_base_seconds: int = 60,
    ) -> dict[str, Any]:
        """Idle-time driver (§11.2): only when the store has been quiet for
        ``min_idle_seconds`` does it claim and execute deterministic
        consolidation jobs, up to ``limit`` per pass (bounded concurrency)."""
        ts = now or now_iso()
        last_activity = self.store.latest_activity_ts()
        if last_activity is not None:
            idle_for = (parse_iso(ts) - parse_iso(last_activity)).total_seconds()
            if idle_for < min_idle_seconds:
                return {
                    "status": "not_idle",
                    "as_of": ts,
                    "idle_seconds": int(idle_for),
                    "min_idle_seconds": min_idle_seconds,
                    "processed": 0,
                }
        if not (
            actor.can("memory.write.experience")
            or actor.can("memory.admin")
        ):
            raise AuthorizationError(
                "consolidation processing needs memory.write.experience or "
                "memory.admin"
            )
        self.reap_consolidation_leases(now=ts)
        jobs = self.store.due_consolidation_jobs(ts, limit=limit)
        lease_until = _shift_iso(ts, lease_ttl_seconds)
        processed: list[dict[str, Any]] = []
        for job in jobs:
            if not self.store.lease_consolidation_job(
                job["job_id"], worker_id, lease_until
            ):
                continue
            # Re-read the leased row so lease_holder matches the worker.
            leased = self.store.consolidation_job(job["job_id"])
            processed.append(self._execute_consolidation_job(actor, leased))
        return {
            "status": "ok",
            "as_of": ts,
            "worker_id": worker_id,
            "processed": len(processed),
            "jobs": processed,
        }

    def schedule_consolidation(
        self, actor: Actor, *, limit: int = 50
    ) -> dict[str, Any]:
        """Scan for deterministic consolidation candidates and enqueue them.
        Idempotent per candidate: a candidate already in the queue (or whose
        job already succeeded / dead-lettered) is not enqueued again."""
        if not actor.can("memory.read"):
            raise AuthorizationError("actor lacks memory.read")
        report = self.consolidation_candidates(actor, limit=limit)
        enqueued: list[dict[str, Any]] = []
        skipped = 0
        for cand in report["candidates"]:
            job = self.enqueue_consolidation(
                actor, cand["kind"], cand["refs"], reason=cand["kind"]
            )
            if job["state"] in ("pending", "leased"):
                enqueued.append(job)
            else:
                skipped += 1
        return {
            "status": "ok",
            "generated_at": report["generated_at"],
            "counts": report["counts"],
            "enqueued": enqueued,
            "skipped": skipped,
        }

    # --- deterministic consolidation actions --------------------------------

    def _execute_consolidation_job(
        self, actor: Actor, job: dict[str, Any]
    ) -> dict[str, Any]:
        """Run one deterministic consolidation action; complete or fail."""
        try:
            result = self._consolidation_action(actor, job)
            ok = self.store.complete_consolidation_job(
                job["job_id"], job["lease_holder"], result, now_iso()
            )
            if not ok:
                raise ConflictError("job lease changed mid-flight")
            return {
                "job_id": job["job_id"],
                "kind": job["kind"],
                "status": "succeeded",
                "result": result,
            }
        except SynmoryError as exc:
            retry = self.fail_consolidation_job(
                job["lease_holder"], job["job_id"], str(exc)
            )
            return {
                "job_id": job["job_id"],
                "kind": job["kind"],
                "status": retry["state"],
                "error": str(exc),
                "attempts": retry["attempts"],
            }

    def _consolidation_action(
        self, actor: Actor, job: dict[str, Any]
    ) -> dict[str, Any]:
        kind = job["kind"]
        refs = [str(r) for r in job["refs"]]
        if kind in ("stale_derived", "mental_model_refresh"):
            return self._consolidation_stale(actor, refs[0], kind=kind)
        if kind == "contradiction":
            return self._consolidation_review(
                actor, kind, refs, detail={"basis": "contradiction_detected"}
            )
        if kind == "temporal_reconciliation":
            return self._consolidation_review(
                actor, kind, refs, detail={"basis": "temporal_refinement_needed"}
            )
        if kind == "observation_consolidation":
            return self._consolidation_review(
                actor, kind, refs, detail={"basis": "content_overlap_cluster"}
            )
        if kind == "skill_extraction":
            return self._consolidation_skill(actor, refs)
        if kind == "cross_agent_pattern":
            return self._consolidation_cross_agent(actor, refs)
        if kind == "generalization_candidate":
            return self._consolidation_generalization(actor, refs)
        raise SchemaError(f"unknown consolidation kind {kind!r}")

    def _consolidation_stale(
        self, actor: Actor, record_id: str, *, kind: str
    ) -> dict[str, Any]:
        """Deterministic stale-view resolution (§11.3).

        If the current sources match the fingerprint recorded at derivation
        time, the staleness was transient (e.g. an out-of-band
        invalidate_source on an unchanged source) and the record is
        revalidated. Otherwise the sources changed and a re-derivation is
        required — which a deterministic engine must not invent content for,
        so it emits a review proposal instead.
        """
        current_id = self.store.current_id(record_id) or record_id
        doc = self.store.get_record(current_id)
        if doc is None:
            return {"action": "record_gone", "record_id": record_id}
        if doc["lifecycle"] != "stale":
            return {
                "action": "not_stale",
                "record_id": record_id,
                "lifecycle": doc["lifecycle"],
            }
        derivation = doc.get("derivation") or {}
        stored_fp = derivation.get("source_fingerprint")
        inputs = record_inputs(doc)
        if not inputs or stored_fp is None:
            return {
                "action": "needs_rederivation",
                "record_id": record_id,
                "reason": "no_source_fingerprint",
            }
        current_fp = self._compute_fingerprint(inputs)
        if current_fp != stored_fp:
            proposal = self._consolidation_review(
                actor,
                kind,
                [record_id],
                detail={
                    "reason": "source_fingerprint_mismatch",
                    "stored": stored_fp,
                    "current": current_fp,
                },
            )
            return {
                "action": "needs_rederivation",
                "record_id": record_id,
                "proposal_id": proposal["id"],
            }
        self._revalidate_stale(actor, record_id)
        return {
            "action": "revalidated",
            "record_id": record_id,
            "source_fingerprint": stored_fp,
        }

    def _revalidate_stale(self, actor: Actor, record_id: str) -> None:
        """stale → active when the source fingerprint is unchanged."""
        current_id = self.store.current_id(record_id) or record_id
        doc = self.store.get_record(current_id)
        if doc is None:
            raise NotFound(f"memory {record_id} not found")
        if doc["lifecycle"] != "stale":
            raise ConflictError("record is no longer stale")
        # Same guard as every lifecycle transition: user_confirmed content is
        # never touched by an agent, even when the engine deems it fresh.
        authority_rules.assert_can_modify(
            actor, doc["epistemics"]["authority"], None
        )
        new_doc = dict(doc)
        new_doc["lifecycle"] = "active"
        new_doc["updated_at"] = now_iso()
        new_doc["integrity"] = dict(new_doc.get("integrity") or {})
        new_doc["integrity"]["content_hash"] = content_hash(
            {key: value for key, value in new_doc.items() if key != "integrity"}
        )
        validate_record(new_doc)
        with self.store.transaction():
            self.store.update_record(new_doc, actor_id=actor.id)
            self.store.append_event(
                op="memory_revalidated",
                actor_id=actor.id,
                record_id=record_id,
                payload={
                    "reason": "source fingerprint unchanged; staleness was transient"
                },
            )

    def _consolidation_review(
        self,
        actor: Actor,
        kind: str,
        refs: Sequence[str],
        *,
        detail: dict[str, Any],
    ) -> dict[str, Any]:
        """Create the review surface for a candidate that needs new content
        or a human/agent decision. Proposals are never auto-applied (§11.3:
        corrections are new revisions; consolidation creates proposals)."""
        first = self.store.get_record(refs[0])
        if first is None:
            raise NotFound(f"memory {refs[0]} not found")
        return self.retain(
            actor,
            "review",
            {
                "text": (
                    f"consolidation proposal ({kind}) over {len(refs)} record(s)"
                ),
                "consolidation_kind": kind,
                "refs": [str(r) for r in refs],
                "detail": detail,
            },
            namespace_id=first["namespace_id"],
            required_features=["synmory.consolidation.proposal"],
        )

    # --- P4-5 actions: skill extraction, cross-agent, generalization ------

    def _relation_link_pairs(self) -> set[frozenset[str]]:
        """Every unordered pair of records joined by a relation edge."""
        pairs: set[frozenset[str]] = set()
        for row in self.store.iter_relation_rows():
            if row["from_id"] != row["to_id"]:
                pairs.add(frozenset((row["from_id"], row["to_id"])))
        return pairs

    def _agents_independent(
        self,
        a: dict[str, Any],
        b: dict[str, Any],
        *,
        linked_pairs: set[frozenset[str]],
    ) -> bool:
        """§11.5: independence must not be assumed when agents used the same
        source or copied one another. Deterministic proxy: two records are
        NOT independent witnesses when (1) both carry the same explicit
        provenance source, or (2) the memory graph already links them by a
        relation edge (either direction)."""
        source_a = (a.get("provenance") or {}).get("source")
        source_b = (b.get("provenance") or {}).get("source")
        if source_a and source_a == source_b:
            return False
        if frozenset((a["id"], b["id"])) in linked_pairs:
            return False
        return True

    @staticmethod
    def _agent_profile(
        agent_id: str, docs: Sequence[dict[str, Any]]
    ) -> dict[str, Any]:
        """The §11.5 comparison surface for one agent in a pattern cluster:
        models, frameworks, environments (namespaces), and outcome evidence."""
        mine = [d for d in docs if _agent_id_of(d) == agent_id]
        creator = lambda d: (d.get("creator") or {})  # noqa: E731
        return {
            "models": sorted({creator(d).get("model") for d in mine} - {None}),
            "frameworks": sorted(
                {creator(d).get("framework") for d in mine} - {None}
            ),
            "namespaces": sorted({d["namespace_id"] for d in mine}),
            "outcomes": sorted(
                {(d.get("payload") or {}).get("outcome") for d in mine}
                - {None}
            ),
            "record_count": len(mine),
        }

    def _consolidation_skill(
        self, actor: Actor, refs: Sequence[str]
    ) -> dict[str, Any]:
        """Skill extraction (§11.4): repeated episodes carrying the same
        followed procedure. The engine never invents content, so it either
        transcribes ``procedure_followed`` VERBATIM into a derived
        procedure record (reproducibility exact, full input refs) or emits a
        review proposal when the episodes carry no procedure content."""
        episodes: list[dict[str, Any]] = []
        for ref in refs:
            current_id = self.store.current_id(ref) or ref
            doc = self.store.get_record(current_id)
            if doc is not None and doc["lifecycle"] == "active":
                episodes.append(doc)
        if not episodes:
            return {"action": "records_gone", "record_ids": list(refs)}
        steps: list[str] = []
        for doc in episodes:
            followed = (doc.get("payload") or {}).get("procedure_followed")
            if isinstance(followed, str) and followed.strip():
                text = followed.strip()
                if text not in steps:
                    steps.append(text)
        if not steps:
            proposal = self._consolidation_review(
                actor,
                "skill_extraction",
                list(refs),
                detail={
                    "basis": "no_procedure_content_in_evidence",
                    "member_count": len(episodes),
                },
            )
            return {
                "action": "proposal",
                "proposal_id": proposal["id"],
                "basis": "no_procedure_content_in_evidence",
            }
        result = self.retain(
            actor,
            "procedure",
            {"steps": steps},
            namespace_id=episodes[0]["namespace_id"],
            derivation={
                "reproducibility": "exact",
                "pipeline_version": "p45-skill/1",
                "input_refs": [d["id"] for d in episodes],
            },
            evidence_refs=[d["id"] for d in episodes],
            confidence=0.5,
        )
        return {
            "action": "skill_extracted",
            "record_id": result["id"],
            "steps": len(steps),
            "inputs": [d["id"] for d in episodes],
        }

    def _consolidation_cross_agent(
        self, actor: Actor, refs: Sequence[str]
    ) -> dict[str, Any]:
        """Cross-agent pattern discovery (§11.5). The pattern is real
        (content overlap across agents) but a generalized lesson needs new
        content — so the deterministic engine emits a review proposal with
        the §11.5 comparison surface recomputed at execution time: agent
        pairs with their independence assessment, and per-agent models,
        frameworks, environments, and outcome evidence."""
        docs: list[dict[str, Any]] = []
        for ref in refs:
            current_id = self.store.current_id(ref) or ref
            doc = self.store.get_record(current_id)
            if doc is not None and doc["lifecycle"] == "active":
                docs.append(doc)
        if not docs:
            return {"action": "records_gone", "record_ids": list(refs)}
        agents = sorted({_agent_id_of(d) for d in docs})
        linked_pairs = self._relation_link_pairs()
        pairs: list[dict[str, Any]] = []
        for i in range(len(agents)):
            for j in range(i + 1, len(agents)):
                docs_a = [d for d in docs if _agent_id_of(d) == agents[i]]
                docs_b = [d for d in docs if _agent_id_of(d) == agents[j]]
                independent = any(
                    self._agents_independent(
                        a, b, linked_pairs=linked_pairs
                    )
                    for a in docs_a
                    for b in docs_b
                )
                pairs.append(
                    {
                        "agent_a": agents[i],
                        "agent_b": agents[j],
                        "independent": independent,
                    }
                )
        proposal = self._consolidation_review(
            actor,
            "cross_agent_pattern",
            list(refs),
            detail={
                "basis": "multi_agent_overlap",
                "agents": agents,
                "agent_pairs": pairs,
                "any_independent_pair": any(
                    p["independent"] for p in pairs
                ),
                "agent_profiles": {
                    agent: self._agent_profile(agent, docs)
                    for agent in agents
                },
            },
        )
        return {
            "action": "proposal",
            "proposal_id": proposal["id"],
            "agents": agents,
            "any_independent_pair": any(p["independent"] for p in pairs),
        }

    def _consolidation_generalization(
        self, actor: Actor, refs: Sequence[str]
    ) -> dict[str, Any]:
        """Generalization candidate (§11.4). Advancing the evidence ladder
        (observation → candidate_pattern → …) needs a validation decision a
        deterministic engine cannot make, so it emits a review proposal with
        the stage and basis recomputed at execution time."""
        docs: list[dict[str, Any]] = []
        for ref in refs:
            current_id = self.store.current_id(ref) or ref
            doc = self.store.get_record(current_id)
            if doc is not None and doc["lifecycle"] == "active":
                docs.append(doc)
        if not docs:
            return {"action": "records_gone", "record_ids": list(refs)}
        stages = sorted(
            {
                str((d.get("payload") or {}).get("generalization_stage"))
                for d in docs
                if (d.get("payload") or {}).get("generalization_stage")
            }
        )
        authorities = sorted(
            {(d.get("epistemics") or {}).get("authority") for d in docs}
            - {None}
        )
        if len(refs) >= 2:
            basis = "repeated_evidence"
        else:
            basis = "authoritative_source"
        proposal = self._consolidation_review(
            actor,
            "generalization_candidate",
            list(refs),
            detail={
                "stage": stages[0] if len(stages) == 1 else None,
                "stages": stages,
                "basis": basis,
                "authorities": authorities,
                "member_count": len(docs),
            },
        )
        return {
            "action": "proposal",
            "proposal_id": proposal["id"],
            "basis": basis,
            "stage": stages[0] if len(stages) == 1 else None,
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
        valid_from: str | None = None,
        valid_until: str | None = None,
        event_time: str | None = None,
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

        # Phase 3 (P3-4, §11.7): a prediction (or creative record) may not be
        # promoted to fact without validation — an evaluation result on the
        # new payload, or a completed validation workflow.
        if (
            authority is not None
            and authority in PROMOTED_AUTHORITIES
            and current["record_type"] in {"hypothesis", "creative"}
        ):
            validated = current["epistemics"].get("validation_state") == "validated"
            has_evaluation = new_payload.get("evaluation")
            if not (validated or has_evaluation):
                raise AuthorityError(
                    "a prediction or creative record cannot be promoted to "
                    "fact without validation (evaluation result or "
                    "validation workflow)"
                )

        # Phase 3 (P3-4, §11.6): negative-knowledge state completeness on
        # the revised payload (the state itself may change on a revision).
        if current["record_type"] == "negative":
            validate_negative_state(
                new_payload,
                evidence_refs=current["provenance"].get("evidence_refs") or None,
            )

        # Phase 3 (P3-6, §11.4): a revision may advance the generalization
        # ladder; the same fit-to-claim-type validation applies.
        validate_generalization(
            current.get("payload") or {},
            new_payload,
            requested_authority=authority or current_authority,
            evidence_refs=evidence_refs
            or current["provenance"].get("evidence_refs")
            or None,
        )

        # Phase 3 (P3-1): a revision must not break the type's payload
        # contract (a patch that removes the last content key is rejected).
        validate_payload(
            current["record_type"], current.get("subtype"), new_payload
        )

        if lifecycle is not None and lifecycle not in LIFECYCLE_STATES:
            raise SchemaError(f"unknown lifecycle state {lifecycle!r}")

        # Phase 3 (P3-2, §7.4): a revision may change the valid interval, but
        # never rewrites history — the superseded revision keeps its earlier
        # interval and evidence (append-only rows).
        new_valid_from = (
            valid_from if valid_from is not None else current.get("valid_from")
        )
        new_valid_until = (
            valid_until if valid_until is not None else current.get("valid_until")
        )

        # Phase 3 (P3-3, §11.3): committed derived records are immutable —
        # a correction creates a new revision that preserves the derivation
        # block and links derived_from to the prior derived revision and to
        # the canonical evidence (the prior revision's relationships are
        # carried over). Relationships ride on every revision, derived or not.
        relationships_out: list[dict[str, Any]] = [
            dict(rel) for rel in (current.get("relationships") or [])
        ]
        current_derivation = current.get("derivation")
        new_derivation: dict[str, Any] | None = None
        if current_derivation is not None:
            new_derivation = dict(current_derivation)
            new_derivation["source_fingerprint"] = self._compute_fingerprint(
                record_inputs(current)
            )
            has_link = any(
                rel.get("rel_type") == DERIVED_FROM
                and rel.get("target_id") == current["id"]
                for rel in relationships_out
            )
            if not has_link:
                relationships_out.append(
                    {"rel_type": DERIVED_FROM, "target_id": current["id"]}
                )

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
            relationships=relationships_out,
            derivation=new_derivation,
            # Phase 4 (P4-6, §11.7): an evaluated prediction carries the
            # evaluation moment as its event_time; otherwise revisions
            # preserve the original happened-when.
            event_time=(
                event_time if event_time is not None else current.get("event_time")
            ),
            observed_at=current.get("observed_at"),
            valid_from=new_valid_from,
            valid_until=new_valid_until,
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
                    "valid_from": new_valid_from,
                    "valid_until": new_valid_until,
                },
            )

        # Phase 3 (P3-3, §11.3): the source revision is superseded — every
        # derived record depending on it, directly or transitively, is
        # marked stale and queued for review or re-derivation.
        stale_dependents = self._mark_stale_dependents(
            current["id"], reason="source_revised", exclude={new_id}
        )

        return {
            "status": "revised",
            "id": new_id,
            "supersedes_id": current["id"],
            "stale_dependents": stale_dependents,
            "record": doc,
        }

    def evaluate_prediction(
        self,
        actor: Actor,
        record_id: str,
        *,
        outcome: str,
        note: str | None = None,
        evidence_refs: Sequence[str] | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """§11.7: record a prediction evaluation result.

        An evaluation is a revision (append-only) that stamps the outcome on
        the prediction and sets the envelope event_time to the evaluation
        moment. It NEVER changes authority — a prediction is never promoted
        to fact by evaluating it; promotion remains an explicit, validated
        revision. The calibration report (Brier, by agent/model/task class)
        then reflects the new evaluation on its next read.
        """
        if outcome not in OUTCOME_VALUES:
            raise SchemaError(
                f"unknown evaluation outcome {outcome!r}; must be one of "
                f"{list(OUTCOME_VALUES)}"
            )
        # Resolve to the current revision: an id may refer to an older
        # revision of the same root, and the evaluation must judge (and be
        # stamped on) the prediction as it currently stands.
        current_id = self.store.current_id(record_id) or record_id
        current = self.store.get_record(current_id)
        if current is None or not may_read(actor, current):
            raise NotFound(f"memory {record_id} not found")
        if current["record_type"] != "hypothesis":
            raise SchemaError(
                "only predictions (hypothesis records) can be evaluated"
            )
        payload = current.get("payload") or {}
        evaluation = payload.get("evaluation")
        if (
            isinstance(evaluation, dict)
            and evaluation.get("outcome") in OUTCOME_VALUES
        ):
            raise ConflictError(
                "prediction already evaluated; revise it instead"
            )
        if payload.get("status") == "abandoned":
            raise ConflictError("abandoned predictions are not evaluated")
        evaluation_block: dict[str, Any] = {
            "outcome": outcome,
            "evaluated_by": actor.id,
        }
        if note is not None:
            evaluation_block["note"] = note
        if evidence_refs:
            evaluation_block["evidence_refs"] = [str(r) for r in evidence_refs]
        result = self.revise(
            actor,
            record_id,
            patch={
                "evaluation": evaluation_block,
                "status": "evaluated",
            },
            reason=f"prediction evaluation: {outcome}",
            evidence_refs=evidence_refs or None,
            expected_revision=expected_revision,
            event_time=now_iso(),
        )
        return {
            "status": "evaluated",
            "id": result["id"],
            "supersedes_id": result["supersedes_id"],
            "outcome": outcome,
            "evaluation_event_time": (
                result["record"].get("event_time")
            ),
            "record": result["record"],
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
        valid_from: str | None = None,
        valid_until: str | None = None,
        scope: str | None = None,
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
        # Phase 3 (P3-3, §11.3): the derivation dependency DAG must stay
        # acyclic. An edge is a derivation dependency when it is derived_from
        # or supports/generalizes/specializes with the source record using
        # the target as an input. Ordinary semantic edges may cycle; this
        # rule does not prohibit those.
        is_dependency = rel_type == DERIVED_FROM or (
            rel_type in CONDITIONAL_DEPENDENCY_TYPES
            and source.get("derivation") is not None
            and to_id in record_inputs(source)
        )
        if is_dependency:
            adjacency = self._derivation_adjacency()
            adjacency.setdefault(from_id, set()).add(to_id)
            cycle = find_cycle(adjacency)
            if cycle:
                raise ConflictError(
                    "derivation dependency cycle: " + " -> ".join(cycle),
                    cycle=cycle,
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
            # Phase 3 (P3-2, §7.3): relation edges carry temporal validity
            # and scope alongside direction, provenance, and
            # confidence/authority. rel_type is open-ended: known terms are
            # the §7.3 vocabulary, unknown terms are preserved, never
            # rejected.
            "valid_from": valid_from,
            "valid_until": valid_until,
            "scope": scope,
        }
        with self.store.transaction():
            self.store.insert_relation(relation)
            self.store.append_event(
                op="memory_relate",
                actor_id=actor.id,
                record_id=from_id,
                payload={
                    "to_id": to_id,
                    "rel_type": rel_type,
                    "valid_from": valid_from,
                    "valid_until": valid_until,
                    "scope": scope,
                },
            )
        return {"status": "related", "relation": relation}

    # --- derivation rules (P3-3, §6.3 / §11.3) -----------------------------

    def _resolve_root(self, record_id: str) -> str:
        row = self.store.get_record_row(record_id)
        return str(row["root_id"]) if row is not None else record_id

    def _compute_fingerprint(self, inputs: Sequence[str]) -> str:
        """Dependency version set (§11.3): each input contributes its
        reference, current content hash, and current revision number.
        Unresolvable inputs (external document references, deleted records)
        contribute a reference with no hash or revision."""
        parts: list[tuple[str, str | None, int | None]] = []
        for ref in inputs:
            row = self.store.get_record_row(ref)
            if row is None:
                parts.append((ref, None, None))
                continue
            current = self.store.get_record(
                self.store.current_id(ref) or ref
            )
            if current is None:
                parts.append((ref, None, None))
                continue
            parts.append(
                (
                    ref,
                    current["integrity"]["content_hash"],
                    int(current["revision"]["number"]),
                )
            )
        return compute_source_fingerprint(parts)

    def compute_fingerprint(self, inputs: Sequence[str]) -> str:
        """Public wrapper for the dependency version set fingerprint (§11.3).

        Used by module-level view builders (P6-6) that need per-section
        fingerprints before a record is committed.
        """
        return self._compute_fingerprint(inputs)

    def _assert_canonical_path(self, inputs: Sequence[str]) -> None:
        """Every derived record must retain a traceable path to canonical
        evidence (§11.3): at least one input, directly or transitively, must
        not be a derived record itself. A chain of derived summaries with no
        canonical root is rejected."""
        seen: set[str] = set()
        stack = [str(ref) for ref in inputs]
        while stack:
            ref = stack.pop()
            if ref in seen:
                continue
            seen.add(ref)
            row = self.store.get_record_row(ref)
            if row is None:
                # External reference (document ref, URI): canonical by
                # definition — it cannot be a chain of derived summaries.
                return
            current = self.store.get_record(self.store.current_id(ref) or ref)
            if current is None:
                continue
            if current.get("derivation") is None:
                return
            stack.extend(record_inputs(current))
        raise SchemaError(
            "a derived record must retain a traceable path to canonical "
            "evidence; this one chains only through derived summaries"
        )

    def _derivation_adjacency(
        self, *, include_doc: dict[str, Any] | None = None
    ) -> dict[str, set[str]]:
        """The derivation dependency graph: every live record's derivation
        edges, plus optionally one not-yet-committed document (retain)."""
        adjacency: dict[str, set[str]] = {}

        def add(from_id: str, to_id: str) -> None:
            if from_id and to_id and from_id != to_id:
                adjacency.setdefault(from_id, set()).add(to_id)

        def edges_of(doc: dict[str, Any], from_id: str) -> None:
            # Every cited input (derivation.input_refs or a derived_from
            # target) is a derivation dependency edge.
            for ref in record_inputs(doc):
                add(from_id, ref)
            # supports / generalizes / specializes count as derivation
            # dependencies when used as such: the source record uses the
            # target as an input (§11.3).
            if doc.get("derivation") is not None:
                inputs = set(record_inputs(doc))
                for rel in doc.get("relationships") or []:
                    rel_type = rel.get("rel_type")
                    target = rel.get("target_id")
                    if (
                        target
                        and rel_type in CONDITIONAL_DEPENDENCY_TYPES
                        and str(target) in inputs
                    ):
                        add(from_id, str(target))

        for doc in self.store.iter_live_docs():
            edges_of(doc, str(doc["id"]))
        for row in self.store.iter_relation_rows():
            if row["rel_type"] == DERIVED_FROM:
                add(row["from_id"], row["to_id"])
            elif row["rel_type"] in CONDITIONAL_DEPENDENCY_TYPES:
                source = self.store.get_record(row["from_id"])
                if (
                    source is not None
                    and source.get("derivation") is not None
                    and row["to_id"] in record_inputs(source)
                ):
                    add(row["from_id"], row["to_id"])
        if include_doc is not None:
            edges_of(include_doc, str(include_doc["id"]))
        return adjacency

    def _dependency_roots(self) -> dict[str, set[str]]:
        """For every live record with derivation dependencies (doc-level or
        relations-table edges), the set of roots it depends on."""
        adjacency = self._derivation_adjacency()
        live_ids = {doc["id"] for doc in self.store.iter_live_docs()}
        dependents: dict[str, set[str]] = {}
        for from_id, targets in adjacency.items():
            if from_id not in live_ids:
                continue
            dependents.setdefault(from_id, set()).update(
                (self.store.root_id_any(t) or self._resolve_root(t)) for t in targets
            )
        return dependents

    def _mark_stale_dependents(
        self,
        changed_id: str,
        *,
        reason: str,
        exclude: set[str] | None = None,
    ) -> list[str]:
        """Transitively mark every derived record depending on ``changed_id``
        stale (§11.3). Called when a source revision is superseded, deleted,
        or materially changed. ``exclude`` removes the correction itself
        from its own source's dependency fan-out."""
        changed_root = self._resolve_root(changed_id)
        if changed_root is None:
            return []
        return self._mark_stale_from_root(changed_root, reason=reason, exclude=exclude)

    def _mark_stale_from_root(
        self,
        changed_root: str,
        *,
        reason: str,
        exclude: set[str] | None = None,
    ) -> list[str]:
        """Root-level stale marking (deletion marks dependents after the
        tombstone, when ``_resolve_root`` can no longer see the source)."""
        if exclude:
            dependents = {
                record_id: roots
                for record_id, roots in self._dependency_roots().items()
                if record_id not in exclude
            }
        else:
            dependents = self._dependency_roots()
        marked: set[str] = set()
        visited: set[str] = set()
        frontier = [changed_root]
        while frontier:
            node = frontier.pop()
            if node in visited:
                continue
            visited.add(node)
            for record_id, roots in dependents.items():
                if node in roots and record_id not in marked:
                    doc = self.store.get_record(record_id)
                    if doc is not None and doc.get("lifecycle") == "active":
                        self._set_lifecycle_stale(record_id, reason)
                    marked.add(record_id)
                    frontier.append(self._resolve_root(record_id))
        return sorted(marked)

    def _set_lifecycle_stale(self, record_id: str, reason: str) -> None:
        doc = self.store.get_record(record_id)
        if doc is None:
            return
        doc["lifecycle"] = "stale"
        doc["updated_at"] = now_iso()
        doc["integrity"]["content_hash"] = content_hash(
            {key: value for key, value in doc.items() if key != "integrity"}
        )
        validate_record(doc)
        with self.store.transaction():
            self.store.update_record(doc, actor_id="system")
            self.store.append_event(
                op="memory_stale_mark",
                actor_id="system",
                record_id=record_id,
                payload={"reason": reason},
            )

    def invalidate_source(
        self, actor: Actor, record_id: str, *, reason: str
    ) -> dict[str, Any]:
        """Mark the derived records depending on this source stale.

        The dependency-invalidation half of deletion (CM-24 / P3-5): when a
        source is deleted or materially changed out of band, its dependents
        must not stay presented as current.
        """
        if not actor.can("memory.read"):
            raise AuthorizationError("actor lacks memory.read")
        if self.store.get_record_row(record_id) is None:
            raise NotFound(f"memory {record_id} not found")
        marked = self._mark_stale_dependents(record_id, reason=reason)
        return {
            "status": "invalidated",
            "id": record_id,
            "reason": reason,
            "stale_dependents": marked,
        }

    def deletion_blockers(self, record_id: str) -> list[str]:
        """Derived records that depend (directly or transitively) on this
        record. Retention rule (§6.3): source evidence must never be
        discarded merely because a summary or abstraction exists; deletion
        (P3-5) is blocked while this list is non-empty."""
        root = self._resolve_root(record_id)
        dependents = self._dependency_roots()
        found: set[str] = set()
        visited: set[str] = set()
        frontier = [root]
        while frontier:
            node = frontier.pop()
            if node in visited:
                continue
            visited.add(node)
            for rec_id, roots in dependents.items():
                if node in roots and rec_id not in found:
                    found.add(rec_id)
                    frontier.append(self._resolve_root(rec_id))
        return sorted(found)

    # --- lifecycle, retention, deletion (P3-5, CM-24) -----------------------

    def transition(
        self,
        actor: Actor,
        record_id: str,
        new_state: str,
        *,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Phase 3 (P3-5): explicit lifecycle transition with an event record.

        Moves follow LIFECYCLE_TRANSITIONS; ``pending_deletion`` is set only
        by the deletion workflow (CM-24), never by a plain transition.
        """
        if not (
            actor.can("memory.write.experience")
            or actor.can("memory.propose")
            or actor.can("memory.admin")
        ):
            raise AuthorizationError("actor lacks a memory write permission")
        current = self.store.get_record(record_id)
        if current is None or not may_read(actor, current):
            raise NotFound(f"memory {record_id} not found")
        if new_state not in LIFECYCLE_STATES:
            raise SchemaError(f"unknown lifecycle state {new_state!r}")
        if new_state == "pending_deletion":
            raise SchemaError(
                "pending_deletion is set only by the deletion workflow "
                "(memory_delete_request), never by a plain transition"
            )
        cur_state = current["lifecycle"]
        if cur_state == new_state:
            raise ConflictError(f"record is already in lifecycle {new_state!r}")
        allowed = LIFECYCLE_TRANSITIONS.get(cur_state, frozenset())
        if new_state not in allowed:
            raise ConflictError(
                f"illegal lifecycle transition {cur_state!r} -> {new_state!r}; "
                f"allowed from {cur_state!r}: {sorted(allowed) or 'none (terminal)'}"
            )
        authority_rules.assert_can_modify(
            actor, current["epistemics"]["authority"], None
        )
        doc = dict(current)
        doc["lifecycle"] = new_state
        doc["updated_at"] = now_iso()
        doc["integrity"] = dict(doc.get("integrity") or {})
        doc["integrity"]["content_hash"] = content_hash(
            {key: value for key, value in doc.items() if key != "integrity"}
        )
        validate_record(doc)
        with self.store.transaction():
            self.store.update_record(doc, actor_id=actor.id)
            self.store.append_event(
                op="memory_lifecycle_transition",
                actor_id=actor.id,
                record_id=record_id,
                payload={
                    "from_state": cur_state,
                    "to_state": new_state,
                    "reason": reason,
                },
            )
        return {
            "id": record_id,
            "from_state": cur_state,
            "to_state": new_state,
        }

    def delete_request(
        self,
        actor: Actor,
        record_id: str,
        *,
        reason: str,
        erasure_level: int = 1,
    ) -> dict[str, Any]:
        """CM-24 deletion: request -> tombstone -> dependent invalidation ->
        erasure L0/L1/L2 -> ledger entry -> receipt.

        Human-only end to end (``memory.admin``); ``reason`` is stored as
        data; the request event is appended before any state change so the
        chain proves intent, actor, and reason even if the store crashes
        mid-deletion.
        """
        actor.require("memory.admin")
        if not isinstance(reason, str) or not reason.strip():
            raise SchemaError("a deletion request must carry a reason")
        if erasure_level not in (0, 1, 2):
            raise SchemaError("erasure_level must be 0, 1, or 2")
        current = self.store.get_record(record_id)
        if current is None or not may_read(actor, current):
            raise NotFound(f"memory {record_id} not found")
        authority_rules.assert_can_modify(
            actor, current["epistemics"]["authority"], None
        )

        ts = now_iso()
        deletion_id = uuid7_str()
        root_id = str(current["revision"]["root_id"])
        event = self.store.append_event(
            op="memory_delete_request",
            actor_id=actor.id,
            record_id=record_id,
            payload={
                "deletion_id": deletion_id,
                "record_id": record_id,
                "root_id": root_id,
                "reason": reason,
                "erasure_level": erasure_level,
            },
        )
        result = self.store.tombstone_root(
            root_id,
            ts=ts,
            actor_id=actor.id,
            erasure_level=erasure_level,
            deletion_id=deletion_id,
            event_id=event["event_id"],
            reason=reason,
        )
        # §15.5: derived records depending on the deleted evidence are marked
        # stale (and re-derived from remaining evidence by the reviewer); the
        # relation-neighbor dispute marking above covers the rest.
        stale_dependents = self._mark_stale_from_root(
            root_id, reason="source_deleted"
        )
        invalidated = set(result["invalidated"])
        stale_dependents = [s for s in stale_dependents if s not in invalidated]
        if erasure_level >= 1:
            self.store.erase_content(record_id, ts=ts, actor_id=actor.id)
            if erasure_level >= 2:
                self.store.erase_revisions(
                    result["tombstoned"], ts=ts, actor_id=actor.id
                )
            self.store.append_event(
                op="memory_delete_erase",
                actor_id=actor.id,
                record_id=record_id,
                payload={
                    "deletion_id": deletion_id,
                    "erasure_level": erasure_level,
                },
            )
        return self._deletion_receipt(
            deletion_id,
            record_id,
            root_id,
            erasure_level,
            ts,
            invalidated=result["invalidated"],
            stale_dependents=stale_dependents,
        )

    def _deletion_receipt(
        self,
        deletion_id: str,
        record_id: str,
        root_id: str,
        erasure_level: int,
        ts: str,
        *,
        invalidated: list[str],
        stale_dependents: list[str],
    ) -> dict[str, Any]:
        claims = {
            0: "hidden_from_all_reads",
            1: "content_erased_live",
            2: "content_and_history_erased_live",
        }
        recoverable_until = [
            {
                "backup": backup.get("dir"),
                "taken": backup.get("taken"),
                "expires": None,
                "note": (
                    "no expiry policy configured; delete or re-backup after "
                    "erasure"
                ),
            }
            for backup in self.store.known_backups()
            if backup.get("taken") and backup.get("taken") <= ts
        ]
        complete_erasure = not recoverable_until
        if complete_erasure:
            disclosure = (
                "No known backup predates this deletion; the live store is "
                "erased as claimed. Verify that no external copy exists."
            )
        else:
            disclosure = (
                "Complete erasure cannot be claimed while any listed backup "
                "predates this deletion. Delete or rotate those backups to "
                "complete erasure; this store will not do so automatically."
            )
        return {
            "status": "deleted",
            "deletion_id": deletion_id,
            "record_id": record_id,
            "root_id": root_id,
            "erasure_level": erasure_level,
            "erasure_claim": claims[erasure_level],
            "complete_erasure": complete_erasure,
            "recoverable_until": recoverable_until,
            "invalidated_dependents": invalidated,
            "stale_dependents": stale_dependents,
            "disclosure": disclosure,
        }

    def enforce_retention(self, now: str | None = None) -> dict[str, Any]:
        """P3-5: tombstone every record whose retention expiry has passed.

        ``permanent``/``legal_hold`` never expire (validated at retain
        time). Expiry is a system action: L0 tombstone, a ledger row, and a
        ``memory_retention_expiry`` event per root.
        """
        ts = now or now_iso()
        by_root: dict[str, str] = {}
        for row in self.store.expired_records(ts):
            by_root.setdefault(row["root_id"], row["id"])
        expired_roots: list[str] = []
        for root_id in sorted(by_root):
            deletion_id = uuid7_str()
            event = self.store.append_event(
                op="memory_retention_expiry",
                actor_id="system:retention",
                record_id=by_root[root_id],
                payload={"root_id": root_id, "deletion_id": deletion_id},
            )
            self.store.tombstone_root(
                root_id,
                ts=ts,
                actor_id="system:retention",
                erasure_level=0,
                deletion_id=deletion_id,
                event_id=event["event_id"],
                reason="retention expiry",
            )
            expired_roots.append(root_id)
        return {"expired": len(expired_roots), "roots": expired_roots}

    def pending_erasures(self) -> dict[str, Any]:
        """Ledger rows whose recoverable backups have not all expired.

        The gap between "deleted" and "erased" (R-29): backups carry no
        expiry policy, so every pre-deletion backup keeps a record
        recoverable until a human deletes or rotates it.
        """
        backups = self.store.known_backups()
        rows = self.store.deletion_rows()
        details = []
        for row in rows:
            recoverable = [
                b
                for b in backups
                if b.get("taken") and b.get("taken") <= row["ts"]
            ]
            if recoverable:
                details.append(
                    {
                        "deletion_id": row["deletion_id"],
                        "ts": row["ts"],
                        "root_id": row["root_id"],
                        "erasure_level": int(row["erasure_level"]),
                        "recoverable_backups": len(recoverable),
                    }
                )
        return {
            "ledger_rows": len(rows),
            "pending_erasures": len(details),
            "details": details,
        }

    # --- cognitive semantics (P3-4, §11.6–§11.9) ----------------------------

    def self_model_summary(
        self, actor_id: str, *, model: str | None = None
    ) -> dict[str, Any]:
        """§11.8: demonstrated capabilities of an agent, separated from model
        identity. When ``model`` is given, only capabilities demonstrated
        under that model are included; records without model attribution are
        reported separately — a new model never inherits demonstrated
        capabilities from a prior model."""
        capabilities: list[dict[str, Any]] = []
        unattributed: list[str] = []
        for doc in self.store.iter_live_docs():
            if doc["record_type"] != "self_model" or doc.get("owner_id") != actor_id:
                continue
            payload = doc.get("payload", {})
            rec_model = payload.get("model")
            if model is not None and rec_model != model:
                if rec_model is None:
                    unattributed.append(doc["id"])
                continue
            capabilities.append(
                {
                    "id": doc["id"],
                    "capability": payload.get("capability"),
                    "kind": payload.get("kind"),
                    "demonstrated": payload.get("demonstrated"),
                    "model": rec_model,
                    "model_version": payload.get("model_version"),
                    "tool": payload.get("tool"),
                    "environment": payload.get("environment"),
                    "validation_sample": payload.get("validation_sample"),
                    "uncertainty": payload.get("uncertainty"),
                }
            )
        return {
            "actor_id": actor_id,
            "model": model,
            "capabilities": capabilities,
            "unattributed": unattributed,
        }

    def active_tasks(self, *, namespace_id: str | None = None) -> dict[str, Any]:
        """§11.9: concurrent tasks with explicit task IDs. Recovery view —
        returns only stored state (objective, status, progress strings,
        blockers, next actions, due); nothing is synthesized."""
        tasks: dict[str, dict[str, Any]] = {}
        for doc in self.store.iter_live_docs():
            if doc["record_type"] != "goal" or doc.get("lifecycle") != "active":
                continue
            if namespace_id is not None and doc["namespace_id"] != namespace_id:
                continue
            payload = doc.get("payload", {})
            if is_goal_done(payload):
                continue
            task_id = payload.get("task_id") or doc["id"]
            task = tasks.setdefault(
                task_id,
                {
                    "task_id": task_id,
                    "objective": None,
                    "status": None,
                    "records": [],
                    "blockers": [],
                    "next_actions": [],
                    "due": None,
                    "updated_at": None,
                },
            )
            task["records"].append(doc["id"])
            task["objective"] = (
                task["objective"]
                or payload.get("objective")
                or payload.get("text")
            )
            task["status"] = goal_status(payload)
            task["blockers"] = list(payload.get("blockers") or [])
            task["next_actions"] = list(payload.get("next_actions") or [])
            task["due"] = payload.get("due")
            task["updated_at"] = doc.get("updated_at")
        return {"tasks": list(tasks.values()), "count": len(tasks)}

    def confirmations_of(self, record_id: str) -> dict[str, Any]:
        """Social memory: confirmations of a record, with the distinct
        confirming actors (independent confirmations)."""
        confirmations: list[dict[str, Any]] = []
        actors: set[str] = set()
        for doc in self.store.iter_live_docs():
            if doc["record_type"] != "social":
                continue
            payload = doc.get("payload", {})
            if payload.get("kind") != "confirmation":
                continue
            targets = list(doc.get("provenance", {}).get("evidence_refs") or [])
            targets.extend(
                rel.get("target_id") for rel in doc.get("relationships") or []
            )
            if record_id not in targets:
                continue
            actor_id = doc.get("provenance", {}).get("actor_id")
            if actor_id:
                actors.add(actor_id)
            confirmations.append(
                {
                    "id": doc["id"],
                    "by": actor_id,
                    "independent": payload.get("independent"),
                    "text": payload.get("text"),
                }
            )
        return {
            "record_id": record_id,
            "count": len(confirmations),
            "distinct_actors": len(actors),
            "confirmations": confirmations,
        }

    def calibration_report(self) -> dict[str, Any]:
        """§11.7: prediction calibration by agent/model/task class, over
        evaluated predictions only (payload.status is irrelevant — an
        evaluation with a recognized outcome is what makes a prediction
        evaluable)."""
        samples: dict[tuple[str, str, str], list[tuple[float, float]]] = {}
        for doc in self.store.iter_live_docs():
            if doc["record_type"] != "hypothesis":
                continue
            payload = doc.get("payload", {})
            evaluation = payload.get("evaluation")
            if not isinstance(evaluation, dict):
                continue
            outcome = evaluation.get("outcome")
            if outcome not in OUTCOME_VALUES:
                continue
            creator = doc.get("creator", {})
            key = (
                str(creator.get("agent_id") or creator.get("actor_id")),
                str(creator.get("model") or ""),
                str(payload.get("task_class") or ""),
            )
            confidence = float(doc.get("epistemics", {}).get("confidence") or 0.0)
            samples.setdefault(key, []).append(
                (confidence, OUTCOME_VALUE[outcome])
            )
        groups: dict[str, dict[str, Any]] = {}
        for (agent_id, model, task_class), values in samples.items():
            n = len(values)
            brier = sum((c - v) ** 2 for c, v in values) / n
            mean_confidence = sum(c for c, _ in values) / n
            hits = sum(1 for _, v in values if v == 1.0)
            misses = sum(1 for _, v in values if v == 0.0)
            groups[f"agent={agent_id}|model={model}|task_class={task_class}"] = {
                "count": n,
                "hits": hits,
                "misses": misses,
                "partials": n - hits - misses,
                "mean_confidence": round(mean_confidence, 6),
                "brier_score": round(brier, 6),
                "calibrated": brier < 0.25,
            }
        return {"groups": groups, "group_count": len(groups)}

    def feedback_analysis(self) -> dict[str, Any]:
        """§10.4: aggregate retrieval feedback signals with the
        popularity-bias guard.

        The analysis is read-only audit data: it reports signal counts,
        DISTINCT-actor counts, and per-record signal mixes — never a score.
        A record whose feedback volume is dominated by a single actor is
        flagged as a feedback-loop suspect (§10.4: "Protect against feedback
        loops and popularity bias"). Nothing in Synmory reads this — or the
        raw feedback table — into retrieval scoring, authority, confidence,
        or lifecycle (D-33).
        """
        stats = self.store.feedback_stats()
        per_signal: dict[str, dict[str, Any]] = {}
        for rec_id, entry in stats["records"].items():
            for pair, count in entry["actor_signals"].items():
                actor_id, signal = pair.split("::", 1)
                bucket = per_signal.setdefault(
                    signal, {"count": 0, "actors": set(), "records": set()}
                )
                bucket["count"] += count
                bucket["actors"].add(actor_id)
                bucket["records"].add(rec_id)
        signals: dict[str, dict[str, Any]] = {}
        for signal, bucket in sorted(per_signal.items()):
            total = bucket["count"]
            distinct = len(bucket["actors"])
            signals[signal] = {
                "count": total,
                "distinct_actors": distinct,
                "distinct_records": len(bucket["records"]),
                # 1.0 = every signal from a different actor (healthy);
                # near 0.0 = one actor spamming (loop suspect).
                "distinct_actor_ratio": (
                    round(distinct / total, 6) if total else None
                ),
            }
        per_record: dict[str, dict[str, Any]] = {}
        for rec_id, entry in sorted(stats["records"].items()):
            total = sum(entry["signals"].values())
            distinct_actors = {
                pair.split("::", 1)[0] for pair in entry["actor_signals"]
            }
            per_record[rec_id] = {
                "signals": entry["signals"],
                "total": total,
                "distinct_actors": len(distinct_actors),
                "loop_suspect": total >= 5 and len(distinct_actors) == 1,
            }
        unknown = sorted(
            set(per_signal) - set(FEEDBACK_SIGNALS)
        )
        return {
            "status": "ok",
            "generated_at": now_iso(),
            "total_rows": stats["total_rows"],
            "signals": signals,
            "records": per_record,
            "unknown_signals": unknown,
            "affects_ranking": False,
            "policy": (
                "feedback is audit data only; distinct-actor counts expose "
                "feedback loops; no signal enters retrieval scoring, "
                "authority, confidence, or lifecycle (D-33)"
            ),
        }

    def reflect(
        self,
        actor: Actor,
        query: str,
        *,
        limit: int = 5,
        create_derived: bool = False,
    ) -> dict[str, Any]:
        """§10.5: a separate synthesis operation over authorized memories.

        Returns an answer with supporting memory IDs, evidence, confidence,
        and unresolved conflicts. It never silently mutates canonical
        beliefs: with ``create_derived`` it may retain a derived ``reflective``
        record transcribing the supporting statements VERBATIM (explicit
        lineage, reproducibility exact, p47-reflect/1), but only when the
        evidence has no internal contradiction and only to agent-level
        authority. Otherwise it is pure.
        """
        if not actor.can("memory.search"):
            raise AuthorizationError("actor lacks memory.search")
        hits = self.search(actor, query, limit=limit)["results"]
        docs = [h["record"] for h in hits]
        support_ids = {doc["id"] for doc in docs}

        evidence = []
        for h in hits:
            doc = h["record"]
            evidence.append(
                {
                    "record_id": doc["id"],
                    "authority": (doc.get("epistemics") or {}).get("authority"),
                    "confidence": (doc.get("epistemics") or {}).get("confidence"),
                    "score": h["score"],
                    "statement": _reflect_statement(doc),
                    "contradictions": h.get("contradictions") or [],
                }
            )

        # Authority-weighted confidence: the evidence ladder weights each
        # record's own confidence; retrieval score is relevance, not truth.
        weighted = 0.0
        total_weight = 0.0
        for doc in docs:
            ep = doc.get("epistemics") or {}
            weight = authority_rules.RANK.get(ep.get("authority"), 0)
            weighted += weight * float(ep.get("confidence") or 0.0)
            total_weight += weight
        confidence = (
            round(weighted / total_weight, 4) if total_weight else 0.0
        )

        # Unresolved conflicts: contradicts edges where both sides are in the
        # supporting set are internal; edges to records outside it are
        # external (still unresolved, surfaced for the caller).
        conflicts: list[dict[str, Any]] = []
        seen_pairs: set[frozenset[str]] = set()
        for h in hits:
            doc = h["record"]
            for cid in h.get("contradictions") or []:
                if cid in support_ids:
                    pair = frozenset((doc["id"], cid))
                    if pair in seen_pairs:
                        continue
                    seen_pairs.add(pair)
                    conflicts.append(
                        {
                            "record_id": doc["id"],
                            "contradicting_id": cid,
                            "internal": True,
                        }
                    )
                else:
                    conflicts.append(
                        {
                            "record_id": doc["id"],
                            "contradicting_id": cid,
                            "internal": False,
                        }
                    )
        conflicts.sort(
            key=lambda c: (c["record_id"], c["contradicting_id"], not c["internal"])
        )

        # The answer is the verbatim statement of the most authoritative
        # supporting record (ladder rank, then score, then id).
        answer = ""
        if docs:
            top_doc = min(
                zip(docs, (h["score"] for h in hits)),
                key=lambda ds: (
                    -authority_rules.RANK.get(
                        (ds[0].get("epistemics") or {}).get("authority"), 0
                    ),
                    -ds[1],
                    ds[0]["id"],
                ),
            )[0]
            answer = _reflect_statement(top_doc)

        derived_id = None
        derived_reason = "not_requested"
        if create_derived:
            if not docs:
                derived_reason = "no_support"
            elif any(c["internal"] for c in conflicts):
                derived_reason = "unresolved_conflicts"
            else:
                statements: list[str] = []
                for doc in docs:
                    text = _reflect_statement(doc)
                    if text and text not in statements:
                        statements.append(text)
                result = self.retain(
                    actor,
                    "reflective",
                    {
                        "kind": "explanation",
                        "summary": " | ".join(statements),
                        "scope": query,
                        "source_refs": [doc["id"] for doc in docs],
                    },
                    derivation={
                        "reproducibility": "exact",
                        "pipeline_version": "p47-reflect/1",
                        "input_refs": [doc["id"] for doc in docs],
                    },
                    evidence_refs=[doc["id"] for doc in docs],
                )
                derived_id = result["id"]
                derived_reason = "created"

        return {
            "status": "ok",
            "query": query,
            "answer": answer,
            "confidence": confidence,
            "supporting_memory_ids": [doc["id"] for doc in docs],
            "evidence": evidence,
            "unresolved_conflicts": conflicts,
            "derived_record_id": derived_id,
            "derived_reason": derived_reason,
        }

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

    # --- bitemporal queries (P3-2, §7.4) ------------------------------------

    def as_of(
        self,
        actor: Actor,
        record_id: str,
        recorded_at: str,
        *,
        valid_at: str | None = None,
    ) -> dict[str, Any]:
        """Bitemporal as-of query.

        Returns the revision of this record that was current at record time
        ``recorded_at`` (transaction dimension), and — when ``valid_at`` is
        given — whether that revision's valid interval covered ``valid_at``
        (valid-time dimension). Read-only: earlier revisions keep their
        earlier valid intervals and evidence.
        """
        if not actor.can("memory.read"):
            raise AuthorizationError("actor lacks memory.read")
        row = self.store.get_record_row(record_id)
        if row is None:
            raise NotFound(f"memory {record_id} not found")
        root_id = str(row["root_id"])
        rev_doc = self.store.revision_as_of(root_id, recorded_at)
        if rev_doc is None:
            raise NotFound(
                f"memory {record_id} was not stored by {recorded_at!r}",
                recorded_at=recorded_at,
            )
        if not may_read(actor, rev_doc):
            raise NotFound(f"memory {record_id} not found")

        result: dict[str, Any] = {
            "id": rev_doc["id"],
            "revision": {
                "number": rev_doc["revision"]["number"],
                "stored_at": rev_doc["created_at"],
            },
            "record": rev_doc,
            # The five §7.4 time dimensions of the returned revision.
            "temporal": {
                "event_time": rev_doc.get("event_time"),
                "observed_at": rev_doc.get("observed_at"),
                "record_time": rev_doc["created_at"],
                "valid_from": rev_doc.get("valid_from"),
                "valid_until": rev_doc.get("valid_until"),
                "revision_time": rev_doc["updated_at"],
            },
        }
        if valid_at is not None:
            valid_from = rev_doc.get("valid_from")
            valid_until = rev_doc.get("valid_until")
            result["valid_at"] = {
                "requested": valid_at,
                "covered": (
                    (valid_from is None or valid_from <= valid_at)
                    and (valid_until is None or valid_at < valid_until)
                ),
            }
        return result

    def valid_at(self, actor: Actor, record_id: str, valid_at: str) -> dict[str, Any]:
        """The current revision, only if its valid interval covers ``valid_at``.

        Raises ``NotFound`` when the record does not exist, is not readable,
        or its valid interval does not cover the requested valid time.
        """
        if not actor.can("memory.read"):
            raise AuthorizationError("actor lacks memory.read")
        row = self.store.get_record_row(record_id)
        if row is None:
            raise NotFound(f"memory {record_id} not found")
        doc = self.store.get_record(record_id)
        if not may_read(actor, doc):
            raise NotFound(f"memory {record_id} not found")
        valid_from = doc.get("valid_from")
        valid_until = doc.get("valid_until")
        if not (
            (valid_from is None or valid_from <= valid_at)
            and (valid_until is None or valid_at < valid_until)
        ):
            raise NotFound(
                f"memory {record_id} is not valid at {valid_at!r}",
                valid_at=valid_at,
                valid_from=valid_from,
                valid_until=valid_until,
            )
        return {"id": doc["id"], "record": doc}

    # --- validation workflow (CM-19) --------------------------------------

    def validate(
        self,
        actor: Actor,
        record_id: str,
        action: str,
        *,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Run one evidence-validation action on a record.

        Moves ``epistemics.validation_state`` along the state machine,
        appends a ``<ts>:<action>:<actor_id>[:note]`` entry to
        ``epistemics.validation_events``, and records a
        ``memory_validate:<action>`` event — all in one transaction.

        Validation is a state transition, not a payload revision: the record
        id and revision number are unchanged and revision snapshots stay
        immutable. Requiring ``memory.review`` (human-only today) plus the
        self-review guard keeps agents from laundering their own output into
        "validated" status.
        """
        if not actor.can("memory.review"):
            raise AuthorizationError(
                f"actor {actor.id!r} lacks permission 'memory.review'"
            )
        doc = self.store.get_record(record_id)
        if doc is None or not may_read(actor, doc):
            raise NotFound(f"memory {record_id} not found")

        current = doc["epistemics"]["validation_state"]
        transition = next(
            (
                (verb, to)
                for (verb, to) in _VALIDATION_TRANSITIONS.get(current, ())
                if verb == action
            ),
            None,
        )
        if transition is None:
            raise ConflictError(
                f"cannot {action!r} a record in validation state {current!r}"
            )
        _, new_state = transition

        # Authority principle: an agent's own output is untrusted until an
        # authorized reviewer acts. Humans may review their own records.
        if actor.is_agent and doc.get("owner_id") == actor.id:
            raise AuthorityError(
                "an agent cannot validate or refute its own record; an "
                "authorized reviewer is required"
            )

        ts = now_iso()
        event_note = f"{ts}:{action}:{actor.id}"
        if note:
            event_note = f"{event_note}:{note}"
        doc["epistemics"]["validation_state"] = new_state
        doc["epistemics"]["validation_events"].append(event_note)
        doc["updated_at"] = ts
        doc["integrity"]["content_hash"] = content_hash(
            {key: value for key, value in doc.items() if key != "integrity"}
        )
        validate_record(doc)

        with self.store.transaction():
            self.store.update_record(doc, actor_id=actor.id)
            event = self.store.append_event(
                op=f"memory_validate:{action}",
                actor_id=actor.id,
                record_id=record_id,
                payload={"from": current, "to": new_state, "note": note},
            )
        return {
            "status": "transitioned",
            "id": record_id,
            "previous_state": current,
            "validation_state": new_state,
            "event_id": event["event_id"],
            "record": self.store.get_record(record_id),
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
            # Phase 3 (P3-5): the deletion surface (CM-24). ``pending`` is the
            # gap between "deleted" and "erased": ledger rows whose backups
            # still keep the record recoverable.
            "deletion": {
                "ledger_rows": len(self.store.deletion_rows()),
                "pending": self.pending_erasures(),
                "known_backups": [
                    {"backup_id": b.get("backup_id"), "taken": b.get("taken")}
                    for b in self.store.known_backups()
                ],
            },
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
