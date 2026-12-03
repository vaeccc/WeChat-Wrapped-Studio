import sqlite3

import pytest

from app.research.content_probe import inspect_snapshot


def fixture():
    conn = sqlite3.connect(":memory:")
    conn.execute('CREATE TABLE "msg_' + 'a' * 32 + '" '
                 '(local_type INTEGER, message_content, compress_content)')
    conn.executemany('INSERT INTO "msg_' + 'a' * 32 + '" VALUES (?,?,?)', [
        (1, "秘密样本文字", None),
        (3, b"\x28\xb5\x2f\xfdcorrupt", b"\xff\x80"),
        (34, b"\x00\x01", "ordinary text"),
        (None, b"", None),
    ])
    conn.commit()
    return conn


def test_probe_is_bounded_and_never_returns_content():
    conn = fixture()
    result = inspect_snapshot(conn, rows_per_table=3)
    assert (result.message_tables, result.sampled_rows, result.truncated_tables) == (1, 3, 1)
    classes = {(field, storage, kind): count
               for field, storage, kind, count in result.field_classes}
    assert classes[("message_content", "text", "utf8_decodable_unverified")] == 1
    assert classes[("message_content", "blob", "zstd_magic_unverified")] == 1
    assert classes[("message_content", "blob", "binary_or_nul")] == 1
    assert classes[("compress_content", "blob", "binary_or_invalid_utf8")] == 1
    assert "秘密样本文字" not in repr(result)
    assert not result.decoded_or_mapped and not result.complete_history_proven
    with pytest.raises(sqlite3.OperationalError):
        conn.execute('DELETE FROM "msg_' + 'a' * 32 + '"')


def test_probe_reports_unknown_type_and_oversized_field():
    conn = fixture()
    conn.execute('INSERT INTO "msg_' + 'a' * 32 + '" VALUES (?,?,?)',
                 (1, b"x" * (1024 * 1024 + 1), None))
    conn.commit()
    result = inspect_snapshot(conn, rows_per_table=10)
    assert result.unsupported_local_types == 1
    assert any(kind == "too_large_to_inspect" and count == 1
               for _, _, kind, count in result.field_classes)


@pytest.mark.parametrize("limit", [0, 501, True, "1"])
def test_invalid_probe_limits_fail(limit):
    with pytest.raises(ValueError):
        inspect_snapshot(fixture(), rows_per_table=limit)


def test_missing_columns_fail_without_leaking_table_name():
    conn = sqlite3.connect(":memory:")
    conn.execute('CREATE TABLE "msg_' + 'a' * 32 + '" (id INTEGER)')
    with pytest.raises(ValueError, match="snapshot payload schema") as error:
        inspect_snapshot(conn)
    assert "msg_" not in str(error.value)
