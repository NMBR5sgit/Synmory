"""Tests for the host-hook memory CLI surface: ``synmory recall`` / ``synmory retain``.

These two subcommands exist so host plugins (e.g. the OpenCode auto-memory
plugin) can retrieve and store memories without speaking MCP. They must be
read-only where claimed, idempotent on retry, and emit machine-readable JSON.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest


@pytest.fixture()
def store(tmp_path: Path):
    from synmory.core import MemoryCore

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    yield root, core
    core.close()


def _run(argv: list[str], capsys: pytest.CaptureFixture, stdin: str | None = None):
    import sys

    from synmory import cli

    old_stdin = sys.stdin
    if stdin is not None:
        sys.stdin = io.StringIO(stdin)
    try:
        rc = cli.main(argv)
    finally:
        sys.stdin = old_stdin
    out = capsys.readouterr()
    return rc, out.out, out.err


def test_recall_search_returns_results(store, capsys) -> None:
    root, core = store
    from synmory.identity import agent_actor

    actor = agent_actor("agent:writer", framework="pytest")
    core.retain(
        actor,
        "semantic",
        {"statement": "the recall subcommand returns ranked hits"},
        confidence=0.9,
    )

    rc, out, err = _run(
        [
            "recall",
            "--data-dir", str(root),
            "--query", "recall subcommand ranked hits",
            "--mode", "search",
            "--limit", "3",
            "--agent-id", "agent:reader",
        ],
        capsys,
    )
    assert rc == 0, err
    body = json.loads(out)
    assert body["ok"] is True
    assert body["results"], "expected at least one hit"
    statements = [
        hit["record"]["payload"].get("statement") for hit in body["results"]
    ]
    assert "the recall subcommand returns ranked hits" in statements


def test_recall_context_mode(store, capsys) -> None:
    root, core = store
    from synmory.identity import agent_actor

    core.retain(
        agent_actor("agent:writer", framework="pytest"),
        "episodic",
        {"summary": "the plugin flushes memories on a timer"},
    )

    rc, out, err = _run(
        [
            "recall",
            "--data-dir", str(root),
            "--query", "plugin flushes memories timer",
            "--mode", "context",
            "--agent-id", "agent:reader",
        ],
        capsys,
    )
    assert rc == 0, err
    body = json.loads(out)
    assert body["ok"] is True
    # context mode returns a bounded context block rather than ranked hits
    assert "context" in body and "items" in body
    assert "MEMORY CONTEXT" in body["context"]


def test_recall_reads_query_from_stdin(store, capsys) -> None:
    root, _core = store
    rc, out, err = _run(
        ["recall", "--data-dir", str(root), "--stdin", "--agent-id", "agent:reader"],
        capsys,
        stdin="how does the retain flush work?\n",
    )
    assert rc == 0, err
    body = json.loads(out)
    assert body["ok"] is True


def test_recall_empty_query_fails(store, capsys) -> None:
    root, _core = store
    rc, _out, err = _run(
        ["recall", "--data-dir", str(root), "--query", "   ", "--agent-id", "agent:r"],
        capsys,
    )
    assert rc == 2
    assert "empty" in err


def test_retain_statement_form_stores(store, capsys) -> None:
    root, _core = store
    rc, out, err = _run(
        [
            "retain",
            "--data-dir", str(root),
            "--record-type", "semantic",
            "--statement", "the interval is chosen by the user at install time",
            "--agent-id", "agent:hook",
            "--confidence", "0.7",
        ],
        capsys,
    )
    assert rc == 0, err
    body = json.loads(out)
    assert body["ok"] is True
    assert body["retained"] == 1
    assert body["results"][0]["status"] == "stored"


def test_retain_batch_stdin_idempotent(store, capsys) -> None:
    root, _core = store
    batch = json.dumps(
        [
            {
                "record_type": "episodic",
                "payload": {"summary": "digest of session work"},
                "idempotency_key": "flush-001",
            },
            {
                "record_type": "semantic",
                "payload": {"statement": "auto-retain runs on a time interval"},
                "idempotency_key": "flush-002",
            },
        ]
    )
    argv = ["retain", "--data-dir", str(root), "--stdin", "--agent-id", "agent:hook"]

    rc, out, err = _run(argv, capsys, stdin=batch)
    assert rc == 0, err
    body = json.loads(out)
    assert body["retained"] == 2 and body["duplicates"] == 0

    # retrying the same flush must not duplicate anything
    rc, out, err = _run(argv, capsys, stdin=batch)
    assert rc == 0, err
    body = json.loads(out)
    assert body["retained"] == 0 and body["duplicates"] == 2


def test_retain_rejects_unknown_record_type(store, capsys) -> None:
    root, _core = store
    rc, _out, err = _run(
        [
            "retain",
            "--data-dir", str(root),
            "--record-type", "not_a_type",
            "--statement", "x",
        ],
        capsys,
    )
    assert rc == 2
    assert "unknown record_type" in err


def test_retain_rejects_payload_without_content(store, capsys) -> None:
    root, _core = store
    batch = json.dumps(
        {"record_type": "procedure", "payload": {"statement": "wrong key"}}
    )
    rc, _out, err = _run(
        ["retain", "--data-dir", str(root), "--stdin", "--agent-id", "agent:hook"],
        capsys,
        stdin=batch,
    )
    assert rc == 2
    assert "carries no content" in err


def test_retain_rejects_invalid_stdin_json(store, capsys) -> None:
    root, _core = store
    rc, _out, err = _run(
        ["retain", "--data-dir", str(root), "--stdin"],
        capsys,
        stdin="not json at all",
    )
    assert rc == 2
    assert "not valid JSON" in err


# --- hook: per-host lifecycle event contracts -----------------------------


def _seed(store) -> None:
    root, core = store
    from synmory.identity import agent_actor

    core.retain(
        agent_actor("agent:writer", framework="pytest"),
        "semantic",
        {"statement": "the hook subcommand serves every host lifecycle event"},
    )
    core.close()


def test_hook_claude_prompt_injects_additional_context(store, capsys) -> None:
    root, _core = store
    _seed(store)
    rc, out, err = _run(
        ["hook", "--data-dir", str(root), "--host", "claude"],
        capsys,
        stdin=json.dumps(
            {
                "hook_event_name": "UserPromptSubmit",
                "prompt": "the hook subcommand serves every host",
                "session_id": "ses_1",
            }
        ),
    )
    assert rc == 0, err
    body = json.loads(out)
    hso = body["hookSpecificOutput"]
    assert hso["hookEventName"] == "UserPromptSubmit"
    assert "MEMORY CONTEXT" in hso["additionalContext"]


def test_hook_hermes_uses_context_key_and_extra_user_message(store, capsys) -> None:
    root, _core = store
    _seed(store)
    rc, out, err = _run(
        ["hook", "--data-dir", str(root), "--host", "hermes"],
        capsys,
        stdin=json.dumps(
            {
                "extra": {"user_message": "the hook subcommand serves every host"},
                "session_id": "ses_2",
            }
        ),
    )
    assert rc == 0, err
    body = json.loads(out)
    assert "context" in body
    assert "MEMORY CONTEXT" in body["context"]


def test_hook_kiro_emits_plain_stdout(store, capsys) -> None:
    root, _core = store
    _seed(store)
    rc, out, err = _run(
        ["hook", "--data-dir", str(root), "--host", "kiro"],
        capsys,
        stdin=json.dumps({"prompt": "the hook subcommand serves every host"}),
    )
    assert rc == 0, err
    assert out.startswith("MEMORY CONTEXT")


def test_hook_copilot_prompt_mode_rewrites_prompt(store, capsys) -> None:
    root, _core = store
    _seed(store)
    rc, out, err = _run(
        ["hook", "--data-dir", str(root), "--host", "copilot"],
        capsys,
        stdin=json.dumps(
            {
                "hook_event_name": "userPromptSubmit",
                "prompt": "the hook subcommand serves every host",
            }
        ),
    )
    assert rc == 0, err
    body = json.loads(out)
    assert "modifiedTransformedPrompt" in body
    assert body["modifiedTransformedPrompt"].startswith("the hook subcommand")
    assert "MEMORY CONTEXT" in body["modifiedTransformedPrompt"]


def test_hook_cursor_uses_additional_context(store, capsys) -> None:
    root, _core = store
    _seed(store)
    rc, out, err = _run(
        ["hook", "--data-dir", str(root), "--host", "cursor"],
        capsys,
        stdin=json.dumps({"hook_event_name": "sessionStart", "prompt": "the hook subcommand"}),
    )
    assert rc == 0, err
    body = json.loads(out)
    assert "additional_context" in body
    assert "MEMORY CONTEXT" in body["additional_context"]


def test_hook_no_prompt_is_silent(store, capsys) -> None:
    root, _core = store
    rc, out, err = _run(
        ["hook", "--data-dir", str(root), "--host", "claude"],
        capsys,
        stdin=json.dumps({"hook_event_name": "SessionEnd", "session_id": "ses_3"}),
    )
    assert rc == 0, err
    assert json.loads(out) == {}


def test_hook_retain_mode_stores_idempotent_digest(store, capsys) -> None:
    root, _core = store
    argv = ["hook", "--data-dir", str(root), "--host", "codex", "--mode", "retain"]
    event = json.dumps(
        {
            "hook_event_name": "SessionEnd",
            "session_id": "ses_4",
            "transcript": "the session built the hook subcommand end to end",
        }
    )

    rc, out, err = _run(argv, capsys, stdin=event)
    assert rc == 0, err
    body = json.loads(out)
    assert body["ok"] is True and body["retained"] == 1

    rc, out, err = _run(argv, capsys, stdin=event)
    assert rc == 0, err
    body = json.loads(out)
    assert body["retained"] == 0
    assert body["result"]["status"] == "duplicate"


def test_hook_retain_without_transcript_is_noop(store, capsys) -> None:
    root, _core = store
    rc, out, err = _run(
        ["hook", "--data-dir", str(root), "--host", "claude", "--mode", "retain"],
        capsys,
        stdin=json.dumps({"hook_event_name": "SessionEnd", "session_id": "ses_5"}),
    )
    assert rc == 0, err
    body = json.loads(out)
    assert body["ok"] is True and body["retained"] == 0


def test_hook_retain_reads_transcript_file(store, tmp_path: Path, capsys) -> None:
    root, _core = store
    transcript = tmp_path / "session.jsonl"
    transcript.write_text(
        "\n".join(
            json.dumps(line)
            for line in [
                {"type": "user", "message": {"content": [{"type": "text", "text": "we built the hook"}]}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "the hook works"}]}},
                {"type": "tool_result", "message": {"content": "noise that must not be stored"}},
            ]
        ),
        encoding="utf-8",
    )
    rc, out, err = _run(
        ["hook", "--data-dir", str(root), "--host", "claude", "--mode", "retain"],
        capsys,
        stdin=json.dumps(
            {
                "hook_event_name": "SessionEnd",
                "session_id": "ses_6",
                "transcript_path": str(transcript),
            }
        ),
    )
    assert rc == 0, err
    body = json.loads(out)
    assert body["ok"] is True and body["retained"] == 1
    # the digest carries the user/assistant text, not the tool noise
    digest = body["result"]["record"]["payload"]["summary"]
    assert "we built the hook" in digest
    assert "noise that must not be stored" not in digest


def test_hook_retain_missing_transcript_file_is_noop(store, tmp_path: Path, capsys) -> None:
    root, _core = store
    rc, out, err = _run(
        ["hook", "--data-dir", str(root), "--host", "claude", "--mode", "retain"],
        capsys,
        stdin=json.dumps(
            {
                "hook_event_name": "SessionEnd",
                "session_id": "ses_7",
                "transcript_path": str(tmp_path / "missing.jsonl"),
            }
        ),
    )
    assert rc == 0, err
    body = json.loads(out)
    assert body["ok"] is True and body["retained"] == 0