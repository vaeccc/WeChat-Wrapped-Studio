"""Compare session identifiers with message-table names on offline snapshots.

Input connections must already belong to one account's verified frozen copy set.
Counts are observations, not proof that the original account's history is complete.
"""

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from typing import Mapping

_TABLE = re.compile(r"(?:msg|chat)_([0-9a-f]{32})\Z", re.IGNORECASE)


@dataclass(frozen=True)
class CoverageAudit:
    sessions: int
    group_sessions: int
    sessions_with_tables: int
    sessions_without_tables: int
    groups_without_tables: int
    message_conversations_without_session: int
    conversations_in_multiple_shards: int
    unrecognized_message_tables: int
    complete_history_proven: bool = False


def audit_coverage(
    session_db: sqlite3.Connection, shards: Mapping[str, sqlite3.Connection],
) -> CoverageAudit:
    """Return aggregate mismatches; never return usernames or table identifiers."""
    if not shards or any(not isinstance(name, str) or not name for name in shards):
        raise ValueError("explicit shard identifiers are required")
    session_db.execute("PRAGMA query_only=ON")
    sessions: dict[str, bool] = {}
    try:
        for (username,) in session_db.execute("SELECT username FROM SessionTable"):
            if not isinstance(username, str) or not username:
                raise ValueError("session username missing or invalid")
            # MD5 is used solely to match the public upstream table naming scheme.
            digest = hashlib.md5(username.encode("utf-8"), usedforsecurity=False).hexdigest()
            if digest in sessions:
                raise ValueError("duplicate or ambiguous session identifier")
            sessions[digest] = username.endswith("@chatroom")
    except sqlite3.Error as exc:
        raise ValueError("could not inspect the session table") from exc

    inventory: dict[str, set[int]] = {}
    unknown = 0
    for shard_index, connection in enumerate(shards.values()):
        connection.execute("PRAGMA query_only=ON")
        try:
            tables = connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            for (name,) in tables:
                match = _TABLE.fullmatch(name)
                if match:
                    inventory.setdefault(match.group(1).lower(), set()).add(shard_index)
                elif name.lower().startswith(("msg_", "chat_")):
                    unknown += 1
        except sqlite3.Error as exc:
            raise ValueError("could not inspect message shard schema") from exc

    missing = sessions.keys() - inventory.keys()
    return CoverageAudit(
        sessions=len(sessions),
        group_sessions=sum(sessions.values()),
        sessions_with_tables=len(sessions.keys() & inventory.keys()),
        sessions_without_tables=len(missing),
        groups_without_tables=sum(sessions[key] for key in missing),
        message_conversations_without_session=len(inventory.keys() - sessions.keys()),
        conversations_in_multiple_shards=sum(len(names) > 1 for names in inventory.values()),
        unrecognized_message_tables=unknown,
    )
