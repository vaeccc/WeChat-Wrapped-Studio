"""Verify keyset pagination on a caller-supplied, immutable SQLite snapshot.

The caller must open an independently verified snapshot in SQLite read-only mode.
This research utility never discovers or opens upstream files and does not establish
whether all shards or conversations are present in a snapshot.
"""

import re
import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class Checkpoint:
    snapshot_id: str
    scope: str
    table: str
    total: int
    last_rowid: int
    processed: int


@dataclass(frozen=True)
class Batch:
    checkpoint: Checkpoint
    minimum_time: int | None
    maximum_time: int | None
    count: int
    done: bool


@dataclass(frozen=True)
class MessageRecord:
    """Bounded page fields needed for local report statistics; no message body."""

    rowid: int
    local_id: int
    server_id: object | None
    local_type: object | None
    sort_seq: object | None
    real_sender_id: object | None
    create_time: object | None


@dataclass(frozen=True)
class RecordBatch:
    checkpoint: Checkpoint
    records: tuple[MessageRecord, ...]
    done: bool


def _table(conn: sqlite3.Connection, name: str) -> str:
    # Accept exact names only; never interpolate unchecked identifiers.
    if not re.fullmatch(r"(?:msg|chat)_[0-9a-f]{32}", name, re.IGNORECASE):
        raise ValueError("unsupported message table name")
    found = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    if not found:
        raise ValueError("message table not found")
    return '"' + name.replace('"', '""') + '"'


class SnapshotPager:
    """One validated table scan on an immutable, already-open snapshot."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        snapshot_id: str,
        scope: str,
        table: str,
        checkpoint: Checkpoint | None = None,
    ):
        self.conn = conn
        self.snapshot_id = snapshot_id
        self.scope = scope
        self.table = table
        self._setup(checkpoint)

    def _setup(self, checkpoint: Checkpoint | None) -> None:
        conn, snapshot_id, scope, table = self.conn, self.snapshot_id, self.scope, self.table
        if not re.fullmatch(r"[0-9a-f]{64}", snapshot_id) or not scope:
            raise ValueError("a snapshot hash and explicit scope are required")
        conn.execute("PRAGMA query_only=ON")
        self.quoted = _table(conn, table)
        quoted = self.quoted
        # No inferred identity: duplicates and NULL are errors, even if content matches.
        total, distinct_ids, present_ids, minimum_rowid = conn.execute(
            f"SELECT count(*), count(DISTINCT local_id), count(local_id), min(rowid) FROM {quoted}"
        ).fetchone()
        if total != distinct_ids or total != present_ids:
            raise ValueError("missing or duplicate local message IDs")
        if minimum_rowid is not None and minimum_rowid <= 0:
            raise ValueError("non-positive rowid is unsupported")
        self.total = total
        self.cursor = 0
        self.processed = 0
        if checkpoint is not None:
            if (checkpoint.snapshot_id, checkpoint.scope, checkpoint.table, checkpoint.total) != (
                snapshot_id,
                scope,
                table,
                total,
            ):
                raise ValueError("checkpoint scope or snapshot mismatch")
            cursor, processed = checkpoint.last_rowid, checkpoint.processed
            if cursor <= 0 or processed <= 0 or processed > total:
                raise ValueError("invalid checkpoint")
            observed = conn.execute(
                f"SELECT count(*) FROM {quoted} WHERE rowid <= ?", (cursor,)
            ).fetchone()[0]
            exists = conn.execute(f"SELECT 1 FROM {quoted} WHERE rowid = ?", (cursor,)).fetchone()
            if observed != processed or not exists:
                raise ValueError("checkpoint is not a verified page boundary")
            self.cursor, self.processed = cursor, processed

    def read_batch(self, page_size: int = 500) -> Batch:
        """Read identities and times only; report counts but not message content."""
        conn, quoted = self.conn, self.quoted
        cursor, processed, total = self.cursor, self.processed, self.total
        snapshot_id, scope, table = self.snapshot_id, self.scope, self.table
        return self._read(
            conn, quoted, cursor, processed, total, snapshot_id, scope, table, page_size
        )

    def read_message_batch(self, page_size: int = 500) -> RecordBatch:
        """Page report fields by rowid, preserving IDs/type/sender refs without bodies."""
        if (
            isinstance(page_size, bool)
            or not isinstance(page_size, int)
            or not 1 <= page_size <= 500
        ):
            raise ValueError("page size must be between 1 and 500")
        cursor, processed = self.cursor, self.processed
        rows = self.conn.execute(
            f"SELECT rowid,local_id,server_id,local_type,sort_seq,real_sender_id,create_time "
            f"FROM {self.quoted} WHERE rowid>? ORDER BY rowid LIMIT ?",
            (cursor, page_size),
        ).fetchall()
        records = []
        for row in rows:
            rid, local_id, server_id, raw_type, sort_seq, sender, timestamp = row
            if not isinstance(rid, int) or rid <= cursor or not isinstance(local_id, int):
                raise ValueError("invalid message identity or non-advancing cursor")
            cursor = rid
            records.append(
                MessageRecord(rid, local_id, server_id, raw_type, sort_seq, sender, timestamp)
            )
        processed += len(records)
        if not records and processed != self.total:
            raise ValueError("pagination stopped before the table count")
        if processed > self.total:
            raise ValueError("pagination exceeded the table count")
        self.cursor, self.processed = cursor, processed
        checkpoint = Checkpoint(
            self.snapshot_id, self.scope, self.table, self.total, cursor, processed
        )
        return RecordBatch(checkpoint, tuple(records), processed == self.total)

    def _read(self, conn, quoted, cursor, processed, total, snapshot_id, scope, table, page_size):
        if (
            isinstance(page_size, bool)
            or not isinstance(page_size, int)
            or not 1 <= page_size <= 500
        ):
            raise ValueError("page size must be between 1 and 500")
        rows = conn.execute(
            f"SELECT rowid, local_id, create_time FROM {quoted} WHERE rowid > ? "
            "ORDER BY rowid LIMIT ?",
            (cursor, page_size),
        ).fetchall()
        times = []
        for rid, local_id, timestamp in rows:
            if not isinstance(rid, int) or rid <= cursor or not isinstance(local_id, int):
                raise ValueError("invalid message identity or non-advancing cursor")
            if not isinstance(timestamp, int) or timestamp <= 0:
                raise ValueError("invalid message timestamp")
            cursor = rid
            times.append(timestamp)
        processed += len(rows)
        if not rows and processed != total:
            raise ValueError("pagination stopped before the table count")
        if processed > total:
            raise ValueError("pagination exceeded the table count")
        self.cursor, self.processed = cursor, processed
        next_checkpoint = Checkpoint(snapshot_id, scope, table, total, cursor, processed)
        return Batch(
            next_checkpoint,
            min(times, default=None),
            max(times, default=None),
            len(rows),
            processed == total,
        )
