import sqlite3
from dataclasses import replace

import pytest

from app.research.snapshot_paging import SnapshotPager

TABLE = "msg_" + "a" * 32
HASH = "a" * 64


def fixture(rows):
    conn = sqlite3.connect(":memory:")
    conn.execute(f'CREATE TABLE "{TABLE}" (local_id INTEGER, create_time INTEGER)')
    conn.executemany(f'INSERT INTO "{TABLE}" VALUES (?, ?)', rows)
    conn.commit()
    return conn


def pager(conn, **kwargs):
    return SnapshotPager(conn, snapshot_id=HASH, scope="account/shard", table=TABLE, **kwargs)


def test_pagination_and_resume():
    conn = fixture([(20, 1700000001), (21, 1700000001), (22, 1700000000)])
    first = pager(conn).read_batch(2)
    assert first.count == 2 and first.checkpoint.processed == 2 and not first.done
    last = pager(conn, checkpoint=first.checkpoint).read_batch(2)
    assert last.count == 1 and last.done and last.checkpoint.processed == 3
    assert (last.minimum_time, last.maximum_time) == (1700000000, 1700000000)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute(f'DELETE FROM "{TABLE}"')


def test_resume_rejects_scope_and_forged_cursor():
    conn = fixture([(1, 100), (2, 200)])
    checkpoint = pager(conn).read_batch(1).checkpoint
    with pytest.raises(ValueError):
        pager(conn, checkpoint=replace(checkpoint, scope="other"))
    with pytest.raises(ValueError):
        pager(conn, checkpoint=replace(checkpoint, processed=2))
    with pytest.raises(ValueError):
        pager(conn, checkpoint=replace(checkpoint, snapshot_id="b" * 64))


@pytest.mark.parametrize("rows", [[(1, 100), (1, 200)], [(None, 100)]])
def test_duplicate_and_missing_ids_fail(rows):
    with pytest.raises(ValueError):
        pager(fixture(rows))


def test_missing_timestamp_stops_batch():
    with pytest.raises(ValueError):
        pager(fixture([(1, None)])).read_batch()


def test_empty_and_bad_page_size():
    p = pager(fixture([]))
    assert p.read_batch().done
    with pytest.raises(ValueError):
        p.read_batch(501)


@pytest.mark.parametrize("statement", [
    f'INSERT INTO "{TABLE}" VALUES (9, 100)',
    f'UPDATE "{TABLE}" SET local_id = 9',
    f'DELETE FROM "{TABLE}"',
    'CREATE TABLE danger (id INTEGER)',
    f'DROP TABLE "{TABLE}"',
    f'ALTER TABLE "{TABLE}" ADD COLUMN danger INTEGER',
    'VACUUM',
])
def test_query_only_denies_mutations(statement):
    conn = fixture([(1, 100)])
    pager(conn)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute(statement)
