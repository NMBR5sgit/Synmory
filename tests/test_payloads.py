"""Phase 3 (P3-1): complete memory type schemas — payload contract tests.

Spec §7.2 requires a versioned schema per record type with required fields,
optional fields, allowed status values, temporal semantics, validation rules,
and migration behavior. These tests pin that contract:

* every one of the 23 record types has a payload schema and a valid
  envelope;
* the per-type content-key rule and status enums are enforced;
* the retain/revise path validates payloads (structured SchemaError);
* the envelope bump 1.0.0 → 1.1.0 is additive: 1.0.0 documents remain valid,
  unknown major versions are rejected, and records of the seven cognitive
  types declare ``synmory.cognitive.families``;
* payload schema export matches the module (no drift).
"""

from __future__ import annotations

import copy

import pytest
from jsonschema import Draft202012Validator

from synmory.core import MemoryCore
from synmory.errors import SchemaError, UnsupportedSchemaVersion
from synmory.identity import agent_actor
from synmory.payloads import (
    ALLOWED_SUBTYPES,
    COGNITIVE_RECORD_TYPES,
    PAYLOAD_SCHEMAS,
    STATUS_VALUES,
    content_keys,
    payload_schema_doc,
    validate_payload,
)
from synmory.schema import (
    RECORD_TYPES,
    SCHEMA_VERSION,
    MemoryRecord,
    assert_schema_compatible,
    validate_record,
)

# --- coverage and schema sanity ---------------------------------------------

def test_every_record_type_has_a_payload_schema() -> None:
    assert set(PAYLOAD_SCHEMAS) == RECORD_TYPES
    assert len(PAYLOAD_SCHEMAS) == 23


def test_cognitive_types_are_the_new_families() -> None:
    assert COGNITIVE_RECORD_TYPES == {
        "self_model",
        "reflective",
        "social",
        "environmental",
        "meta_memory",
        "negative",
        "creative",
    }
    assert COGNITIVE_RECORD_TYPES <= RECORD_TYPES


def test_payload_schemas_are_valid_json_schema() -> None:
    for name, schema in PAYLOAD_SCHEMAS.items():
        Draft202012Validator.check_schema(schema)
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is True


def test_allowed_subtypes_cover_every_type() -> None:
    assert set(ALLOWED_SUBTYPES) == RECORD_TYPES
    for name, subs in ALLOWED_SUBTYPES.items():
        assert None in subs, f"{name} must allow a null subtype"


def test_status_values_documented_per_type() -> None:
    for name, values in STATUS_VALUES.items():
        assert name in PAYLOAD_SCHEMAS
        assert all(v for v in values)


# --- minimal valid payload per type ------------------------------------------

VALID_PAYLOADS: dict[str, dict] = {
    "episodic": {"title": "t"},
    "semantic": {"text": "t"},
    "entity": {"name": "n"},
    "relationship": {"to_id": "id-1", "rel_type": "supports"},
    "procedure": {"title": "t", "steps": [{"action": "a"}]},
    "task_state": {"task_id": "t"},
    "observation": {"text": "t"},
    "hypothesis": {"text": "t"},
    "causal_explanation": {"effect": "e"},
    "goal": {"text": "t"},
    "decision": {"text": "t"},
    "review": {"text": "t"},
    "evidence": {"source": "s"},
    "mental_model": {"summary": "s"},
    "artifact": {"ref": "r"},
    "feedback": {"target_id": "t"},
    "self_model": {"capability": "c"},
    "reflective": {"text": "t"},
    "social": {"text": "t"},
    "environmental": {"text": "t"},
    "meta_memory": {"kind": "unknown", "target_id": "x"},
    "negative": {
        "status": "tested_and_failed",
        "method": "m",
        "error": "e",
        "evidence_refs": ["ref://x"],
    },
    "creative": {"text": "t"},
}


@pytest.mark.parametrize("record_type", sorted(VALID_PAYLOADS))
def test_valid_payload_passes(record_type: str) -> None:
    validate_payload(record_type, None, VALID_PAYLOADS[record_type])


@pytest.mark.parametrize("record_type", sorted(VALID_PAYLOADS))
def test_valid_payload_round_trips_envelope(tmp_path, record_type: str) -> None:
    core = MemoryCore.open(tmp_path)
    try:
        actor = agent_actor("agent:p3", namespaces=frozenset({"shared"}))
        result = core.retain(
            actor, record_type, dict(VALID_PAYLOADS[record_type]), namespace_id="shared"
        )
        assert result["status"] == "stored"
        doc = result["record"]
        # Re-validate the stored envelope + payload independently.
        validate_record(doc)
        validate_payload(
            doc["record_type"], doc.get("subtype"), doc["payload"]
        )
    finally:
        core.close()


