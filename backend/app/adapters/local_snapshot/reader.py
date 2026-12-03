"""Read-only report adapter for existing frozen SQLite database copies.

It never discovers, opens, copies, or changes upstream databases. Only aggregate
statistics are retained in process memory; message payloads are never returned.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.research.snapshot_paging import SnapshotPager

_SHARD = re.compile(r"(?:biz_)?message(?:_\d+)?\.db\Z", re.IGNORECASE)
_TABLE = re.compile(r"(?:msg|chat)_([0-9a-f]{32})\Z", re.IGNORECASE)
_ACCOUNT_ID = re.compile(r"local-[0-9a-f]{16}\Z")
_CONVERSATION_ID = re.compile(r"[0-9a-f]{32}\Z")
_SIDECAR = ("-wal", "-shm", "-journal")
_REQUIRED_MESSAGE_COLUMNS = {
    "local_id",
    "server_id",
    "local_type",
    "sort_seq",
    "real_sender_id",
    "create_time",
    "message_content",
    "compress_content",
}
# Shanghai has been UTC+08:00 without daylight-saving changes for all of 2025.
_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")
_PAGE_SIZE = 500


@dataclass
class ConversationStats:
    conversation_id: str
    name: str
    kind: str
    message_count: int = 0
    active_days: Counter[str] = field(default_factory=Counter)
    hours: Counter[int] = field(default_factory=Counter)
    weekdays: Counter[int] = field(default_factory=Counter)
    raw_types: Counter[int | str] = field(default_factory=Counter)
    first_timestamp: int | None = None
    last_timestamp: int | None = None
    pages: int = 0
    tables: int = 0


@dataclass
class SnapshotStats:
    account_id: str
    account_label: str
    year: int
    all_time_matched_count: int
    year_message_count: int
    page_count: int
    matched_tables: int
    session_mapped_tables: int
    shard_name2id_mapped_tables: int
    excluded_tables: int
    excluded_all_time_count: int
    excluded_year_count: int
    unrecognized_tables: int
    session_count: int
    sessions_without_tables: int
    unknown_kind_conversations: int
    multi_table_conversations: int
    multi_table_year_rows: int
    timestamp_unknown_count: int
    source_min_timestamp: int | None
    source_max_timestamp: int | None
    actual_min_timestamp: int | None
    actual_max_timestamp: int | None
    monthly: list[int]
    daily: dict[str, int]
    hours: list[int]
    weekdays: list[int]
    raw_type_counts: dict[str, int]
    conversations: dict[str, ConversationStats]
    snapshot_digest: str = field(repr=False)
    file_digests: dict[str, str] = field(repr=False)
    other_snapshot_count: int = 0


def _digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def _connect_readonly(path: Path) -> sqlite3.Connection:
    if path.is_symlink() or not path.is_file():
        raise ValueError("snapshot database is unavailable")
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    connection.execute("PRAGMA query_only=ON")
    return connection


def _quote(identifier: str) -> str:
    if not _TABLE.fullmatch(identifier):
        raise ValueError("unsupported message table")
    return '"' + identifier.replace('"', '""') + '"'


def _sidecars(folder: Path) -> list[Path]:
    return [p for p in folder.iterdir() if p.is_file() and p.name.lower().endswith(_SIDECAR)]


def _year_bounds(year: int) -> tuple[int, int]:
    if isinstance(year, bool) or not isinstance(year, int) or year != 2025:
        raise ValueError("unsupported report year")
    start = int(datetime.combine(date(year, 1, 1), time.min, _TZ).timestamp())
    end = int(datetime.combine(date(year + 1, 1, 1), time.min, _TZ).timestamp())
    return start, end


def _account_inventory(folder: Path, year: int) -> dict[str, Any] | None:
    """Map each shard table to a SessionTable username hash; never trust folder names."""
    if _sidecars(folder):
        return None
    contact_path, session_path = folder / "contact.db", folder / "session.db"
    if not contact_path.is_file() or not session_path.is_file():
        return None
    shard_paths = sorted(p for p in folder.iterdir() if p.is_file() and _SHARD.fullmatch(p.name))
    database_paths = [contact_path, session_path, *shard_paths]
    if any(p.is_symlink() for p in database_paths):
        return None
    file_digests = {p.name: _digest(p) for p in database_paths}
    account_id = "local-" + file_digests["session.db"][:16]
    try:
        with _connect_readonly(contact_path) as contact, _connect_readonly(session_path) as session:
            if contact.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                return None
            if session.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                return None
            session_tables = {
                r[0] for r in session.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            contact_tables = {
                r[0] for r in contact.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "SessionTable" not in session_tables or "contact" not in contact_tables:
                return None
            session_map: dict[str, str] = {}
            for (username,) in session.execute("SELECT username FROM SessionTable"):
                if not isinstance(username, str) or not username.strip():
                    continue
                digest = hashlib.md5(username.encode("utf-8"), usedforsecurity=False).hexdigest()
                if digest in session_map:
                    return None
                session_map[digest] = username
            columns = {r[1] for r in contact.execute("PRAGMA table_info(contact)")}
            if not {"username", "remark", "nick_name"}.issubset(columns):
                return None
            names: dict[str, str] = {}
            contact_usernames: set[str] = set()
            for username, remark, nickname in contact.execute(
                "SELECT username,remark,nick_name FROM contact WHERE typeof(username)='text'"
            ):
                contact_usernames.add(username)
                label = remark if isinstance(remark, str) and remark.strip() else nickname
                if isinstance(label, str) and label.strip():
                    names[username] = label.strip()
            chatroom_usernames: set[str] = set()
            if "chat_room" in contact_tables:
                chatroom_columns = {r[1] for r in contact.execute("PRAGMA table_info(chat_room)")}
                if "username" in chatroom_columns:
                    chatroom_usernames = {
                        r[0]
                        for r in contact.execute(
                            "SELECT username FROM chat_room WHERE typeof(username)='text'"
                        )
                    }
        catalog = {}
        for digest, username in session_map.items():
            kind = (
                "group"
                if username.endswith("@chatroom") or username in chatroom_usernames
                else ("person" if username in contact_usernames else "unknown")
            )
            catalog[digest] = {
                "id": digest,
                "name": names.get(username, f"未命名会话 · {digest[:6]}"),
                "kind": kind,
            }

        matched: list[tuple[Path, str, str]] = []
        multiplicity: Counter[str] = Counter()
        mapping_sources: Counter[str] = Counter()
        excluded_tables = excluded_rows = excluded_year_rows = all_rows = matched_rows = 0
        unrecognized_tables = 0
        start, end = _year_bounds(year)
        for shard in shard_paths:
            with _connect_readonly(shard) as connection:
                if connection.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                    raise ValueError("message shard integrity check failed")
                tables = [
                    r[0]
                    for r in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                    )
                ]
                shard_session_map: dict[str, list[str]] = {}
                if "Name2Id" in tables:
                    name2id_columns = {
                        r[1] for r in connection.execute("PRAGMA table_info(Name2Id)")
                    }
                    if {"user_name", "is_session"}.issubset(name2id_columns):
                        for (username,) in connection.execute(
                            "SELECT user_name FROM Name2Id "
                            "WHERE typeof(user_name)='text' "
                            "AND typeof(is_session)='integer' AND is_session=1"
                        ):
                            if username:
                                digest = hashlib.md5(
                                    username.encode("utf-8"), usedforsecurity=False
                                ).hexdigest()
                                shard_session_map.setdefault(digest, []).append(username)
                for table in tables:
                    match = _TABLE.fullmatch(table)
                    if not match:
                        if table.lower().startswith(("msg_", "chat_")):
                            unrecognized_tables += 1
                        continue
                    q = _quote(table)
                    count = connection.execute(f"SELECT COUNT(*) FROM {q}").fetchone()[0]
                    all_rows += count
                    key = match.group(1).lower()
                    columns = {r[1] for r in connection.execute(f"PRAGMA table_info({q})")}
                    username = session_map.get(key)
                    mapping_source = "session_table" if username is not None else None
                    if username is None and len(shard_session_map.get(key, ())) == 1:
                        username = shard_session_map[key][0]
                        mapping_source = "shard_name2id_is_session"
                        kind = (
                            "group"
                            if username.endswith("@chatroom") or username in chatroom_usernames
                            else ("person" if username in contact_usernames else "unknown")
                        )
                        catalog[key] = {
                            "id": key,
                            "name": names.get(username, f"未命名会话 · {key[:6]}"),
                            "kind": kind,
                        }
                    if (
                        username is None
                        or mapping_source is None
                        or not _REQUIRED_MESSAGE_COLUMNS.issubset(columns)
                    ):
                        excluded_tables += 1
                        excluded_rows += count
                        if "create_time" in columns:
                            excluded_year_rows += connection.execute(
                                f"SELECT COUNT(*) FROM {q} WHERE typeof(create_time)='integer' "
                                "AND create_time>=? AND create_time<?",
                                (start, end),
                            ).fetchone()[0]
                        continue
                    matched.append((shard, table, key))
                    mapping_sources[mapping_source] += 1
                    multiplicity[key] += 1
                    matched_rows += count
        if not matched:
            return None
        snapshot_digest = hashlib.sha256(
            "\n".join(f"{name}:{digest}" for name, digest in sorted(file_digests.items())).encode()
        ).hexdigest()
        return {
            "folder": folder,
            "files": database_paths,
            "file_digests": file_digests,
            "account_id": account_id,
            "account_label": f"匿名本地账号 · {file_digests['session.db'][:8]}",
            "session_count": len(session_map),
            "session_digests": set(session_map),
            "conversations": catalog,
            "matched": matched,
            "matched_tables": len(matched),
            "mapping_sources": mapping_sources,
            "excluded_tables": excluded_tables,
            "excluded_rows": excluded_rows,
            "excluded_year_rows": excluded_year_rows,
            "all_rows": all_rows,
            "unrecognized_tables": unrecognized_tables,
            "matched_rows": matched_rows,
            "table_multiplicity": multiplicity,
            "snapshot_digest": snapshot_digest,
        }
    except (OSError, sqlite3.Error, ValueError):
        return None


def _scan_inventory(inventory: dict[str, Any], year: int) -> SnapshotStats:
    start, end = _year_bounds(year)
    conversations = {
        key: ConversationStats(key, value["name"], value["kind"])
        for key, value in inventory["conversations"].items()
    }
    monthly = [0] * 12
    daily: Counter[str] = Counter()
    hours: Counter[int] = Counter()
    weekdays: Counter[int] = Counter()
    all_types: Counter[int | str] = Counter()
    all_time = page_count = unknown_times = 0
    source_min = source_max = actual_min = actual_max = None
    connections: dict[Path, sqlite3.Connection] = {}
    try:
        for shard, table, conversation_id in inventory["matched"]:
            connection = connections.get(shard)
            if connection is None:
                connection = _connect_readonly(shard)
                connections[shard] = connection
            pager = SnapshotPager(
                connection,
                snapshot_id=inventory["file_digests"][shard.name],
                scope=f"{inventory['account_id']}:{shard.name}:{conversation_id}",
                table=table,
            )
            stats = conversations[conversation_id]
            stats.tables += 1
            while True:
                batch = pager.read_message_batch(_PAGE_SIZE)
                if batch.records:
                    page_count += 1
                    stats.pages += 1
                for record in batch.records:
                    all_time += 1
                    raw_type = record.local_type
                    key: int | str = (
                        raw_type
                        if isinstance(raw_type, int) and not isinstance(raw_type, bool)
                        else "unknown"
                    )
                    all_types[key] += 1
                    timestamp = record.create_time
                    if (
                        not isinstance(timestamp, int)
                        or isinstance(timestamp, bool)
                        or timestamp <= 0
                    ):
                        unknown_times += 1
                        continue
                    source_min = timestamp if source_min is None else min(source_min, timestamp)
                    source_max = timestamp if source_max is None else max(source_max, timestamp)
                    if not start <= timestamp < end:
                        continue
                    instant = datetime.fromtimestamp(timestamp, _TZ)
                    day = instant.date().isoformat()
                    monthly[instant.month - 1] += 1
                    daily[day] += 1
                    hours[instant.hour] += 1
                    weekdays[instant.weekday()] += 1
                    stats.message_count += 1
                    stats.active_days[day] += 1
                    stats.hours[instant.hour] += 1
                    stats.weekdays[instant.weekday()] += 1
                    stats.raw_types[key] += 1
                    stats.first_timestamp = (
                        timestamp
                        if stats.first_timestamp is None
                        else min(stats.first_timestamp, timestamp)
                    )
                    stats.last_timestamp = (
                        timestamp
                        if stats.last_timestamp is None
                        else max(stats.last_timestamp, timestamp)
                    )
                    actual_min = timestamp if actual_min is None else min(actual_min, timestamp)
                    actual_max = timestamp if actual_max is None else max(actual_max, timestamp)
                if batch.done:
                    break
    finally:
        for connection in connections.values():
            connection.close()
    if all_time != inventory["matched_rows"]:
        raise ValueError("paged read count differs from table inventory")
    if _sidecars(inventory["folder"]):
        raise ValueError("snapshot sidecar appeared during read")
    for path in inventory["files"]:
        if _digest(path) != inventory["file_digests"][path.name]:
            raise ValueError("snapshot hash changed during read")
    multi = {key for key, n in inventory["table_multiplicity"].items() if n > 1}
    multi_rows = sum(conversations[key].message_count for key in multi)
    return SnapshotStats(
        account_id=inventory["account_id"],
        account_label=inventory["account_label"],
        year=year,
        all_time_matched_count=all_time,
        year_message_count=sum(monthly),
        page_count=page_count,
        matched_tables=inventory["matched_tables"],
        session_mapped_tables=inventory["mapping_sources"]["session_table"],
        shard_name2id_mapped_tables=inventory["mapping_sources"]["shard_name2id_is_session"],
        excluded_tables=inventory["excluded_tables"],
        excluded_all_time_count=inventory["excluded_rows"],
        excluded_year_count=inventory["excluded_year_rows"],
        unrecognized_tables=inventory["unrecognized_tables"],
        session_count=inventory["session_count"],
        sessions_without_tables=len(
            inventory["session_digests"] - set(inventory["table_multiplicity"])
        ),
        unknown_kind_conversations=sum(x.kind == "unknown" for x in conversations.values()),
        multi_table_conversations=len(multi),
        multi_table_year_rows=multi_rows,
        timestamp_unknown_count=unknown_times,
        source_min_timestamp=source_min,
        source_max_timestamp=source_max,
        actual_min_timestamp=actual_min,
        actual_max_timestamp=actual_max,
        monthly=monthly,
        daily=dict(sorted(daily.items())),
        hours=[hours[i] for i in range(24)],
        weekdays=[weekdays[i] for i in range(7)],
        raw_type_counts={
            str(key): value for key, value in sorted(all_types.items(), key=lambda x: str(x[0]))
        },
        conversations=conversations,
        snapshot_digest=inventory["snapshot_digest"],
        file_digests=inventory["file_digests"],
    )


@lru_cache(maxsize=2)
def load_real_snapshot(root_text: str, year: int = 2025) -> SnapshotStats:
    """Select the structurally richest existing copy by verified mapped data size."""
    _year_bounds(year)
    supplied_root = Path(root_text)
    if supplied_root.is_symlink() or not supplied_root.is_dir():
        raise ValueError("private snapshot directory is unavailable")
    root = supplied_root.resolve()
    inventories = []
    for folder in root.iterdir():
        if folder.is_dir() and not folder.is_symlink():
            inventory = _account_inventory(folder, year)
            if inventory is not None:
                inventories.append(inventory)
    if not inventories:
        raise ValueError("no valid frozen local snapshot was found")
    inventories.sort(
        key=lambda item: (item["matched_rows"], item["matched_tables"], item["session_count"]),
        reverse=True,
    )
    chosen = inventories[0]
    stats = _scan_inventory(chosen, year)
    # Other snapshots are deliberately not merged into the selected account.
    stats.other_snapshot_count = len(inventories) - 1
    return stats


def report_for_scope(
    stats: SnapshotStats,
    *,
    kind: str,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    """Build a scope-isolated response containing aggregates only, never message bodies."""
    if kind not in {"all", "person", "group"}:
        raise ValueError("invalid report scope")
    if kind == "all":
        if conversation_id is not None:
            raise ValueError("all-chat scope cannot select a conversation")
        selected = [item for item in stats.conversations.values() if item.message_count]
    else:
        if not isinstance(conversation_id, str) or not _CONVERSATION_ID.fullmatch(conversation_id):
            raise ValueError("a conversation is required")
        item = stats.conversations.get(conversation_id)
        if item is None or item.kind != kind or not item.message_count:
            raise ValueError("conversation is outside the selected scope")
        selected = [item]
    month_counts = [0] * 12
    daily: Counter[str] = Counter()
    hours: Counter[int] = Counter()
    weekdays: Counter[int] = Counter()
    raw_types: Counter[int | str] = Counter()
    for item in selected:
        for day, count in item.active_days.items():
            daily[day] += count
            month_counts[int(day[5:7]) - 1] += count
        hours.update(item.hours)
        weekdays.update(item.weekdays)
        raw_types.update(item.raw_types)
    total = sum(month_counts)
    multitable = [item for item in selected if item.tables > 1]
    multitable_rows = sum(item.message_count for item in multitable)
    status = (
        "partial"
        if (
            stats.excluded_tables
            or stats.unrecognized_tables
            or stats.sessions_without_tables
            or stats.unknown_kind_conversations
            or stats.multi_table_conversations
            or stats.timestamp_unknown_count
        )
        else "observed_snapshot_only"
    )
    min_ts = min((item.first_timestamp for item in selected if item.first_timestamp), default=None)
    max_ts = max((item.last_timestamp for item in selected if item.last_timestamp), default=None)
    catalog = [
        {
            "id": item.conversation_id,
            "name": item.name,
            "kind": item.kind,
            "messages": item.message_count,
            "tables": item.tables,
        }
        for item in sorted(stats.conversations.values(), key=lambda x: (-x.message_count, x.name))
        if item.message_count and item.kind in {"person", "group"}
    ]
    return {
        "source": "real",
        "account_id": stats.account_id,
        "account_label": stats.account_label,
        "year": stats.year,
        "kind": kind,
        "conversation_id": conversation_id,
        "conversation_name": selected[0].name if kind != "all" else None,
        "total_messages": total,
        "actual_min_timestamp": min_ts,
        "actual_max_timestamp": max_ts,
        # Null months mean no confirmed records in the included snapshot set.
        "monthly": [count if count else None for count in month_counts],
        "daily": dict(sorted(daily.items())),
        "hours": [hours[i] for i in range(24)],
        "weekdays": [weekdays[i] for i in range(7)],
        "threads": [
            {
                "id": item.conversation_id,
                "name": item.name,
                "kind": item.kind,
                "members": None,
                "count": item.message_count,
                "outgoing": None,
            }
            for item in sorted(selected, key=lambda x: (-x.message_count, x.name))
        ],
        "conversations": catalog,
        "types_summary": (
            [{"name": "未验证类型（保留原始值）", "count": total, "percent": 100}] if total else []
        ),
        "raw_type_counts": {
            str(key): value for key, value in sorted(raw_types.items(), key=lambda x: str(x[0]))
        },
        "coverage": {
            "status": status,
            "complete_year": False,
            "date_start": datetime.fromtimestamp(min_ts, _TZ).date().isoformat()
            if min_ts
            else None,
            "date_end": datetime.fromtimestamp(max_ts, _TZ).date().isoformat() if max_ts else None,
            "matched_messages_in_selected_snapshots": total,
            "all_time_matched_messages": stats.all_time_matched_count,
            "matched_tables": stats.matched_tables,
            "session_table_mapped_tables": stats.session_mapped_tables,
            "shard_name2id_is_session_mapped_tables": stats.shard_name2id_mapped_tables,
            "excluded_tables": stats.excluded_tables,
            "other_snapshots_not_merged": stats.other_snapshot_count,
            "excluded_all_time_rows": stats.excluded_all_time_count,
            "excluded_selected_year_rows": stats.excluded_year_count,
            "unrecognized_message_tables": stats.unrecognized_tables,
            "pages_read_rowid_ascending": stats.page_count,
            "unmapped_sessions": stats.sessions_without_tables,
            "unclassified_conversations": stats.unknown_kind_conversations,
            "multi_table_conversations": len(multitable),
            "multi_table_rows_retained": multitable_rows,
            "cross_shard_deduplication": False,
            "unknown_timestamps": stats.timestamp_unknown_count,
            "message_type_mapping_verified": False,
            "sender_direction_verified": False,
            "snapshot_hash_stable": True,
            "read_only": True,
        },
    }
