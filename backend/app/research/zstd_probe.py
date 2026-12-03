"""Bounded Zstandard research on isolated snapshots; not a production decoder."""

import re
import sqlite3
from dataclasses import dataclass

import zstandard

_TABLE = re.compile(r"(?:msg|chat)_[0-9a-f]{32}\Z", re.IGNORECASE)
_MAGIC = b"\x28\xb5\x2f\xfd"
_MAX_COMPRESSED = 1024 * 1024
_MAX_DECOMPRESSED = 4 * 1024 * 1024


@dataclass(frozen=True)
class ZstdProbe:
    sampled_rows: int
    candidate_frames: int
    valid_utf8_frames: int
    rejected_frames: int
    oversized_inputs: int
    truncated_tables: int
    complete_history_proven: bool = False
    message_semantics_verified: bool = False


def decode_single_utf8_frame(data: bytes) -> str:
    """Strictly decode one bounded Zstandard frame; never infer message semantics."""
    if (not isinstance(data, bytes) or not data.startswith(_MAGIC)
            or len(data) > _MAX_COMPRESSED):
        raise ValueError("invalid or oversized compressed frame")
    try:
        size = zstandard.frame_content_size(data)
        if size == zstandard.CONTENTSIZE_ERROR:
            raise ValueError("invalid compressed frame")
        if size != zstandard.CONTENTSIZE_UNKNOWN and size > _MAX_DECOMPRESSED:
            raise ValueError("decompressed content exceeds limit")
        decoder = zstandard.ZstdDecompressor(max_window_size=8192)
        output = decoder.decompress(data, max_output_size=_MAX_DECOMPRESSED,
                                    allow_extra_data=False)
        if len(output) > _MAX_DECOMPRESSED:
            raise ValueError("decompressed content exceeds limit")
        return output.decode("utf-8", errors="strict")
    except (zstandard.ZstdError, UnicodeDecodeError):
        raise ValueError("invalid compressed frame or UTF-8") from None


def inspect_zstd_frames(connection: sqlite3.Connection, *, rows_per_table: int = 100) -> ZstdProbe:
    """Check bounded raw-frame samples, returning counts only and no decoded content."""
    if (not isinstance(rows_per_table, int) or isinstance(rows_per_table, bool)
            or not 1 <= rows_per_table <= 500):
        raise ValueError("invalid sample size")
    connection.execute("PRAGMA query_only=ON")
    sampled = candidates = valid = rejected = oversized = truncated = 0
    try:
        names = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ) if _TABLE.fullmatch(row[0])]
        for name in names:
            quoted = '"' + name.replace('"', '""') + '"'
            cursor = connection.execute(
                "SELECT typeof(message_content), length(CAST(message_content AS BLOB)), "
                "substr(CAST(message_content AS BLOB),1,4), "
                "CASE WHEN length(CAST(message_content AS BLOB))<=? "
                "THEN CAST(message_content AS BLOB) END "
                f"FROM {quoted} ORDER BY rowid LIMIT ?", (_MAX_COMPRESSED, rows_per_table + 1),
            )
            for index, (storage, length, prefix, data) in enumerate(cursor):
                if index == rows_per_table:
                    truncated += 1
                    break
                sampled += 1
                if storage != "blob" or prefix != _MAGIC:
                    continue
                candidates += 1
                if length is None or length > _MAX_COMPRESSED:
                    oversized += 1
                    continue
                try:
                    # Content remains transient in memory; do not log or return it.
                    decode_single_utf8_frame(data)
                    valid += 1
                except ValueError:
                    rejected += 1
    except sqlite3.Error:
        raise ValueError("could not inspect snapshot payload schema") from None
    return ZstdProbe(sampled, candidates, valid, rejected, oversized, truncated)
