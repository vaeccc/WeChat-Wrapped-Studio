"""Isolated, opt-in local message cache, not wired into production routes.

Only the project-owned cache path is opened here. No upstream database or API
is accessed. A committed batch means durable local storage, not complete history.
"""

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from app.adapters.wechat_data_analysis.schema import NormalizedMessage
from app.storage.catalog_models import ContactIndex, ConversationIndex

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_CACHE_NAME = "wrapped-cache.sqlite3"


@dataclass(frozen=True)
class Scope:
    account: str
    conversation: str
    snapshot: str

    def validate(self) -> None:
        if (not isinstance(self.account, str) or not self.account.strip()
                or not isinstance(self.conversation, str) or not self.conversation.strip()):
            raise ValueError("explicit account and conversation are required")
        if not isinstance(self.snapshot, str) or not re.fullmatch(r"[0-9a-f]{64}", self.snapshot):
            raise ValueError("snapshot SHA-256 is required")


@dataclass(frozen=True)
class CacheState:
    cursor: int
    message_count: int
    source_exhausted: bool
    coverage: str = "unverified"
    state: str = "not_started"
    observed_min_timestamp: int | None = None
    observed_max_timestamp: int | None = None
    unknown_timestamps: int | None = None
    error_code: str | None = None
    preexisting_untracked: bool = False


@dataclass(frozen=True)
class CatalogProgress:
    cursor: int = 0
    item_count: int = 0
    state: str = "not_started"
    error_code: str | None = None
    coverage: str = "unverified"


def _private_cache_path() -> Path:
    root = _PROJECT_ROOT.resolve(strict=True)
    runtime = root / ".runtime"
    cache_dir = runtime / "cache"
    for directory in (runtime, cache_dir):
        if (directory.is_symlink()
                or (hasattr(directory, "is_junction") and directory.is_junction())):
            raise ValueError("cache directories must not be links or junctions")
        directory.mkdir(exist_ok=True)
        if directory.resolve(strict=True).parent != directory.parent.resolve(strict=True):
            raise ValueError("cache directory escaped the project")
    path = cache_dir / _CACHE_NAME
    if path.is_symlink() or (path.exists() and path.stat().st_nlink != 1):
        raise ValueError("cache database must not be a link")
    if path.resolve().parent != cache_dir.resolve(strict=True):
        raise ValueError("cache database escaped the project")
    return path


def open_private_cache() -> "MessageCache":
    """Open only the fixed project-owned cache, explicitly and on demand."""
    conn = sqlite3.connect(_private_cache_path(), isolation_level=None)
    try:
        return MessageCache(conn)
    except Exception:
        conn.close()
        raise


