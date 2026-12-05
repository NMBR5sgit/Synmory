"""Phase 6 (P6-5, §20): multimodal references and extraction (deterministic).

§5.4 requires content-addressed blob storage with hash-based exact
deduplication; §7.2 defines the multimodal artifact reference record type
("Binaries live in blob storage; the record is the reference"). §17.3
requires deterministic-first extraction: LLMs are not used here.

This module provides:

- ``BlobStore`` — content-addressed store under ``<root>/blobs``: sha256
  identity, write-once (an existing path is never overwritten), and exact
  deduplication (re-putting identical bytes is a no-op).
- ``extract_text`` — deterministic text extraction for text/*, text/csv,
  and application/json only; everything else yields no extracted text.
- ``register_artifact`` — puts the bytes into the blob store and retains an
  ``artifact`` record carrying the blob reference, checksum, size, mime type,
  and the extraction metadata (extracted text is bounded, so payloads stay
  small).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from pathlib import Path
from typing import Any

from .errors import NotFound

# Extracted text is bounded: it is a search/preview surface, not the blob.
TEXT_LIMIT = 20_000
CSV_PREVIEW_ROWS = 3
CSV_CELL_LIMIT = 200
JSON_KEY_LIMIT = 50

_TEXT_EXT = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".py": "text/x-python",
    ".ts": "text/x-typescript",
    ".js": "text/x-javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".xml": "text/xml",
    ".yml": "text/yaml",
    ".yaml": "text/yaml",
    ".log": "text/plain",
}
_IMAGE_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}
_AUDIO_EXT = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
}
_VIDEO_EXT = {
    ".mp4": "video/mp4",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".avi": "video/x-msvideo",
}

__all__ = [
    "BlobStore",
    "TEXT_LIMIT",
    "extract_text",
    "guess_mime_type",
    "register_artifact",
]


class BlobStore:
    """Content-addressed blobs under ``<root>/blobs`` (write-once, dedup)."""

    def __init__(self, root: Path | str) -> None:
        self.dir = Path(root) / "blobs"
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path_for(self, sha256: str) -> Path:
        return self.dir / sha256

    def put_bytes(self, data: bytes) -> dict[str, Any]:
        """Store bytes content-addressed. Existing identity is a dedup, not
        a rewrite: the file at a sha256 path is never overwritten."""
        digest = hashlib.sha256(data).hexdigest()
        path = self._path_for(digest)
        if path.exists():
            return {
                "sha256": digest,
                "size_bytes": len(data),
                "path": str(path),
                "stored": False,
                "deduplicated": True,
            }
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / (digest + ".tmp")
        tmp.write_bytes(data)
        try:
            os.replace(tmp, path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise
        return {
            "sha256": digest,
            "size_bytes": len(data),
            "path": str(path),
            "stored": True,
            "deduplicated": False,
        }

    def get_bytes(self, sha256: str) -> bytes:
        path = self._path_for(sha256)
        if not path.is_file():
            raise NotFound(f"blob not found: {sha256}")
        return path.read_bytes()

    def verify(self, sha256: str) -> dict[str, Any]:
        path = self._path_for(sha256)
        if not path.is_file():
            return {"sha256": sha256, "exists": False, "ok": False}
        data = path.read_bytes()
        return {
            "sha256": sha256,
            "exists": True,
            "ok": hashlib.sha256(data).hexdigest() == sha256,
            "size_bytes": len(data),
        }

    def report(self) -> dict[str, Any]:
        entries = []
        for p in sorted(self.dir.iterdir()):
            if p.is_file() and not p.name.endswith(".tmp"):
                entries.append(
                    {"sha256": p.name, "size_bytes": p.stat().st_size}
                )
        return {
            "blob_count": len(entries),
            "total_bytes": sum(e["size_bytes"] for e in entries),
            "blobs": entries,
        }


def guess_mime_type(source_name: str | None, data: bytes) -> str:
    """Deterministic mime guessing: extension first, then content sniff."""
    name = (source_name or "").lower()
    ext = Path(name).suffix
    if ext == ".csv":
        return "text/csv"
    if ext == ".json":
        return "application/json"
    if ext in _TEXT_EXT:
        return _TEXT_EXT[ext]
    if ext in _IMAGE_EXT:
        return _IMAGE_EXT[ext]
    if ext in _AUDIO_EXT:
        return _AUDIO_EXT[ext]
    if ext in _VIDEO_EXT:
        return _VIDEO_EXT[ext]
    # Content sniff: leading bytes that decode cleanly as utf-8 and are
    # mostly printable → text; anything else is an opaque binary.
    head = data[:1024]
    if not head:
        return "application/octet-stream"
    try:
        sample = head.decode("utf-8")
    except UnicodeDecodeError:
        return "application/octet-stream"
    if "\x00" in sample:
        return "application/octet-stream"
    printable = sum(ch.isprintable() or ch in "\n\r\t" for ch in sample)
    if printable < len(sample) * 0.95:
        return "application/octet-stream"
    return "text/plain"


def _kind_for_mime(mime: str) -> str:
    if mime == "image/svg+xml":
        return "diagram"
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("audio/"):
        return "audio"
    if mime.startswith("video/"):
        return "video"
    return "file"


def _cut(text: str, limit: int) -> str:
    """String-only truncation for cell/key previews."""
    return text if len(text) <= limit else text[:limit]


def _truncate(text: str, limit: int = TEXT_LIMIT) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def extract_text(data: bytes, *, mime_type: str) -> dict[str, Any]:
    """Deterministic extraction for text/CSV/JSON; nothing else is parsed."""
    mime = (mime_type or "").lower().split(";")[0].strip()
    if mime == "text/csv":
        raw = data.decode("utf-8-sig", errors="replace")
        try:
            rows = list(csv.reader(io.StringIO(raw)))
        except csv.Error:
            rows = None
        if rows is None or not rows:
            truncated_raw, truncated = _truncate(raw)
            return {
                "format": "csv",
                "text": truncated_raw,
                "char_count": len(raw),
                "truncated": truncated,
                "detail": {"row_count": 0, "column_count": 0, "header": [],
                           "parse": "empty or failed"},
            }
        header = rows[0]
        column_count = max(len(r) for r in rows)
        preview = rows[1 : 1 + CSV_PREVIEW_ROWS]
        lines = ["# " + " | ".join(_cut(c, CSV_CELL_LIMIT) for c in header)]
        for r in preview:
            lines.append(" | ".join(_cut(c, CSV_CELL_LIMIT) for c in r))
        text, _ = _truncate("\n".join(lines))
        # CSV extraction is a bounded preview: truncated whenever the file
        # has rows beyond the preview window or exceeds the text limit.
        truncated = len(rows) > 1 + len(preview) or len(raw) > TEXT_LIMIT
        return {
            "format": "csv",
            "text": text,
            "char_count": len(raw),
            "truncated": truncated,
            "detail": {
                "row_count": len(rows),
                "column_count": column_count,
                "header": [_cut(c, CSV_CELL_LIMIT) for c in header],
            },
        }
    if mime == "application/json":
        raw = data.decode("utf-8", errors="replace")
        detail: dict[str, Any] = {}
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                detail = {
                    "top_level": "object",
                    "top_keys": list(parsed.keys())[:JSON_KEY_LIMIT],
                }
            elif isinstance(parsed, list):
                detail = {"top_level": "array", "length": len(parsed)}
            else:
                detail = {"top_level": type(parsed).__name__}
        except json.JSONDecodeError:
            detail = {"top_level": "unparsed", "parse_error": True}
        text, truncated = _truncate(raw)
        return {
            "format": "json",
            "text": text,
            "char_count": len(raw),
            "truncated": truncated,
            "detail": detail,
        }
    if mime.startswith("text/"):
        raw = data.decode("utf-8", errors="replace")
        text, truncated = _truncate(raw)
        return {
            "format": "text",
            "text": text,
            "char_count": len(raw),
            "truncated": truncated,
            "detail": {"char_count": len(raw)},
        }
    return {
        "format": "none",
        "text": "",
        "char_count": 0,
        "truncated": False,
        "detail": {"reason": f"unsupported mime: {mime or 'unknown'}"},
    }


def register_artifact(
    core: Any,
    actor: Any,
    data: bytes,
    *,
    mime_type: str | None = None,
    source_name: str | None = None,
    kind: str | None = None,
    confidence: float = 0.5,
    namespace_id: str = "shared",
) -> dict[str, Any]:
    """Blob-store the bytes and retain the referencing ``artifact`` record.

    The record is the reference (§7.2): it carries the blob ref, checksum,
    size, mime type, and the extraction metadata. Extraction is
    deterministic and bounded; the full content stays in the blob store.
    """
    blob_store = BlobStore(core.root)
    blob = blob_store.put_bytes(data)
    mime = mime_type or guess_mime_type(source_name, data)
    extraction = extract_text(data, mime_type=mime)
    extraction_meta = dict(extraction["detail"])
    extraction_meta.setdefault("char_count", extraction["char_count"])
    extraction_meta["truncated"] = extraction["truncated"]
    payload: dict[str, Any] = {
        "ref": f"blob:sha256:{blob['sha256']}",
        "checksum": blob["sha256"],
        "size_bytes": blob["size_bytes"],
        "mime_type": mime,
        "kind": kind or _kind_for_mime(mime),
        "format": extraction["format"],
        "extraction": extraction_meta,
    }
    if extraction["text"]:
        payload["text"] = extraction["text"]
    if source_name:
        payload["path"] = source_name
    rec = core.retain(
        actor,
        "artifact",
        payload,
        namespace_id=namespace_id,
        confidence=confidence,
        source=source_name,
    )
    return {
        "record_id": rec["id"],
        "status": rec.get("status"),
        "blob": blob,
        "mime_type": mime,
        "extraction": extraction["format"],
        "extraction_truncated": extraction["truncated"],
    }
