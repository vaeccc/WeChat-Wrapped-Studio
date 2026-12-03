"""Assess sender-reference coverage on one already-open offline shard.

An exact Name2Id match is only a candidate until the caller has independently
verified the supplied account identity. No usernames or message contents are returned.
"""

import re
import sqlite3
from dataclasses import dataclass

_MESSAGE_TABLE = re.compile(r"(?:msg|chat)_[0-9a-f]{32}\Z", re.IGNORECASE)


@dataclass(frozen=True)
class SenderAudit:
    message_tables: int
    unrecognized_message_tables: int
    messages: int
    candidate_identity_found: bool
    candidate_self_messages: int | None
    candidate_nonself_messages: int | None
    sender_reference_missing: int
    sender_reference_present: int
    direction_verified: bool = False


def audit_sender_references(
    connection: sqlite3.Connection, *, account_candidate: str,
) -> SenderAudit:
    """Inspect a single account/shard snapshot; never return an ID or account name.

    Unmapped senders are counted separately and never interpreted as incoming.
    The caller must verify shard ownership, snapshot consistency and the candidate
    independently; neither the directory name nor this lookup proves identity.
    """
    if not isinstance(account_candidate, str) or not account_candidate.strip():
        raise ValueError("an explicit account identity candidate is required")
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
        if not names:
            return SenderAudit(
                message_tables=0, unrecognized_message_tables=unknown, messages=0,
                candidate_identity_found=False, candidate_self_messages=None,
                candidate_nonself_messages=None, sender_reference_missing=0,
                sender_reference_present=0,
            )
        matches = connection.execute(
            "SELECT rowid FROM Name2Id WHERE user_name = ? LIMIT 2", (account_candidate,)
        ).fetchall()
        if len(matches) > 1:
            raise ValueError("account identity is ambiguous within the shard")
        candidate_row = matches[0][0] if matches else None
        total = missing = present = self_count = nonself = 0
        for name in names:
            quoted = '"' + name.replace('"', '""') + '"'
            # Only a resolvable Name2Id row with a nonempty text username is a
            # known sender reference; no assumption is made about message type.
            count, unresolved, resolved, self_rows, nonself_rows = connection.execute(
                f"SELECT COUNT(*), "
                "COALESCE(SUM(CASE WHEN n.rowid IS NULL OR typeof(n.user_name) != 'text' "
                "OR n.user_name = '' THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN n.rowid IS NOT NULL AND typeof(n.user_name) = 'text' "
                "AND n.user_name != '' THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN n.rowid = ? THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN n.rowid != ? AND typeof(n.user_name) = 'text' "
                "AND n.user_name != '' THEN 1 ELSE 0 END), 0) "
                f"FROM {quoted} AS m LEFT JOIN Name2Id AS n ON m.real_sender_id = n.rowid",
                (candidate_row, candidate_row),
            ).fetchone()
            total += count
            missing += unresolved
            present += resolved
            self_count += self_rows
            nonself += nonself_rows
    except sqlite3.Error as exc:
        raise ValueError("could not inspect sender references") from exc
    return SenderAudit(
        message_tables=len(names), unrecognized_message_tables=unknown,
        messages=total, candidate_identity_found=bool(matches),
        candidate_self_messages=self_count if matches else None,
        candidate_nonself_messages=nonself if matches else None,
        sender_reference_missing=missing, sender_reference_present=present,
    )