@pytest.mark.parametrize("record_type", sorted(COGNITIVE_RECORD_TYPES))
def test_cognitive_types_declare_required_feature(tmp_path, record_type: str) -> None:
    core = MemoryCore.open(tmp_path)
    try:
        actor = agent_actor("agent:p3", namespaces=frozenset({"shared"}))
        result = core.retain(
            actor, record_type, dict(VALID_PAYLOADS[record_type]), namespace_id="shared"
        )
        assert "synmory.cognitive.families" in result["record"]["required_features"]
    finally:
        core.close()


# --- content-key and enum enforcement ----------------------------------------

@pytest.mark.parametrize(
    ("record_type", "payload"),
    [
        ("semantic", {"foo": "bar"}),
        ("episodic", {"unrelated": 1}),
        ("negative", {"status": "bogus", "method": "m"}),
        ("meta_memory", {"target_id": "x"}),  # kind is required
        ("goal", {"text": "t", "status": "bogus"}),
        ("hypothesis", {"text": "t", "status": "bogus"}),
        ("decision", {"text": "t", "option": "bogus"}),
        ("review", {"text": "t", "verdict": "bogus"}),
        ("feedback", {"target_id": "t", "signal": "bogus"}),
        ("self_model", {"capability": None, "kind": "bogus"}),
        ("relationship", {"rel_type": "supports"}),  # to_id required
    ],
)
def test_invalid_payload_rejected(record_type: str, payload: dict) -> None:
    with pytest.raises(SchemaError) as exc:
        validate_payload(record_type, None, payload)
    assert exc.value.code == "schema_error"


def test_missing_content_error_lists_accepted_keys() -> None:
    with pytest.raises(SchemaError) as exc:
        validate_payload("semantic", None, {"foo": "bar"})
    assert "text" in exc.value.message
    assert exc.value.detail.get("accepted_content_keys")


def test_unknown_record_type_rejected() -> None:
    with pytest.raises(SchemaError):
        validate_payload("not_a_type", None, {"text": "t"})


def test_subtype_enforced_per_type() -> None:
    with pytest.raises(SchemaError):
        validate_payload("semantic", "skill", {"text": "t"})
    validate_payload("procedure", "skill", {"title": "t", "steps": []})
    validate_payload("review", "evaluation", {"resolution": "pending"})


def test_status_values_match_schema_enums() -> None:
    for name, values in STATUS_VALUES.items():
        schema = PAYLOAD_SCHEMAS[name]
        for value in values:
            # A payload carrying the status value must validate.
            payload = dict(VALID_PAYLOADS[name])
            field = {
                "goal": "status",
                "hypothesis": "status",
                "negative": "status",
                "decision": "option",
                "review": "verdict",
                "feedback": "signal",
                "meta_memory": "kind",
                "self_model": "kind",
                "reflective": "kind",
                "social": "kind",
                "environmental": "kind",
                "creative": "kind",
            }[name]
            payload[field] = value
            validate_payload(name, None, payload)


def test_content_keys_are_exportable() -> None:
    keys = content_keys("semantic")
    assert "text" in keys and "statement" in keys
    assert content_keys("meta_memory") == ("kind",)


# --- retain / revise integration ---------------------------------------------

def test_retain_rejects_payload_without_content(tmp_path) -> None:
    core = MemoryCore.open(tmp_path)
    try:
        actor = agent_actor("agent:p3", namespaces=frozenset({"shared"}))
        with pytest.raises(SchemaError):
            core.retain(
                actor, "semantic", {"foo": "bar"}, namespace_id="shared"
            )
    finally:
        core.close()


def test_revise_rejects_contract_breaking_patch(tmp_path) -> None:
    core = MemoryCore.open(tmp_path)
    try:
        actor = agent_actor("agent:p3", namespaces=frozenset({"shared"}))
        stored = core.retain(
            actor, "goal", {"text": "ship it"}, namespace_id="shared"
        )
        with pytest.raises(SchemaError):
            core.revise(actor, stored["id"], patch={"status": "bogus"})
        # A valid patch still revises.
        revised = core.revise(
            actor, stored["id"], patch={"status": "completed"}, reason="done"
        )
        assert revised["status"] == "revised"
        assert revised["record"]["payload"]["status"] == "completed"
    finally:
        core.close()


