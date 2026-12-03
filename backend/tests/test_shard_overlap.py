import sqlite3

import pytest

from app.research.shard_overlap import audit_shards


def shard(tables):
    connection = sqlite3.connect(":memory:")
    for suffix, rows in tables.items():
        table = '"msg_' + suffix * 32 + '"'
        connection.execute(
            f"CREATE TABLE {table} (server_id INTEGER, create_time INTEGER, local_type INTEGER)"
        )
        connection.executemany(f"INSERT INTO {table} VALUES (?, ?, ?)", rows)
    connection.commit()
    return connection


def test_cross_shard_candidates_are_not_silently_deduplicated():
    left = shard({"a": [(10, 100, 1), (11, 101, 1), (0, 102, 1)], "b": [(10, 100, 1)]})
    right = shard({"a": [(10, 100, 1), (11, 999, 1), (None, 105, 1)], "c": [(10, 100, 1)]})
    result = audit_shards({"left": left, "right": right})
    assert result.shards == 2 and result.message_tables == 4
    assert result.overlapping_conversations == 1 and result.examined_rows == 6
    assert result.candidate_ids == 2 and result.candidate_rows == 4
    assert result.conflicting_candidates == 1 and result.missing_or_zero_server_ids == 2
    assert result.complete_history_proven is False
    with pytest.raises(sqlite3.OperationalError):
        left.execute('CREATE TABLE unexpected (id INTEGER)')


def test_identical_server_ids_in_different_conversations_are_not_candidates():
    result = audit_shards({"left": shard({"a": [(1, 100, 1)]}),
                           "right": shard({"b": [(1, 100, 1)]})})
    assert result.candidate_ids == 0 and result.overlapping_conversations == 0


def test_null_type_makes_candidate_unresolved():
    result = audit_shards({"left": shard({"a": [(1, 100, None)]}),
                           "right": shard({"a": [(1, 100, None)]})})
    assert result.candidate_ids == result.conflicting_candidates == 1


def test_bad_server_id_fails_instead_of_being_skipped():
    with pytest.raises(ValueError, match="server ID"):
        audit_shards({"left": shard({"a": [(-1, 100, 1)]}),
                      "right": shard({"a": [(1, 100, 1)]})})


def test_missing_columns_fail_without_disclosing_sqlite_error():
    left = sqlite3.connect(":memory:")
    left.execute('CREATE TABLE "msg_' + 'a' * 32 + '" (id INTEGER)')
    left.commit()
    with pytest.raises(ValueError, match="could not inspect a message table"):
        audit_shards({"left": left, "right": shard({"a": [(1, 100, 1)]})})
