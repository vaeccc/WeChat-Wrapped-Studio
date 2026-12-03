import sqlite3

import pytest

from app.research.sender_identity import audit_sender_references

TABLE = '"msg_' + 'a' * 32 + '"'


def make_shard():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE Name2Id (user_name TEXT)")
    conn.executemany("INSERT INTO Name2Id(rowid,user_name) VALUES (?,?)", [
        (1, "fixture-account-unique"), (2, "fixture-contact-unique"), (3, ""),
    ])
    conn.execute(f"CREATE TABLE {TABLE} (real_sender_id INTEGER)")
    conn.executemany(f"INSERT INTO {TABLE} VALUES (?)", [(1,), (2,), (3,), (99,), (None,)])
    conn.commit()
    return conn


def test_sender_references_keep_missing_separate():
    result = audit_sender_references(make_shard(), account_candidate="fixture-account-unique")
    assert result.messages == 5 and result.message_tables == 1
    assert result.candidate_identity_found and not result.direction_verified
    assert (result.candidate_self_messages, result.candidate_nonself_messages) == (1, 1)
    assert (result.sender_reference_present, result.sender_reference_missing) == (2, 3)
    assert "fixture-account-unique" not in repr(result)
    assert "fixture-contact-unique" not in repr(result)


def test_missing_candidate_never_infers_sender_direction():
    result = audit_sender_references(make_shard(), account_candidate="not-present")
    assert not result.candidate_identity_found
    assert result.candidate_self_messages is None and result.candidate_nonself_messages is None
    assert (result.sender_reference_present, result.sender_reference_missing) == (2, 3)


def test_duplicate_candidate_fails_closed():
    conn = make_shard()
    conn.execute("INSERT INTO Name2Id(user_name) VALUES ('fixture-account-unique')")
    conn.commit()
    with pytest.raises(ValueError, match="ambiguous"):
        audit_sender_references(conn, account_candidate="fixture-account-unique")


def test_unusable_schema_reports_no_private_detail():
    conn = sqlite3.connect(":memory:")
    conn.execute(f"CREATE TABLE {TABLE} (real_sender_id INTEGER)")
    with pytest.raises(ValueError, match="could not inspect"):
        audit_sender_references(conn, account_candidate="self")


def test_empty_shard_does_not_require_name_table():
    conn = sqlite3.connect(":memory:")
    conn.execute('CREATE TABLE "msg_unrecognized" (id INTEGER)')
    result = audit_sender_references(conn, account_candidate="fixture-account-unique")
    assert result.messages == 0 and not result.candidate_identity_found
    assert result.unrecognized_message_tables == 1
    assert result.candidate_self_messages is None


def test_query_only_rejects_writes():
    conn = make_shard()
    audit_sender_references(conn, account_candidate="fixture-account-unique")
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM Name2Id")
