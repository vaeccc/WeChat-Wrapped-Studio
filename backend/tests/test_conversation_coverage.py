import hashlib
import sqlite3

import pytest

from app.research.conversation_coverage import audit_coverage


def digest(name):
    return hashlib.md5(name.encode(), usedforsecurity=False).hexdigest()


def sessions(names):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE SessionTable (username TEXT)")
    conn.executemany("INSERT INTO SessionTable VALUES (?)", [(name,) for name in names])
    conn.commit()
    return conn


def shard(tables):
    conn = sqlite3.connect(":memory:")
    for table in tables:
        conn.execute(f'CREATE TABLE "{table}" (id INTEGER)')
    conn.commit()
    return conn


def test_reports_coverage_gaps_without_exposing_usernames():
    group = "group@chatroom"
    first = shard(["Msg_" + digest("friend"), "Msg_" + digest("orphan"), "msg_unknown"])
    second = shard(["Chat_" + digest("friend")])
    result = audit_coverage(sessions(["friend", group]), {"a": first, "b": second})
    assert (result.sessions, result.group_sessions, result.sessions_with_tables) == (2, 1, 1)
    assert (result.sessions_without_tables, result.groups_without_tables) == (1, 1)
    assert result.message_conversations_without_session == 1
    assert result.conversations_in_multiple_shards == 1
    assert result.unrecognized_message_tables == 1
    assert not result.complete_history_proven
    assert "friend" not in repr(result) and group not in repr(result)


@pytest.mark.parametrize("names", [["duplicate", "duplicate"], [None], [""]])
def test_invalid_session_identity_fails_closed(names):
    with pytest.raises(ValueError):
        audit_coverage(sessions(names), {"a": shard([])})


def test_missing_session_schema_fails_closed():
    with pytest.raises(ValueError, match="session table"):
        audit_coverage(sqlite3.connect(":memory:"), {"a": shard([])})
