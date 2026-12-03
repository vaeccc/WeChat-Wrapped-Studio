"""Offline overlap audit for already-open, independently verified snapshots.

This module does not discover source paths or decide whether a database is safe.
The caller must provide one account's verified read-only snapshot connections.
Server IDs are hints: a collision is reported for review, never deduplicated.
"""

import re
import sqlite3
from dataclasses import dataclass
from typing import Mapping

_MESSAGE_TABLE = re.compile(r"(?:msg|chat)_([0-9a-f]{32})\Z", re.IGNORECASE)


@dataclass(frozen=True)
class OverlapAudit:
    shards: int
    message_tables: int
    overlapping_conversations: int
    candidate_ids: int
    candidate_rows: int
    conflicting_candidates: int
    missing_or_zero_server_ids: int
    examined_rows: int
    complete_history_proven: bool = False


def audit_shards(shards: Mapping[str, sqlite3.Connection]) -> OverlapAudit:
    """Report cross-shard server-ID candidates, without returning identifiers or content.

    Shard names must be unique within an explicit account scope, and connections
    must reference frozen copies from the same verified snapshot set. This function
    has no way to validate those preconditions or detect an omitted shard.
    """
    if not shards or any(not isinstance(name, str) or not name for name in shards):
        raise ValueError("explicit shard identifiers are required")
    inventory: dict[str, list[tuple[int, sqlite3.Connection, str]]] = {}
    table_count = 0
    for shard_index, connection in enumerate(shards.values()):
        connection.execute("PRAGMA query_only=ON")
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
        for (table,) in tables:
            match = _MESSAGE_TABLE.fullmatch(table)
            if not match:
                continue
            table_count += 1
            inventory.setdefault(match.group(1).lower(), []).append(
                (shard_index, connection, table)
            )

    overlaps = {key: value for key, value in inventory.items() if len({v[0] for v in value}) > 1}
    missing_ids = 0
    examined = 0
    # A transient in-memory index avoids ever writing raw IDs to a cache or log.
    with sqlite3.connect(":memory:") as index:
        index.execute("PRAGMA temp_store=MEMORY")
        index.execute(
            "CREATE TABLE ids (conversation TEXT NOT NULL, server_id INTEGER NOT NULL, "
            "shard INTEGER NOT NULL, timestamp INTEGER, message_type INTEGER)"
        )
        for conversation, tables in overlaps.items():
            for shard_index, connection, table in tables:
                quoted = '"' + table.replace('"', '""') + '"'
                try:
                    cursor = connection.execute(
                        f"SELECT server_id, create_time, local_type FROM {quoted}"
                    )
                    while rows := cursor.fetchmany(500):
                        candidates = []
                        for server_id, timestamp, message_type in rows:
                            examined += 1
                            if server_id is None or server_id == 0:
                                missing_ids += 1
                                continue
                            if (isinstance(server_id, bool) or not isinstance(server_id, int)
                                    or server_id < 0):
                                raise ValueError("unsupported server ID type or value")
                            if (timestamp is not None and not isinstance(timestamp, int)) or (
                                message_type is not None and not isinstance(message_type, int)
                            ):
                                raise ValueError("unsupported timestamp or message type")
                            candidates.append(
                                (conversation, server_id, shard_index, timestamp, message_type)
                            )
                        index.executemany("INSERT INTO ids VALUES (?, ?, ?, ?, ?)", candidates)
                except sqlite3.Error as exc:
                    # Avoid forwarding paths, names or row content through error messages.
                    raise ValueError("could not inspect a message table") from exc
        rows = index.execute(
            "SELECT count(*), sum(n), sum(conflict) FROM ("
            "SELECT count(*) AS n, "
            "CASE WHEN count(DISTINCT timestamp) > 1 OR count(timestamp) != count(*) "
            "OR count(DISTINCT message_type) > 1 OR count(message_type) != count(*) "
            "THEN 1 ELSE 0 END AS conflict "
            "FROM ids GROUP BY conversation, server_id HAVING count(DISTINCT shard) > 1)"
        ).fetchone()
    return OverlapAudit(
        shards=len(shards), message_tables=table_count,
        overlapping_conversations=len(overlaps), candidate_ids=rows[0],
        candidate_rows=rows[1] or 0, conflicting_candidates=rows[2] or 0,
        missing_or_zero_server_ids=missing_ids, examined_rows=examined,
    )
