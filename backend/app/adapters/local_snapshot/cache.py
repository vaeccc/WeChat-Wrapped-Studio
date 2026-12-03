"""Read the local, body-free Stage 1E report aggregate cache."""

import hashlib
import json
from pathlib import Path
from typing import Any

_FORBIDDEN_KEYS = {"message_content", "compress_content", "content"}


def _contains_forbidden_key(value: Any) -> bool:
    if isinstance(value, dict):
        return any(
            key in _FORBIDDEN_KEYS or _contains_forbidden_key(item) for key, item in value.items()
        )
    if isinstance(value, list):
        return any(_contains_forbidden_key(item) for item in value)
    return False


def read_cached_report(
    path: Path,
    *,
    kind: str,
    conversation_id: str | None,
    source_root: Path | None = None,
) -> dict[str, Any] | None:
    """Return a validated local aggregate if present; never read message payloads."""
    if not path.is_file():
        return None
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("local aggregate cache exceeds its size limit")
    try:
        cache = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("local aggregate cache is invalid") from exc
    if not isinstance(cache, dict) or cache.get("version") != 1:
        raise ValueError("local aggregate cache version is unsupported")
    if source_root is not None and not _source_matches(cache, source_root):
        return None
    if kind == "all":
        if conversation_id is not None:
            raise ValueError("all-chat scope cannot select a conversation")
        cache_key = "all"
    else:
        if not isinstance(conversation_id, str):
            raise ValueError("a conversation is required")
        cache_key = f"{kind}:{conversation_id}"
    report = cache.get("reports", {}).get(cache_key)
    if not isinstance(report, dict) or report.get("source") != "real" or report.get("year") != 2025:
        return None
    if report.get("kind") != kind or report.get("conversation_id") != conversation_id:
        raise ValueError("local aggregate cache scope does not match the request")
    if _contains_forbidden_key(report):
        raise ValueError("local aggregate cache contains a forbidden message field")
    return report


def _source_matches(cache: dict[str, Any], root: Path) -> bool:
    manifest = cache.get("source_manifest")
    if not isinstance(manifest, dict):
        return False
    if root.is_symlink() or not root.is_dir():
        return False
    session_digest = manifest.get("session_sha256")
    expected_files = manifest.get("files")
    if (
        not isinstance(session_digest, str)
        or len(session_digest) != 64
        or not isinstance(expected_files, dict)
    ):
        return False
    for folder in root.iterdir():
        session_path = folder / "session.db"
        if not folder.is_dir() or folder.is_symlink() or not session_path.is_file():
            continue
        digest = hashlib.sha256()
        with session_path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != session_digest:
            continue
        if any(
            item.is_file() and item.name.lower().endswith(("-wal", "-shm", "-journal"))
            for item in folder.iterdir()
        ):
            return False
        actual_files = {
            item.name: {"size": item.stat().st_size, "mtime_ns": item.stat().st_mtime_ns}
            for item in folder.iterdir()
            if item.is_file() and item.suffix.lower() == ".db" and not item.is_symlink()
        }
        return actual_files == expected_files
    return False
