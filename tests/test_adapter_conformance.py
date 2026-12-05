"""Phase 5 (P5-2, §20): adapter SDK onboarding + conformance suite.

Covers: onboarding bundles for every framework (valid descriptor, 4-step
verification checklist, pending status), the six-check conformance suite
(startup, tool surface, offline mode, retry/idempotency, schema
compatibility, identity persistence across restart), broken-descriptor
handling, and the CLI adapter commands.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.adapter import (
    ADAPTER_FRAMEWORKS,
    ADAPTER_SCHEMA_VERSION,
    EXPECTED_TOOLS,
    build_descriptor,
    onboarding_bundle,
    run_conformance,
    validate_descriptor,
)
from synmory.schema import SCHEMA_URI

CHECK_NAMES = (
    "startup",
    "tool_surface",
    "offline_mode",
    "retry_idempotency",
    "schema_compatibility",
    "identity_persistence",
)


@pytest.mark.parametrize("framework", ADAPTER_FRAMEWORKS)
def test_onboarding_bundle_valid_for_every_framework(
    framework: str, tmp_path: Path
) -> None:
    bundle = onboarding_bundle(
        framework, tmp_path / "data", agent_id=f"agent:{framework}", namespaces="shared"
    )
    assert bundle["schema"] == ADAPTER_SCHEMA_VERSION
    assert bundle["framework"] == framework
    assert validate_descriptor(bundle["descriptor"]) == []
    steps = bundle["verification_checklist"]
    assert len(steps) == 4
    assert [s["step"] for s in steps] == [1, 2, 3, 4]
    assert all(s["done"] is False for s in steps)
    assert bundle["status"] == "pending"


def test_onboarding_bundle_checklist_walks_to_conformance(tmp_path: Path) -> None:
    bundle = onboarding_bundle(
        "codex", tmp_path / "data", agent_id="agent:cli", namespaces="shared"
    )
    steps = {s["step"]: s["action"] for s in bundle["verification_checklist"]}
    # step 3 verifies identity, step 4 runs the conformance suite
    assert "memory_status" in steps[3]
    assert "agent:cli" in steps[3]
    assert "codex" in steps[3]
    assert "synmory adapter conform" in steps[4]
    assert "--agent-id agent:cli" in steps[4]
    # the descriptor carries the codex TOML fragment the installer applies
    assert bundle["descriptor"]["client_hint"]["config_path"] == (
        "~/.codex/config.toml"
    )


def test_conformance_full_pass(tmp_path: Path) -> None:
    doc = build_descriptor(
        "generic", tmp_path / "data", agent_id="agent:conform", namespaces="shared"
    )
    report = run_conformance(doc, timeout=90)
    assert report["ok"] is True
    for name in CHECK_NAMES:
        assert report["checks"][name]["ok"] is True, name
    # tool surface is exactly the 13 canonical tools
    surface = report["checks"]["tool_surface"]
    assert surface["tools"] == sorted(EXPECTED_TOOLS)
    assert surface["missing"] == []
    assert surface["unexpected"] == []
    # offline mode: a full local round trip, no network involved
    offline = report["checks"]["offline_mode"]
    assert offline["network_required"] is False
    assert offline["search_found_probe"] is True
    # retry/idempotency: stored then duplicate, same id
    idem = report["checks"]["retry_idempotency"]
    assert idem["first_status"] == "stored"
    assert idem["retry_status"] == "duplicate"
    assert idem["same_id"] is True
    # schema compatibility: current envelope version + structured errors
    schema = report["checks"]["schema_compatibility"]
    assert schema["schema_uri"] == SCHEMA_URI
    assert schema["bad_type_code"] == "schema_error"
    assert schema["bad_payload_code"] == "schema_error"
    # identity persistence: same identity after restart, probe still readable
    identity = report["checks"]["identity_persistence"]
    assert identity["identity"]["actor_id"] == "agent:conform"
    assert identity["identity"]["framework"] == "generic"
    assert identity["probe_found_after_restart"] is True


def test_conformance_is_rerunnable_on_the_same_root(tmp_path: Path) -> None:
    doc = build_descriptor(
        "generic", tmp_path / "data", agent_id="agent:repeat", namespaces="shared"
    )
    first = run_conformance(doc, timeout=90)
    second = run_conformance(doc, timeout=90)
    assert first["ok"] is True
    assert second["ok"] is True


def test_conformance_reports_broken_descriptor(tmp_path: Path) -> None:
    doc = build_descriptor(
        "generic", tmp_path / "data", agent_id="agent:bad", namespaces="shared"
    )
    doc["schema"] = "broken"
    report = run_conformance(doc, timeout=30)
    assert report["ok"] is False
    assert "validation failed" in report["error"]
    assert report["problems"]


def test_conformance_reports_unbootable_server(tmp_path: Path) -> None:
    doc = build_descriptor(
        "generic", tmp_path / "data", agent_id="agent:dead", namespaces="shared"
    )
    # point the command at a nonexistent interpreter
    doc["server"]["command"][0] = "definitely-not-an-interpreter"
    report = run_conformance(doc, timeout=30)
    assert report["ok"] is False
    assert report["checks"] == {}
    assert report["error"]


def test_cli_adapter_onboard(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from synmory import cli

    out = tmp_path / "bundle.json"
    rc = cli.main(
        [
            "adapter",
            "onboard",
            "--data-dir",
            str(tmp_path / "data"),
            "--agent-id",
            "agent:cli",
            "--framework",
            "generic",
            "--write",
            str(out),
        ]
    )
    assert rc == 0
    emitted = json.loads(capsys.readouterr().out)
    assert emitted["status"] == "pending"
    on_disk = json.loads(out.read_text(encoding="utf-8"))
    assert on_disk == emitted


def test_cli_adapter_conform(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from synmory import cli

    rc = cli.main(
        [
            "adapter",
            "conform",
            "--data-dir",
            str(tmp_path / "data"),
            "--agent-id",
            "agent:cli",
            "--timeout",
            "90",
        ]
    )
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True
    assert all(report["checks"][name]["ok"] for name in CHECK_NAMES)