def test_historical_payloads_still_validate() -> None:
    # The pre-Phase-3 corpus used heterogeneous content keys; they remain
    # legal (the anyOf contract).
    validate_payload("episodic", None, {"title": "clean", "note": "x"})
    validate_payload("semantic", None, {"statement": "fact"})
    validate_payload(
        "procedure",
        "skill",
        {"title": "t", "steps": [{"action": "a"}], "expected_result": "r"},
    )
    validate_payload(
        "review",
        "evaluation",
        {
            "op_id": "op-1",
            "seq": 3,
            "patch": {"a": 1},
            "payload": {"b": 2},
            "resolution": "pending_review",
        },
    )
    validate_payload("evidence", None, {"title": "proof"})


# --- envelope versioning and migration behavior ------------------------------

def test_envelope_version_is_1_1_0() -> None:
    assert SCHEMA_VERSION == "1.1.0"


def test_1_0_0_document_remains_valid() -> None:
    doc = MemoryRecord(
        id="0198a5f2-0000-7000-8000-000000000001",
        record_type="semantic",
        namespace_id="shared",
        payload={"statement": "old world"},
        owner_id="human:owner",
        creator={"actor_id": "human:owner", "kind": "human"},
        provenance={"actor_id": "human:owner", "operation_id": "op-0"},
        epistemics={
            "claim_type": "factual",
            "confidence": 0.9,
            "authority": "established",
            "validation_state": "validated",
        },
        schema_version="1.0.0",
        schema_uri="https://schemas.synmory.dev/synmory/record-envelope/1.0.0.json",
    ).to_dict()
    # Strip the 1.1.0 `derivation` key entirely to reconstruct a true 1.0.0
    # shape, rehash, and prove it validates under 1.1.0.
    del doc["derivation"]
    from synmory.canonical import content_hash

    body = {key: value for key, value in doc.items() if key != "integrity"}
    doc["integrity"] = {
        "content_hash": content_hash(body),
        "previous_hash": None,
        "event_ids": [],
    }
    assert "derivation" not in doc
    validate_record(doc, check_compat=False)
    assert_schema_compatible("1.0.0", [])


def test_unknown_major_version_rejected() -> None:
    with pytest.raises(UnsupportedSchemaVersion):
        assert_schema_compatible("2.0.0", [])


def test_derivation_block_validates() -> None:
    doc = MemoryRecord(
        id="0198a5f2-0000-7000-8000-000000000002",
        record_type="mental_model",
        namespace_id="shared",
        payload={"summary": "s"},
        owner_id="human:owner",
        creator={"actor_id": "human:owner", "kind": "human"},
        provenance={"actor_id": "human:owner", "operation_id": "op-1"},
        epistemics={
            "claim_type": "evaluative",
            "confidence": 0.7,
            "authority": "agent_observed",
            "validation_state": "unvalidated",
        },
        derivation={
            "reproducibility": "exact",
            "pipeline": "consolidate",
            "pipeline_version": "3.0",
            "input_refs": ["ref-1"],
            "source_fingerprint": "fp-1",
        },
    ).to_dict()
    validate_record(doc)
    # The hash covers the derivation block: mutating it invalidates the doc.
    tampered = copy.deepcopy(doc)
    tampered["derivation"]["reproducibility"] = "lost"
    with pytest.raises(SchemaError):
        validate_record(tampered)


def test_new_records_default_to_null_derivation() -> None:
    record = MemoryRecord(
        id="0198a5f2-0000-7000-8000-000000000003",
        record_type="semantic",
        namespace_id="shared",
        payload={"text": "t"},
        owner_id="human:owner",
        creator={"actor_id": "human:owner", "kind": "human"},
        provenance={"actor_id": "human:owner", "operation_id": "op-2"},
        epistemics={
            "claim_type": "factual",
            "confidence": 0.5,
            "authority": "agent_observed",
            "validation_state": "unvalidated",
        },
    )
    doc = record.to_dict()
    assert doc["derivation"] is None
    validate_record(doc)
    # Round-trip preserves the field.
    back = MemoryRecord.from_dict(doc)
    assert back.derivation is None
    assert back.to_dict()["derivation"] is None


# --- export ------------------------------------------------------------------

def test_payload_schema_docs_carry_ids() -> None:
    doc = payload_schema_doc("negative")
    assert doc["$id"].endswith(f"negative/{SCHEMA_VERSION}.json")
    assert doc["required"] == ["status"]


def test_exported_payload_schemas_match_module() -> None:
    from synmory.payloads import all_payload_schema_docs

    docs = all_payload_schema_docs()
    assert set(docs) == RECORD_TYPES
    for name, doc in docs.items():
        base = {k: v for k, v in doc.items() if k != "$id"}
        assert base == PAYLOAD_SCHEMAS[name]
