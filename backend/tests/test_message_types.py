import sqlite3

import pytest

from app.research.message_types import classify_raw_type, inspect_type_counts


@pytest.mark.parametrize(("raw", "candidate"), [
    (1, "text"), (3, "image"), (34, "voice"), (43, "video"), (62, "video"),
    (47, "emoji"), (48, "location"), (49, "application"), (50, "call"),
    (10000, "system"), (244813135921, "quote"), (266287972401, "system"),
    (999, "unknown"), (-1, "unknown"), (None, "unknown"),
])
def test_classification_is_candidate_and_preserves_raw(raw, candidate):
    result = classify_raw_type(raw)
    assert result.raw_type == raw and result.candidate == candidate
    assert not result.mapping_verified


@pytest.mark.parametrize("raw", [True, "1", 1.0])
def test_classification_never_coerces_invalid_type(raw):
    with pytest.raises(ValueError):
        classify_raw_type(raw)


def test_type_audit_returns_aggregate_and_preserves_unknowns():
    conn = sqlite3.connect(":memory:")
    conn.execute('CREATE TABLE "msg_' + 'a' * 32 + '" (local_type)')
    conn.executemany('INSERT INTO "msg_' + 'a' * 32 + '" VALUES (?)',
                     [(1,), (3,), (49,), (None,), ("bad",)])
    conn.execute('CREATE TABLE "msg_unrecognized" (id INTEGER)')
    conn.commit()
    result = inspect_type_counts(conn)
    assert result.tables == 1 and result.messages == 5 and result.unknown_tables == 1
    assert dict(result.candidate_counts) == {"application": 1, "image": 1, "text": 1, "unknown": 2}
    assert not result.mapping_verified and not result.complete_history_proven
    with pytest.raises(sqlite3.OperationalError):
        conn.execute('DELETE FROM "msg_' + 'a' * 32 + '"')


def test_missing_schema_is_reported_without_identifiers():
    conn = sqlite3.connect(":memory:")
    conn.execute('CREATE TABLE "msg_' + 'a' * 32 + '" (id INTEGER)')
    with pytest.raises(ValueError, match="snapshot type schema") as error:
        inspect_type_counts(conn)
    assert "msg_" not in str(error.value)
