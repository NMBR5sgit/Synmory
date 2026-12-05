"""Phase 1.0 falsification slice as an executed test."""

from __future__ import annotations

from pathlib import Path

from conftest import procedure_payload  # noqa: F401  (documents fixture shape)
from synmory.demo import run_demo
from synmory.outbox import Outbox


def test_agent_a_to_agent_b_procedure(core, agent_a, agent_b, tmp_path: Path) -> None:
    with Outbox(tmp_path / "outbox.db", "e2e-client") as outbox:
        result = run_demo(core, agent_a=agent_a, agent_b=agent_b, outbox=outbox)
    failed = [item for item in result["checks"] if not item["passed"]]
    assert result["passed"] is True, failed
    assert len(result["checks"]) >= 18
    assert result["context_preview"]
