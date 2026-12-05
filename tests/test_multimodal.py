"""P6-5: multimodal references and extraction (§20, §5.4/§7.2/§17.3).

Content-addressed blob store (sha256, write-once, exact dedupe),
deterministic text extraction (text/CSV/JSON), artifact records with
checksum + extraction metadata.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.errors import NotFound
from synmory.multimodal import (
    BlobStore,
    TEXT_LIMIT,
    extract_text,
    guess_mime_type,
    register_artifact,
)


def test_blob_store_write_once_dedupe(tmp_path: Path) -> None:
    store = BlobStore(tmp_path)
    b1 = store.put_bytes(b"hello blob")
    b2 = store.put_bytes(b"hello blob")
    assert b1["stored"] is True and b1["deduplicated"] is False
    assert b2["stored"] is False and b2["deduplicated"] is True
    assert b1["sha256"] == b2["sha256"]
    # write-once: the file exists exactly once, never rewritten
    assert (store.dir / b1["sha256"]).is_file()
    # identity round trip
    assert store.get_bytes(b1["sha256"]) == b"hello blob"
    assert store.verify(b1["sha256"])["ok"] is True
    with pytest.raises(NotFound):
        store.get_bytes("0" * 64)
    assert store.verify("0" * 64)["exists"] is False
    report = store.report()
    assert report["blob_count"] == 1
    assert report["total_bytes"] == 10


def test_blob_store_different_content_new_blob(tmp_path: Path) -> None:
    store = BlobStore(tmp_path)
    a = store.put_bytes(b"one")
    b = store.put_bytes(b"two")
    assert a["sha256"] != b["sha256"]
    assert store.report()["blob_count"] == 2
    # tampering is detectable by verify
    (store.dir / a["sha256"]).write_bytes(b"TAMPERED")
    assert store.verify(a["sha256"])["ok"] is False


def test_extract_text_csv() -> None:
    data = b"name,age,city\nalice,30,Paris\nbob,40,Lima\ncarol,50,Oslo\n"
    ext = extract_text(data, mime_type="text/csv")
    assert ext["format"] == "csv"
    assert ext["detail"]["row_count"] == 4
    assert ext["detail"]["column_count"] == 3
    assert ext["detail"]["header"] == ["name", "age", "city"]
    assert ext["truncated"] is False
    # header line + 3 preview rows
    lines = ext["text"].splitlines()
    assert lines[0] == "# name | age | city"
    assert lines[1] == "alice | 30 | Paris"


def test_extract_text_csv_truncation() -> None:
    rows = ["h" * 100 + ",v"]
    for i in range(500):
        rows.append(f"r{i},x" * 50)
    data = ("\n".join(rows) + "\n").encode()
    ext = extract_text(data, mime_type="text/csv")
    assert ext["truncated"] is True
    assert ext["char_count"] > TEXT_LIMIT
    # cell truncation keeps the preview readable and bounded
    assert ext["text"] == ext["text"][:TEXT_LIMIT]


def test_extract_text_json() -> None:
    data = b'{"a": 1, "b": [1, 2, 3], "c": "x"}'
    ext = extract_text(data, mime_type="application/json")
    assert ext["format"] == "json"
    assert ext["detail"]["top_level"] == "object"
    assert ext["detail"]["top_keys"] == ["a", "b", "c"]
    assert json.loads(ext["text"]) == {"a": 1, "b": [1, 2, 3], "c": "x"}

    arr = extract_text(b"[1, 2, 3]", mime_type="application/json")
    assert arr["detail"] == {"top_level": "array", "length": 3}

    bad = extract_text(b"{not json", mime_type="application/json")
    assert bad["detail"]["parse_error"] is True
    # still usable as text
    assert bad["text"] == "{not json"


def test_extract_text_text_and_binary() -> None:
    big = "word " * 8000  # 40000 chars
    ext = extract_text(big.encode(), mime_type="text/plain")
    assert ext["format"] == "text"
    assert ext["truncated"] is True
    assert ext["char_count"] == len(big)
    assert len(ext["text"]) == TEXT_LIMIT

    small = extract_text(b"tiny text", mime_type="text/plain")
    assert small["truncated"] is False and small["text"] == "tiny text"

    binary = extract_text(b"\x00\x01\x02\xff", mime_type="application/octet-stream")
    assert binary["format"] == "none"
    assert binary["text"] == ""
    assert "unsupported mime" in binary["detail"]["reason"]


def test_guess_mime_type() -> None:
    assert guess_mime_type("data.csv", b"a,b") == "text/csv"
    assert guess_mime_type("d.json", b"{}") == "application/json"
    assert guess_mime_type("d.png", b"\x89PNG") == "image/png"
    assert guess_mime_type("d.svg", b"<svg/>") == "image/svg+xml"
    assert guess_mime_type("d.md", b"# t") == "text/markdown"
    # content sniff, no extension
    assert guess_mime_type(None, b"some plain text\n") == "text/plain"
    assert guess_mime_type(None, b"\x00\x01\x02\x03") == "application/octet-stream"
    assert guess_mime_type(None, b"") == "application/octet-stream"


def test_register_artifact_text_record(core, agent_a) -> None:
    data = b"the extracted artifact content"
    report = register_artifact(core, agent_a, data, source_name="note.txt")
    assert report["extraction"] == "text"
    doc = core.store.get_record(report["record_id"])
    payload = doc["payload"]
    assert payload["mime_type"] == "text/plain"
    assert payload["kind"] == "file"
    assert payload["format"] == "text"
    assert payload["size_bytes"] == len(data)
    assert payload["ref"].startswith("blob:sha256:")
    assert payload["checksum"] == report["blob"]["sha256"]
    assert "the extracted artifact content" in payload["text"]
    # blob is on disk under <root>/blobs and verifiable
    blob = BlobStore(core.root)
    assert blob.verify(payload["checksum"])["ok"] is True
    # re-registering identical bytes dedupes the blob but adds a new record
    again = register_artifact(core, agent_a, data, source_name="note2.txt")
    assert again["blob"]["deduplicated"] is True
    assert again["record_id"] != report["record_id"]
    assert blob.report()["blob_count"] == 1


def test_register_artifact_image_has_no_extracted_text(core, agent_a) -> None:
    report = register_artifact(
        core, agent_a, b"\x89PNG\r\n\x1a\n fake image bytes", source_name="pic.png"
    )
    assert report["extraction"] == "none"
    doc = core.store.get_record(report["record_id"])
    assert doc["payload"]["kind"] == "image"
    assert "text" not in doc["payload"]
    assert doc["payload"]["extraction"]["reason"].startswith("unsupported mime")


def test_register_artifact_bounds_extracted_text(core, agent_a) -> None:
    big = "x" * 30_000
    report = register_artifact(core, agent_a, big.encode(), source_name="big.txt")
    assert report["extraction_truncated"] is True
    doc = core.store.get_record(report["record_id"])
    payload = doc["payload"]
    assert len(payload["text"]) == TEXT_LIMIT
    assert payload["extraction"]["char_count"] == 30_000
    assert payload["extraction"]["truncated"] is True
    # the full content is preserved in the blob store
    blob = BlobStore(core.root)
    assert blob.get_bytes(payload["checksum"]) == big.encode()


def test_cli_artifact_round_trip(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from synmory import cli
    from synmory.core import MemoryCore
    from synmory.identity import agent_actor

    root = tmp_path / "data"
    core = MemoryCore.open(root)
    agent = agent_actor("agent:cli", framework="pytest")
    src = tmp_path / "sample.csv"
    src.write_bytes(b"a,b\n1,2\n3,4\n")
    report = register_artifact(
        core, agent, src.read_bytes(), source_name=src.name
    )
    sha = report["blob"]["sha256"]
    core.close()

    # CLI register of a second file
    src2 = tmp_path / "sample.txt"
    src2.write_bytes(b"cli text content")
    rc = cli.main(
        [
            "artifact", "register", "--data-dir", str(root),
            "--file", str(src2), "--agent-id", "agent:cli",
        ]
    )
    assert rc == 0
    body = json.loads(capsys.readouterr().out)
    assert body["extraction"] == "text"
    assert body["blob"]["stored"] is True

    # CLI verify
    rc = cli.main(
        ["artifact", "verify", "--data-dir", str(root), "--sha256", sha]
    )
    assert rc == 0
    vbody = json.loads(capsys.readouterr().out)
    assert vbody["ok"] is True and vbody["exists"] is True

    # CLI report with orphan detection: put one unreferenced blob directly
    BlobStore(root).put_bytes(b"orphan bytes")
    rc = cli.main(["artifact", "report", "--data-dir", str(root)])
    assert rc == 0
    rbody = json.loads(capsys.readouterr().out)
    assert rbody["blob_count"] == 3  # csv + txt + orphan
    assert rbody["referenced_blob_count"] == 2
    assert len(rbody["orphan_blobs"]) == 1
