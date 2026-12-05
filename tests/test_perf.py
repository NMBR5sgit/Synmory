"""Provisional Phase 1 performance budgets.

A failing result is a real signal, not flakiness to hide: the measured number
is reported in the assertion message so it can be recorded in
docs/benchmarks.md. The reference profile is the machine that runs the test.
"""

from __future__ import annotations

import pytest

from synmory.bench import percentile, run_bench
from synmory.core import MemoryCore
from synmory.identity import agent_actor


@pytest.mark.slow
def test_phase_1_budgets(tmp_path) -> None:
    core = MemoryCore.open(tmp_path / "bench")
    try:
        result = run_bench(
            core,
            agent_actor(
                "agent:bench",
                framework="pytest",
                namespaces=frozenset({"shared", "bench"}),
            ),
            iterations=20,
        )
    finally:
        core.close()
    assert result["retain"]["count"] == 20
    assert result["context"]["count"] == 20
    assert result["retain"]["p95_ms"] < 50.0, result["retain"]
    assert result["context"]["p95_ms"] < 300.0, result["context"]


def test_percentile_helper() -> None:
    values = [float(n) for n in range(1, 101)]
    assert percentile(values, 0.50) == 50.0
    assert percentile(values, 0.95) == 95.0
    assert percentile(values, 0.99) == 99.0
    assert percentile([], 0.95) == 0.0
