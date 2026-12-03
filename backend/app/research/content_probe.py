"""Bounded, aggregate-only payload inspection on an already-open snapshot.

This is not a decoder or production data adapter. It never returns message text,
identifiers, table names, or decompressed bytes. The caller must independently
establish snapshot ownership, immutability and read-only access.
"""

import re
import sqlite3
from collections import Counter
from dataclasses import dataclass

_MESSAGE_TABLE = re.compile(r"(?:msg|chat)_[0-9a-f]{32}\Z", re.IGNORECASE)
_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
_MAX_FIELD_BYTES = 1024 * 1024


@dataclass(frozen=True)
class ContentProbe:
    message_tables: int
    sampled_rows: int
    truncated_tables: int
    unrecognized_tables: int
    # Tuples contain only field name, SQLite storage class, coarse byte class, count.
    field_classes: tuple[tuple[str, str, str, int], ...]
    unsupported_local_types: int
    decoded_or_mapped: bool = False
    complete_history_proven: bool = False


def _classify(storage: str, length: int | None, value: bytes | None) -> str:
    if storage == "null":
        return "null"
    if storage not in ("text", "blob"):
        return "unsupported_storage"
    if length is None or length < 0:
        raise ValueError("invalid payload length")
    if length == 0:
        return "empty"
    if length > _MAX_FIELD_BYTES:
        return "too_large_to_inspect"
    if not isinstance(value, bytes) or len(value) != length:
        raise ValueError("inconsistent payload bytes")
    if value.startswith(_ZSTD_MAGIC):
        return "zstd_magic_unverified"
    if b"\x00" in value:
        return "binary_or_nul"
    try:
        value.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return "binary_or_invalid_utf8"
    # Decodable bytes are not necessarily a meaningful or uncompressed message.
    return "utf8_decodable_unverified"


def inspect_snapshot(connection: sqlite3.Connection, *, rows_per_table: int = 100) -> ContentProbe:
    """Inspect at most rows_per_table records per standard table, plus one sentinel."""
    if (not isinstance(rows_per_table, int) or isinstance(rows_per_table, bool)
            or not 1 <= rows_per_table <= 500):
        raise ValueError("invalid sample size")
    connection.execute("PRAGMA query_only=ON")
    try:
        all_tables = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )]
        names = [name for name in all_tables if _MESSAGE_TABLE.fullmatch(name)]
        unknown = sum(
            name.lower().startswith(("msg_", "chat_")) and not _MESSAGE_TABLE.fullmatch(name)
            for name in all_tables
        )
        classes: Counter[tuple[str, str, str]] = Counter()
        sampled = truncated = unsupported_types = 0
        for name in names:
            quoted = '"' + name.replace('"', '""') + '"'
            cursor = connection.execute(
                "SELECT local_type, typeof(message_content), "
                "length(CAST(message_content AS BLOB)), "
                "CASE WHEN length(CAST(message_content AS BLOB)) <= ? "
                "THEN CAST(message_content AS BLOB) END, "
                "typeof(compress_content), length(CAST(compress_content AS BLOB)), "
                "CASE WHEN length(CAST(compress_content AS BLOB)) <= ? "
                "THEN CAST(compress_content AS BLOB) END "
                f"FROM {quoted} ORDER BY rowid LIMIT ?",
                (_MAX_FIELD_BYTES, _MAX_FIELD_BYTES, rows_per_table + 1),
            )
            for index, row in enumerate(cursor):
                if index == rows_per_table:
                    truncated += 1
                    break
                (local_type, msg_storage, msg_len, msg,
                 compressed_storage, compressed_len, comp) = row
                sampled += 1
                if not isinstance(local_type, int) or isinstance(local_type, bool):
                    unsupported_types += 1
                for field, storage, length, value in (
                    ("message_content", msg_storage, msg_len, msg),
                    ("compress_content", compressed_storage, compressed_len, comp),
                ):
                    classes[(field, storage, _classify(storage, length, value))] += 1
    except sqlite3.Error:
        # SQL errors may include table names, so surface only a bounded message.
        raise ValueError("could not inspect snapshot payload schema") from None
    return ContentProbe(
        message_tables=len(names), sampled_rows=sampled, truncated_tables=truncated,
        unrecognized_tables=unknown,
        field_classes=tuple((*key, count) for key, count in sorted(classes.items())),
        unsupported_local_types=unsupported_types,
    )