class MessageCache:
    """Transactional storage with strict scope and monotonic batch checkpoints.

    Internal constructor accepts a connection for tests. Application callers must
    use open_private_cache(), never an upstream or caller-selected database.
    """

    def __init__(self, conn: sqlite3.Connection):
        databases = conn.execute("PRAGMA database_list").fetchall()
        expected = _private_cache_path().resolve()
        if (len(databases) != 1 or databases[0][1] != "main" or not databases[0][2]
                or Path(databases[0][2]).resolve() != expected):
            raise ValueError("connection is not the project-owned cache")
        self._conn = conn
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS cache_scopes (
              account TEXT NOT NULL, conversation TEXT NOT NULL, snapshot TEXT NOT NULL,
              cursor INTEGER NOT NULL DEFAULT 0, message_count INTEGER NOT NULL DEFAULT 0,
              source_exhausted INTEGER NOT NULL DEFAULT 0,
              PRIMARY KEY(account, conversation, snapshot)
            );
            CREATE TABLE IF NOT EXISTS cache_messages (
              account TEXT NOT NULL, conversation TEXT NOT NULL, snapshot TEXT NOT NULL,
              message_id TEXT NOT NULL, message_json TEXT NOT NULL,
              PRIMARY KEY(account, conversation, snapshot, message_id),
              FOREIGN KEY(account, conversation, snapshot)
                REFERENCES cache_scopes(account, conversation, snapshot)
            );
            CREATE TABLE IF NOT EXISTS message_coverage (
              account TEXT NOT NULL, conversation TEXT NOT NULL, snapshot TEXT NOT NULL,
              observed_min INTEGER, observed_max INTEGER, unknown_times INTEGER NOT NULL DEFAULT 0,
              error_code TEXT, preexisting_untracked INTEGER NOT NULL DEFAULT 0,
              PRIMARY KEY(account, conversation, snapshot),
              FOREIGN KEY(account, conversation, snapshot)
                REFERENCES cache_scopes(account, conversation, snapshot)
            );
            CREATE TABLE IF NOT EXISTS catalog_accounts (
              account TEXT NOT NULL, snapshot TEXT NOT NULL,
              PRIMARY KEY(account, snapshot)
            );
            CREATE TABLE IF NOT EXISTS catalog_contacts (
              account TEXT NOT NULL, snapshot TEXT NOT NULL, username TEXT NOT NULL,
              data TEXT NOT NULL, PRIMARY KEY(account, snapshot, username),
              FOREIGN KEY(account, snapshot) REFERENCES catalog_accounts(account, snapshot)
            );
            CREATE TABLE IF NOT EXISTS catalog_conversations (
              account TEXT NOT NULL, snapshot TEXT NOT NULL, conversation TEXT NOT NULL,
              data TEXT NOT NULL, PRIMARY KEY(account, snapshot, conversation),
              FOREIGN KEY(account, snapshot) REFERENCES catalog_accounts(account, snapshot)
            );
            CREATE TABLE IF NOT EXISTS catalog_progress (
              account TEXT NOT NULL, snapshot TEXT NOT NULL, category TEXT NOT NULL,
              cursor INTEGER NOT NULL, item_count INTEGER NOT NULL, state TEXT NOT NULL,
              error_code TEXT, PRIMARY KEY(account, snapshot, category),
              FOREIGN KEY(account, snapshot) REFERENCES catalog_accounts(account, snapshot)
            );
        """)

    def close(self) -> None:
        self._conn.close()

    def save_catalog(
        self, *, account: str, snapshot: str, contacts: list[ContactIndex],
        conversations: list[ConversationIndex],
    ) -> None:
        """Persist a scoped index batch; inconsistent repeats abort the entire batch."""
        Scope(account, "catalog", snapshot).validate()
        if not isinstance(contacts, list) or not isinstance(conversations, list):
            raise ValueError("invalid catalog batch")
        if len(contacts) + len(conversations) > 500:
            raise ValueError("catalog batch exceeds 500 entries")
        prepared: list[tuple[str, str, str]] = []
        for entries, model, table, field in (
            (contacts, ContactIndex, "catalog_contacts", "username"),
            (conversations, ConversationIndex, "catalog_conversations", "conversation_id"),
        ):
            seen = set()
            for entry in entries:
                if not isinstance(entry, model) or (entry.account_id, entry.snapshot_id) != (
                    account, snapshot
                ):
                    raise ValueError("catalog entry scope mismatch")
                identifier = getattr(entry, field)
                if identifier in seen:
                    raise ValueError("duplicate catalog ID in batch")
                seen.add(identifier)
                prepared.append((table, identifier, json.dumps(
                    entry.model_dump(), ensure_ascii=False, sort_keys=True
                )))
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            self._conn.execute(
                "INSERT OR IGNORE INTO catalog_accounts(account,snapshot) VALUES (?,?)",
                (account, snapshot),
            )
            for table, identifier, payload in prepared:
                category = "contacts" if table == "catalog_contacts" else "conversations"
                if self._conn.execute(
                    "SELECT 1 FROM catalog_progress WHERE account=? AND snapshot=? AND category=?",
                    (account, snapshot, category),
                ).fetchone():
                    raise ValueError("catalog category is managed by paged import")
                # Table and identifier column are fixed internal literals.
                column = "username" if table == "catalog_contacts" else "conversation"
                existing = self._conn.execute(
                    f"SELECT data FROM {table} WHERE account=? AND snapshot=? AND {column}=?",
                    (account, snapshot, identifier),
                ).fetchone()
                if existing is not None and existing[0] != payload:
                    raise ValueError("conflicting catalog entry")
                if existing is None:
                    self._conn.execute(
                        f"INSERT INTO {table}(account,snapshot,{column},data) VALUES (?,?,?,?)",
                        (account, snapshot, identifier, payload),
                    )
            self._conn.execute("COMMIT")
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def list_accounts(self) -> list[tuple[str, str]]:
        """Return locally indexed account/snapshot pairs, never infer source availability."""
        return self._conn.execute(
            "SELECT account,snapshot FROM catalog_accounts ORDER BY account,snapshot"
        ).fetchall()

    def catalog_state(self, *, account: str, snapshot: str, category: str) -> CatalogProgress:
        Scope(account, "catalog", snapshot).validate()
        if category not in ("contacts", "conversations"):
            raise ValueError("invalid catalog category")
        row = self._conn.execute(
            "SELECT cursor,item_count,state,error_code FROM catalog_progress "
            "WHERE account=? AND snapshot=? AND category=?", (account, snapshot, category),
        ).fetchone()
        if not row:
            return CatalogProgress()
        cursor, count, state, error = row
        if (not isinstance(cursor, int) or cursor < 0 or not isinstance(count, int) or count < 0
                or state not in ("reading", "failed", "exhausted_unverified")
                or (state == "failed" and error not in (
                    "source_error", "integrity_error", "interrupted"
                )) or (state != "failed" and error is not None)):
            raise ValueError("corrupt catalog progress")
        return CatalogProgress(cursor, count, state, error)

    def save_catalog_batch(
        self, *, account: str, snapshot: str, category: str,
        entries: list[ContactIndex] | list[ConversationIndex], expected_cursor: int,
        next_cursor: int, source_exhausted: bool = False,
    ) -> CatalogProgress:
        """Atomically save a category page and checkpoint; source end is not completeness."""
        Scope(account, "catalog", snapshot).validate()
        if category not in ("contacts", "conversations"):
            raise ValueError("invalid catalog category")
        if (not isinstance(expected_cursor, int) or isinstance(expected_cursor, bool)
                or not isinstance(next_cursor, int) or isinstance(next_cursor, bool)
                or expected_cursor < 0 or next_cursor <= expected_cursor
                or not isinstance(source_exhausted, bool)):
            raise ValueError("invalid catalog cursor or status")
        if not isinstance(entries, list) or len(entries) > 500:
            raise ValueError("invalid catalog batch")
        table, column, model, field = (
            ("catalog_contacts", "username", ContactIndex, "username")
            if category == "contacts" else
            ("catalog_conversations", "conversation", ConversationIndex, "conversation_id")
        )
        prepared = []
        seen = set()
        for entry in entries:
            if not isinstance(entry, model) or (entry.account_id, entry.snapshot_id) != (
                account, snapshot
            ):
                raise ValueError("catalog entry scope mismatch")
            identifier = getattr(entry, field)
            if identifier in seen:
                raise ValueError("duplicate catalog ID in batch")
            seen.add(identifier)
            prepared.append((account, snapshot, identifier, json.dumps(
                entry.model_dump(), ensure_ascii=False, sort_keys=True
            )))
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            current = self.catalog_state(account=account, snapshot=snapshot, category=category)
            actual = self._conn.execute(
                f"SELECT count(*) FROM {table} WHERE account=? AND snapshot=?", (account, snapshot)
            ).fetchone()[0]
            if (current.cursor != expected_cursor or current.state == "exhausted_unverified"
                    or actual != current.item_count):
                raise ValueError("stale cursor or inconsistent catalog state")
            self._conn.execute(
                "INSERT OR IGNORE INTO catalog_accounts(account,snapshot) VALUES (?,?)",
                (account, snapshot),
            )
            self._conn.executemany(
                f"INSERT INTO {table}(account,snapshot,{column},data) VALUES (?,?,?,?)", prepared,
            )
            state = "exhausted_unverified" if source_exhausted else "reading"
            self._conn.execute(
                "INSERT INTO catalog_progress(account,snapshot,category,cursor,item_count,state) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(account,snapshot,category) DO UPDATE SET "
                "cursor=excluded.cursor,item_count=excluded.item_count,state=excluded.state,"
                "error_code=NULL",
                (account, snapshot, category, next_cursor,
                 current.item_count + len(prepared), state),
            )
            self._conn.execute("COMMIT")
        except sqlite3.IntegrityError as exc:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise ValueError("duplicate catalog ID in scope") from exc
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        return self.catalog_state(account=account, snapshot=snapshot, category=category)

    def mark_catalog_failure(
        self, *, account: str, snapshot: str, category: str, expected_cursor: int, error_code: str,
    ) -> CatalogProgress:
        """Record a bounded, content-free error without advancing a checkpoint."""
        Scope(account, "catalog", snapshot).validate()
        if (category not in ("contacts", "conversations")
                or error_code not in ("source_error", "integrity_error", "interrupted")
                or not isinstance(expected_cursor, int) or isinstance(expected_cursor, bool)
                or expected_cursor < 0):
            raise ValueError("invalid catalog failure")
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            current = self.catalog_state(account=account, snapshot=snapshot, category=category)
            table = "catalog_contacts" if category == "contacts" else "catalog_conversations"
            actual = self._conn.execute(
                f"SELECT count(*) FROM {table} WHERE account=? AND snapshot=?", (account, snapshot)
            ).fetchone()[0]
            if (current.cursor != expected_cursor or current.state == "exhausted_unverified"
                    or actual != current.item_count):
                raise ValueError("stale cursor or inconsistent catalog state")
            self._conn.execute(
                "INSERT OR IGNORE INTO catalog_accounts(account,snapshot) VALUES (?,?)",
                (account, snapshot),
            )
            self._conn.execute(
                "INSERT INTO catalog_progress(account,snapshot,category,cursor,item_count,state,"
                "error_code) VALUES (?,?,?,?,?,'failed',?) "
                "ON CONFLICT(account,snapshot,category) DO UPDATE SET "
                "state='failed',error_code=excluded.error_code",
                (account, snapshot, category, current.cursor, current.item_count, error_code),
            )
            self._conn.execute("COMMIT")
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        return self.catalog_state(account=account, snapshot=snapshot, category=category)

    def remove_catalog(self, *, account: str, snapshot: str) -> tuple[int, int]:
        """Remove an account/snapshot index only; message caches are separate."""
        Scope(account, "catalog", snapshot).validate()
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            self._conn.execute(
                "DELETE FROM catalog_progress WHERE account=? AND snapshot=?", (account, snapshot)
            )
            contacts = self._conn.execute(
                "DELETE FROM catalog_contacts WHERE account=? AND snapshot=?", (account, snapshot)
            ).rowcount
            conversations = self._conn.execute(
                "DELETE FROM catalog_conversations WHERE account=? AND snapshot=?",
                (account, snapshot),
            ).rowcount
            self._conn.execute(
                "DELETE FROM catalog_accounts WHERE account=? AND snapshot=?", (account, snapshot)
            )
            self._conn.execute("COMMIT")
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        return contacts, conversations

    def read_catalog(
        self, *, account: str, snapshot: str, category: str, after_id: str = "", limit: int = 500,
        keyword: str = "", kind: str | None = None,
    ) -> list[ContactIndex | ConversationIndex]:
        Scope(account, "catalog", snapshot).validate()
        if (not isinstance(category, str) or category not in {"contacts", "conversations"}
                or not isinstance(after_id, str)
                or not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 500
                or not isinstance(keyword, str)
                or (kind is not None and not isinstance(kind, str))
                or kind not in {None, "friend", "group", "enterprise_friend", "enterprise_group",
                                "unknown"}):
            raise ValueError("invalid catalog page")
        table, column, model, field = (
            ("catalog_contacts", "username", ContactIndex, "username")
            if category == "contacts" else
            ("catalog_conversations", "conversation", ConversationIndex, "conversation_id")
        )
        cursor = self._conn.execute(
            f"SELECT {column},data FROM {table} WHERE account=? AND snapshot=? AND {column}>? "
            f"ORDER BY {column}", (account, snapshot, after_id),
        )
        result = []
        folded = keyword.casefold()
        while rows := cursor.fetchmany(500):
            for identifier, payload in rows:
                try:
                    entry = model.model_validate_json(payload)
                    if (entry.account_id, entry.snapshot_id, getattr(entry, field)) != (
                        account, snapshot, identifier
                    ):
                        raise ValueError("scope mismatch")
                except ValueError:
                    raise ValueError("corrupt catalog entry") from None
                searchable = ([entry.username, entry.nickname, entry.remark]
                              if isinstance(entry, ContactIndex)
                              else [entry.conversation_id, entry.title])
                if kind is not None and entry.kind != kind:
                    continue
                if folded and not any(folded in (text or "").casefold() for text in searchable):
                    continue
                result.append(entry)
                if len(result) == limit:
                    return result
        return result

    def state(self, scope: Scope) -> CacheState:
        scope.validate()
        row = self._conn.execute(
            "SELECT s.cursor,s.message_count,s.source_exhausted,c.observed_min,c.observed_max,"
            "c.unknown_times,c.error_code,c.preexisting_untracked "
            "FROM cache_scopes s LEFT JOIN message_coverage c "
            "ON s.account=c.account AND s.conversation=c.conversation AND s.snapshot=c.snapshot "
            "WHERE s.account=? AND s.conversation=? AND s.snapshot=?",
            (scope.account, scope.conversation, scope.snapshot),
        ).fetchone()
        if not row:
            return CacheState(0, 0, False)
        cursor, count, exhausted, minimum, maximum, unknown, error, untracked = row
        invalid_time = (
            (minimum is None) != (maximum is None)
            or (minimum is not None and (not isinstance(minimum, int) or minimum <= 0))
            or (maximum is not None and (not isinstance(maximum, int) or maximum <= 0))
        )
        if (not isinstance(cursor, int) or cursor < 0 or not isinstance(count, int) or count < 0
                or exhausted not in (0, 1) or untracked not in (None, 0, 1) or invalid_time
                or (minimum is not None and maximum is not None and minimum > maximum)
                or (unknown is not None and (not isinstance(unknown, int)
                                             or unknown < 0 or unknown > count))
                or error not in (None, "source_error", "integrity_error", "interrupted")
                or (error is not None and exhausted)):
            raise ValueError("corrupt message coverage")
        has_untracked = bool(untracked) if untracked is not None else count > 0
        status = "failed" if error else "exhausted_unverified" if exhausted else "reading"
        return CacheState(
            cursor=cursor, message_count=count, source_exhausted=bool(exhausted), state=status,
            observed_min_timestamp=minimum, observed_max_timestamp=maximum,
            unknown_timestamps=None if has_untracked else unknown,
            error_code=error, preexisting_untracked=has_untracked,
        )

    def read_messages(
        self, scope: Scope, *, after_id: str = "", limit: int = 500,
    ) -> list[NormalizedMessage]:
        """Return one ID-ordered page; this ordering is not a history-completeness proof."""
        scope.validate()
        if (not isinstance(after_id, str) or not isinstance(limit, int)
                or isinstance(limit, bool) or not 1 <= limit <= 500):
            raise ValueError("invalid cache page")
        rows = self._conn.execute(
            "SELECT message_id, message_json FROM cache_messages "
            "WHERE account=? AND conversation=? AND snapshot=? AND message_id>? "
            "ORDER BY message_id LIMIT ?",
            (scope.account, scope.conversation, scope.snapshot, after_id, limit),
        ).fetchall()
        items = []
        for identifier, payload in rows:
            try:
                item = NormalizedMessage.model_validate_json(payload)
                if (item.message_id, item.account_id, item.conversation_id, item.source) != (
                    identifier, scope.account, scope.conversation, "decrypted"
                ):
                    raise ValueError("scope mismatch")
            except ValueError:
                raise ValueError("corrupt cache record") from None
            items.append(item)
        return items

    def remove_scope(self, scope: Scope) -> int:
        """Delete one exact local scope atomically; never discover or touch source files."""
        scope.validate()
        keys = (scope.account, scope.conversation, scope.snapshot)
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            deleted = self._conn.execute(
                "DELETE FROM cache_messages WHERE account=? AND conversation=? AND snapshot=?",
                keys,
            ).rowcount
            self._conn.execute(
                "DELETE FROM message_coverage WHERE account=? AND conversation=? AND snapshot=?",
                keys,
            )
            self._conn.execute(
                "DELETE FROM cache_scopes WHERE account=? AND conversation=? AND snapshot=?", keys
            )
            self._conn.execute("COMMIT")
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        return deleted

    def save_batch(
        self, scope: Scope, messages: list[NormalizedMessage], *, expected_cursor: int,
        next_cursor: int, source_exhausted: bool = False,
    ) -> CacheState:
        """Commit a page and its cursor together, or roll back the whole page."""
        scope.validate()
        if (not isinstance(expected_cursor, int) or isinstance(expected_cursor, bool)
                or not isinstance(next_cursor, int) or isinstance(next_cursor, bool)
                or expected_cursor < 0 or next_cursor <= expected_cursor):
            raise ValueError("invalid or non-advancing cursor")
        if not isinstance(source_exhausted, bool) or not isinstance(messages, list):
            raise ValueError("invalid batch")
        if len(messages) > 500:
            raise ValueError("batch exceeds 500 messages")
        prepared = []
        ids = set()
        observed_times = []
        unknown_times = 0
        for item in messages:
            if not isinstance(item, NormalizedMessage):
                raise ValueError("invalid message")
            if (item.account_id, item.conversation_id, item.source) != (
                scope.account, scope.conversation, "decrypted"
            ):
                raise ValueError("message scope mismatch")
            if not item.message_id or item.message_id in ids:
                raise ValueError("missing or duplicate message ID")
            ids.add(item.message_id)
            if item.timestamp is None or item.timestamp <= 0:
                unknown_times += 1
            else:
                observed_times.append(item.timestamp)
            prepared.append((scope.account, scope.conversation, scope.snapshot, item.message_id,
                             json.dumps(item.model_dump(), ensure_ascii=False, sort_keys=True)))
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            current = self.state(scope)
            if current.cursor != expected_cursor or current.source_exhausted:
                raise ValueError("stale cursor or scope already exhausted")
            self._conn.execute(
                "INSERT OR IGNORE INTO cache_scopes(account,conversation,snapshot) VALUES (?,?,?)",
                (scope.account, scope.conversation, scope.snapshot),
            )
            self._conn.executemany(
                "INSERT INTO cache_messages(account,conversation,snapshot,message_id,message_json) "
                "VALUES (?,?,?,?,?)", prepared,
            )
            self._conn.execute(
                "INSERT INTO message_coverage(account,conversation,snapshot,observed_min,"
                "observed_max,unknown_times,preexisting_untracked) VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(account,conversation,snapshot) DO UPDATE SET "
                "observed_min=CASE WHEN excluded.observed_min IS NULL THEN observed_min "
                "WHEN observed_min IS NULL OR excluded.observed_min<observed_min "
                "THEN excluded.observed_min ELSE observed_min END, "
                "observed_max=CASE WHEN excluded.observed_max IS NULL THEN observed_max "
                "WHEN observed_max IS NULL OR excluded.observed_max>observed_max "
                "THEN excluded.observed_max ELSE observed_max END, "
                "unknown_times=unknown_times+excluded.unknown_times,error_code=NULL",
                (scope.account, scope.conversation, scope.snapshot,
                 min(observed_times, default=None), max(observed_times, default=None),
                 unknown_times,
                 int(current.preexisting_untracked)),
            )
            self._conn.execute(
                "UPDATE cache_scopes SET cursor=?, message_count=message_count+?, "
                "source_exhausted=? "
                "WHERE account=? AND conversation=? AND snapshot=?",
                (next_cursor, len(prepared), int(source_exhausted),
                 scope.account, scope.conversation, scope.snapshot),
            )
            self._conn.execute("COMMIT")
        except sqlite3.IntegrityError as exc:
            self._conn.execute("ROLLBACK")
            raise ValueError("duplicate message ID in scope") from exc
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        return self.state(scope)

    def mark_message_failure(
        self, scope: Scope, *, expected_cursor: int, error_code: str,
    ) -> CacheState:
        """Store a bounded error without advancing the message checkpoint."""
        scope.validate()
        if (not isinstance(expected_cursor, int) or isinstance(expected_cursor, bool)
                or expected_cursor < 0 or error_code not in (
                    "source_error", "integrity_error", "interrupted"
                )):
            raise ValueError("invalid message failure")
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            current = self.state(scope)
            if current.cursor != expected_cursor or current.source_exhausted:
                raise ValueError("stale cursor or scope already exhausted")
            keys = (scope.account, scope.conversation, scope.snapshot)
            self._conn.execute(
                "INSERT OR IGNORE INTO cache_scopes(account,conversation,snapshot) VALUES (?,?,?)",
                keys,
            )
            self._conn.execute(
                "INSERT INTO message_coverage(account,conversation,snapshot,error_code,"
                "preexisting_untracked) VALUES (?,?,?,?,?) "
                "ON CONFLICT(account,conversation,snapshot) DO UPDATE SET "
                "error_code=excluded.error_code",
                (*keys, error_code, int(current.preexisting_untracked)),
            )
            self._conn.execute("COMMIT")
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise
        return self.state(scope)
