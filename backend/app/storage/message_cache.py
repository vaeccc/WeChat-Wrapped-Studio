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

    def remove_catalog(self, *, account: str, snapshot: str) -> tuple[int, int]:
        """Remove an account/snapshot index only; message caches are separate."""
        Scope(account, "catalog", snapshot).validate()
        try:
            self._conn.execute("BEGIN IMMEDIATE")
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
            "SELECT cursor, message_count, source_exhausted FROM cache_scopes "
            "WHERE account=? AND conversation=? AND snapshot=?",
            (scope.account, scope.conversation, scope.snapshot),
        ).fetchone()
        return CacheState(row[0], row[1], bool(row[2])) if row else CacheState(0, 0, False)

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
