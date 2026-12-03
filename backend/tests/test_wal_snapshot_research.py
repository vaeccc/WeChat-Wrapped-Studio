"""Synthetic WAL experiments only; these never open a user's database."""

import hashlib
import shutil
import sqlite3
from contextlib import closing


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).digest()


def _prepare_live_wal(path):
    writer = sqlite3.connect(path)
    assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("CREATE TABLE records (id INTEGER PRIMARY KEY)")
    writer.commit()
    writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    writer.execute("INSERT INTO records VALUES (1)")
    writer.commit()
    return writer


def test_main_file_alone_misses_committed_wal_records(tmp_path):
    source = tmp_path / "synthetic.db"
    with closing(_prepare_live_wal(source)):
        main_only = tmp_path / "main-only.db"
        shutil.copyfile(source, main_only)
        with closing(sqlite3.connect(main_only.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            assert db.execute("SELECT count(*) FROM records").fetchone()[0] == 0
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
            assert db.execute("SELECT count(*) FROM records").fetchone()[0] == 1


def test_online_backup_captures_single_database_wal_state(tmp_path):
    source = tmp_path / "synthetic.db"
    wal = tmp_path / "synthetic.db-wal"
    with closing(_prepare_live_wal(source)):
        before = (_sha256(source), _sha256(wal))
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader:
            with closing(sqlite3.connect(tmp_path / "backup.db")) as backup:
                reader.backup(backup)
                assert backup.execute("SELECT count(*) FROM records").fetchone()[0] == 1
                assert backup.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert (_sha256(source), _sha256(wal)) == before
