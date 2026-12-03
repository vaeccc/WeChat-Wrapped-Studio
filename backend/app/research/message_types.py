"""Conservative raw-type research for independently verified snapshot copies.

Candidate labels derive from the published 2.10.0 implementation. They are not
verified message mappings and are not used by the application adapter or reports.
"""

import re
import sqlite3
from collections import Counter
from dataclasses import dataclass

_TABLE = re.compile(r"(?:msg|chat)_[0-9a-f]{32}\Z", re.IGNORECASE)
_CANDIDATES = {
    1: "text",
    3: "image",
    34: "voice",
    43: "video",
    62: "video",
    47: "emoji",
    48: "location",
    49: "application",
    50: "call",
    10000: "system",
    244813135921: "quote",
    266287972401: "system",
}


@dataclass(frozen=True)
class TypeCandidate:
    raw_type: int | None
    candidate: str
    mapping_verified: bool = False


@dataclass(frozen=True)
class TypeAudit:
    tables: int
    messages: int
    unknown_tables: int
    candidate_counts: tuple[tuple[str, int], ...]
    mapping_verified: bool = False
    complete_history_proven: bool = False


def classify_raw_type(value: int | None) -> TypeCandidate:
    """Keep unknown values unknown; never coerce strings, floats, or booleans."""
    if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
        raise ValueError("unsupported raw message type")
    return TypeCandidate(value, _CANDIDATES.get(value, "unknown"))


def inspect_type_counts(connection: sqlite3.Connection) -> TypeAudit:
    """Aggregate type candidates only; never return a row, ID, content, or table name."""
    connection.execute("PRAGMA query_only=ON")
    try:
        names = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )]
        tables = [name for name in names if _TABLE.fullmatch(name)]
        unknown_tables = sum(
            name.lower().startswith(("msg_", "chat_")) and not _TABLE.fullmatch(name)
            for name in names
        )
        counts: Counter[str] = Counter()
        for table in tables:
            quoted = '"' + table.replace('"', '""') + '"'
            for raw_type, count in connection.execute(
                f"SELECT local_type,COUNT(*) FROM {quoted} GROUP BY local_type"
            ):
                try:
                    label = classify_raw_type(raw_type).candidate
                except ValueError:
                    label = "unknown"
                counts[label] += count
    except sqlite3.Error:
        raise ValueError("could not inspect snapshot type schema") from None
    return TypeAudit(
        tables=len(tables), messages=sum(counts.values()), unknown_tables=unknown_tables,
        candidate_counts=tuple(sorted(counts.items())),
    )
