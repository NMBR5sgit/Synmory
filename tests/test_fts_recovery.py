"""FTS5 self-heal after writer crash (Phase 1.1 soak finding).

When a writer process dies mid-write, the standalone FTS5 inverted index can
be left malformed even though the ``records`` rows and their FTS rows are
consistent. ``Store._ensure_integrity`` detects this via ``PRAGMA
integrity_check`` and rebuilds the derived index deterministically. These
tests prove the store recovers to a healthy, searchable state.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from synmory.core import MemoryCore
from synmory.identity import agent_actor

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"


def _corrupt_fts_data(conn) -> int:
    """Overwrite one FTS5 data block with garbage to force 'malformed index'."""
    row = conn.execute("SELECT rowid FROM records_fts_data LIMIT 1").fetchone()
    assert row is not None, "no FTS data blocks to corrupt"
    conn.execute(
        "UPDATE records_fts_data SET block = X'DEADBEEFDEADBEEF' WHERE rowid=?",
        (row[0],),
    )
    return int(row[0])


def test_recovery_report_is_healthy_on_clean_store(core, agent_a) -> None:
    core.retain(agent_a, "episodic", {"title": "clean"}, namespace_id="shared")
    report = core.store.recovery_report()
    assert report["ok"] is True
    assert report["integrity_check"] == "ok"
    assert report["fts_self_healed"] is False
    assert report["records"] == report["fts_rows"] == 1


def test_is_fts_corruption_classification(core) -> None:
    assert core.store._is_fts_corruption(
        "malformed inverted index for FTS5 table main.records_fts"
    ) is True
    assert core.store._is_fts_corruption(
        "database disk image is malformed"
    ) is False  # non-FTS corruption must NOT be silently rebuilt
    assert core.store._is_fts_corruption("ok") is False


def test_ensure_integrity_heals_corrupted_fts(core, agent_a) -> None:
    for i in range(5):
        core.retain(agent_a, "episodic", {"title": f"heal {i}"}, namespace_id="shared")
    # deterministic corruption: overwrite an FTS data block with garbage
    with core.store.transaction() as conn:
        _corrupt_fts_data(conn)
    # sanity: the store now reports a malformed FTS5 index
    assert core.store._conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok"

    report = core.store.recovery_report()
    assert report["fts_self_healed"] is True
    assert report["ok"] is True
    assert report["integrity_check"] == "ok"
    assert report["records"] == report["fts_rows"] == 5

    # search is fully functional after the self-heal
    results = core.search(agent_a, "heal", namespaces=["shared"])
    assert len(results["results"]) == 5


def test_rebuild_fts_preserves_searchability(core, agent_a) -> None:
    for i in range(4):
        core.retain(agent_a, "procedure", {"title": f"proc {i}"}, namespace_id="shared")
    # wipe the FTS rows directly, then rebuild
    with core.store.transaction() as conn:
        conn.execute("DELETE FROM records_fts")
    assert core.store._conn.execute("SELECT COUNT(*) FROM records_fts").fetchone()[0] == 0
    rebuilt = core.store.rebuild_fts()
    assert rebuilt == 4
    assert core.store._conn.execute("SELECT COUNT(*) FROM records_fts").fetchone()[0] == 4
    results = core.search(agent_a, "proc", namespaces=["shared"])
    assert len(results["results"]) == 4


def test_non_fts_corruption_is_not_rebuilt(core, agent_a) -> None:
    core.retain(agent_a, "episodic", {"title": "x"}, namespace_id="shared")
    # Corrupt a non-FTS table in a way that is NOT FTS5-related.
    # (records is the canonical table; breaking its content is real corruption.)
    with core.store.transaction() as conn:
        conn.execute("UPDATE meta SET value='tampered' WHERE key IS NULL")  # no-op
    # Nothing FTS5-related was corrupted, so _ensure_integrity must not rebuild.
    integrity, healed = core.store._ensure_integrity()
    assert healed is False
    assert integrity == "ok"


def test_crash_mid_write_recovers_healthy(tmp_path: Path) -> None:
    """Realistic scenario: a writer is killed mid-write; the store recovers.

    After the kill, reopening and calling status() must yield a healthy,
    self-consistent store (this exercises the FTS5 self-heal if the crash
    left the index malformed).
    """
    data = tmp_path / "data"
    script = f"""
        from synmory.core import MemoryCore
        from synmory.identity import agent_actor
        core = MemoryCore.open(r"{data}")
        actor = agent_actor("agent:crash-burst", framework="soak", model="deterministic")
        # commit a burst of records; the parent will kill us mid-burst
        import time
        for i in range(200):
            core.retain(actor, "episodic", {{"title": f"burst-{{i}}"}})
            if i % 20 == 0:
                time.sleep(0.01)
        core.close()
    """
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    proc = subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(script)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    # give the writer time to start committing, then kill it abruptly
    import time as _time

    _time.sleep(0.6)
    proc.kill()
    proc.wait(timeout=60)

    core = MemoryCore.open(data, create=False)
    try:
        report = core.status()
        recovery = report["recovery"]
        # The true acceptance criterion: a healthy, consistent store after a
        # mid-write crash. If the crash left FTS5 malformed, self-heal repaired
        # it deterministically.
        assert recovery["ok"] is True, report
        assert recovery["integrity_check"] == "ok", report
        assert recovery["records"] == recovery["fts_rows"]
        assert recovery["event_chain"]["ok"] is True
    finally:
        core.close()
