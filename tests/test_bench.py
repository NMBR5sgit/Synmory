"""P7-1: full operation-matrix benchmark (§20 Phase 7).

Structural and reproducibility tests only — the benchmark must never assert
a latency target in CI, because targets are advisory on this volume
(ADR-0004). Every number is measured by the run itself.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.bench import percentile, run_bench, run_full_bench
from synmory.errors import StorageError
from synmory.identity import agent_actor

OPS = ("retain", "search", "context", "get", "history", "relate", "revise")


def _bench_actor() -> "agent_actor":
    return agent_actor(
        "agent:bench",
        framework="pytest",
        namespaces=frozenset({"shared", "bench"}),
    )


def test_percentile_and_summary_basic() -> None:
    values = [float(i) for i in range(1, 101)]  # 1..100
    assert percentile(values, 0.50) == 50.0
    assert percentile(values, 0.95) == 95.0
    assert percentile(values, 0.99) == 99.0
    assert percentile(values, 1.00) == 100.0
    assert percentile([], 0.95) == 0.0


def test_run_bench_still_reports_two_ops(core) -> None:
    actor = _bench_actor()
    result = run_bench(core, actor, iterations=5)
    assert result["measured"] is True
    assert result["retain"]["count"] == 5
    assert result["context"]["count"] == 5
    for block in (result["retain"], result["context"]):
        for key in ("p50_ms", "p95_ms", "p99_ms", "max_ms", "count"):
            assert key in block


def test_run_full_bench_structure(core) -> None:
    actor = _bench_actor()
    result = run_full_bench(core, actor, corpus_size=12, iterations=4)

    assert result["measured"] is True
    assert result["bench"] == "full"

    corpus = result["corpus"]
    assert corpus["size"] == 12
    assert sum(corpus["record_types"].values()) == 12
    assert corpus["build_retain"]["count"] == 12
    # 12 corpus + 4 retain ops = 16 live records
    assert corpus["live_records_after"] == 16
    # every relate op adds one edge row
    assert corpus["relation_rows_after"] == 4

    for op in OPS:
        block = result["operations"][op]
        assert block["count"] == 4
        for key in ("p50_ms", "p95_ms", "p99_ms", "max_ms",
                    "throughput_ops_per_s"):
            assert key in block
        assert block["throughput_ops_per_s"] > 0

    profile = result["profile"]
    for key in ("platform", "python", "sqlite", "data_dir", "journal_mode"):
        assert key in profile
    assert profile["journal_mode"].lower() in ("wal", "memory")


def test_run_full_bench_search_finds_corpus(core) -> None:
    actor = _bench_actor()
    run_full_bench(core, actor, corpus_size=9, iterations=3)
    hits = core.search(
        actor, "nightly drain window", namespaces=["bench"], limit=5
    )
    assert len(hits["results"]) >= 1


def test_cli_bench_full(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from synmory import cli

    root = tmp_path / "data"
    rc = cli.main(
        [
            "bench", "--full", "--data-dir", str(root),
            "--corpus", "6", "--iterations", "3",
        ]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["bench"] == "full"
    for op in OPS:
        assert body["operations"][op]["count"] == 3
    published = Path(body["published_json"])
    assert published.is_file()
    on_disk = json.loads(published.read_text(encoding="utf-8"))
    assert on_disk["corpus"]["size"] == 6
    # the store is under <data_dir>/bench/full
    assert (tmp_path / "data" / "bench" / "full" / "database" / "synmory.db").is_file()


# --- P7-1 loaded mode: benchmark an already-populated store ----------------


def _seed_loaded_store(core, actor) -> tuple[str, str]:
    """Seed a populated store: 4 readable records + 1 private record."""
    seed_ids = []
    for i in range(3):
        rec = core.retain(
            actor,
            "semantic",
            {"text": f"zzqx loaded seed fact {i}: the drain window sync stalled."},
            namespace_id="shared",
        )
        seed_ids.append(rec["id"])
    rec = core.retain(
        actor,
        "procedure",
        {
            "title": "Safely restart the Synmory MCP server",
            "steps": [{"action": "stop the client session"}],
            "tags": ["restart"],
        },
        namespace_id="shared",
    )
    seed_ids.append(rec["id"])
    # A private record owned by another actor: live but NOT readable by the
    # bench actor, so it must be excluded from read targets.
    other = agent_actor(
        "agent:other", framework="pytest", namespaces=frozenset({"shared"})
    )
    core.retain(
        other,
        "semantic",
        {"text": "private record that the bench actor must not read"},
        namespace_id="shared",
        access_scope="private",
    )
    return seed_ids[0], rec["id"]


def test_run_loaded_bench_structure(core) -> None:
    actor = _bench_actor()
    first_seed_id, _procedure_id = _seed_loaded_store(core, actor)
    before_text = core.get(actor, first_seed_id)["record"]["payload"]["text"]

    result = run_full_bench(core, actor, corpus_size=None, iterations=4)

    assert result["measured"] is True
    assert result["bench"] == "full-loaded"

    store = result["store"]
    # 4 readable + 1 private live record before the run
    assert store["live_records_before"] == 5
    assert store["readable_records"] == 4
    assert isinstance(store["search_query"], str) and store["search_query"]
    # 4 (setup pairs x2) + 4 (retain ops) new bench records after the run
    assert store["live_records_after"] == 5 + 8 + 4
    # one supports edge per iteration
    assert store["relation_rows_after"] == 4

    for op in OPS:
        block = result["operations"][op]
        assert block["count"] == 4
        for key in ("p50_ms", "p95_ms", "p99_ms", "max_ms",
                    "throughput_ops_per_s"):
            assert key in block
        assert block["throughput_ops_per_s"] > 0

    # Pre-existing data is never mutated: the seed record text is intact.
    after_text = core.get(actor, first_seed_id)["record"]["payload"]["text"]
    assert after_text == before_text


def test_run_loaded_bench_query_derived(core) -> None:
    actor = _bench_actor()
    core.retain(
        actor,
        "semantic",
        {"text": "zzqx unique token benchmark corpus probe of the loaded store"},
        namespace_id="shared",
    )
    result = run_full_bench(core, actor, corpus_size=None, iterations=2)
    # First significant words (>=4 chars) of the earliest live record.
    assert result["store"]["search_query"] == "zzqx unique token benchmark"


def test_run_loaded_bench_requires_populated_store(core) -> None:
    actor = _bench_actor()
    with pytest.raises(StorageError):
        run_full_bench(core, actor, corpus_size=None, iterations=4)


def test_cli_bench_loaded(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from synmory import cli
    from synmory.core import MemoryCore

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    actor = _bench_actor()
    for i in range(3):
        core.retain(
            actor,
            "semantic",
            {"text": f"zzqx cli loaded seed {i} for the full bench."},
            namespace_id="shared",
        )
    core.close()

    rc = cli.main(
        [
            "bench", "--full", "--loaded", "--data-dir", str(root),
            "--iterations", "3",
        ]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["bench"] == "full-loaded"
    for op in OPS:
        assert body["operations"][op]["count"] == 3
    # 3 seed records live before the run
    assert body["store"]["live_records_before"] == 3
    published = Path(body["published_json"])
    assert published.is_file()
    on_disk = json.loads(published.read_text(encoding="utf-8"))
    # "cli" is 3 chars, so the derived query skips it (tokens >= 4 chars)
    assert on_disk["store"]["search_query"] == "zzqx loaded seed full"
    # the benchmarked store is the data dir itself (bench/ only holds the JSON)
    assert (root / "database" / "synmory.db").is_file()
    assert (root / "bench" / "loaded-benchmark.json").is_file()
    # original seed records survive the run, unmutated
    core2 = MemoryCore.open(root, create=False)
    try:
        hits = core2.search(actor, "zzqx cli loaded seed", limit=5)
        assert len(hits["results"]) >= 3
    finally:
        core2.close()
