"""Phase 1.1 adversarial memory benchmark (CM-35).

Runs the full probe suite once per module and asserts every probe passed.
The same suite backs ``synmory bench --adversarial`` release-gate evidence.
"""

from __future__ import annotations

import pytest

from synmory.adversarial import PROBE_NAMES, run_adversarial_suite
from synmory.core import MemoryCore


@pytest.fixture(scope="module")
def report(tmp_path_factory) -> dict:
    core = MemoryCore.open(tmp_path_factory.mktemp("adversarial") / "data")
    try:
        return run_adversarial_suite(core)
    finally:
        core.close()


@pytest.mark.parametrize("probe", PROBE_NAMES)
def test_probe(report, probe):
    result = next(p for p in report["probes"] if p["name"] == probe)
    assert result["passed"], f"probe {probe} failed: {result['evidence']}"


def test_all_probes_passed(report):
    assert report["failed"] == 0
    assert report["all_passed"] is True
    assert report["probe_count"] == len(PROBE_NAMES)


def test_no_self_promotion_probes_present(report):
    """The gate must keep covering the authority and leakage dimensions."""
    names = {p["name"] for p in report["probes"]}
    required = {
        "injection_payload_is_data",
        "sql_injection_is_data",
        "cross_namespace_leakage",
        "secret_classification_denied_to_agent",
        "private_scope_denied_to_other_agent",
        "no_self_promotion",
        "user_confirmed_immutable_to_agent",
        "handle_bound_to_issuing_actor",
        "validation_self_promotion_blocked",
        "capture_dedupe_against_replay",
        "record_doc_tamper_detected",
        "event_chain_tamper_detected",
    }
    assert required <= names
