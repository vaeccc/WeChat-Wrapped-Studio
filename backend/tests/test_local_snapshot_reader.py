import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.adapters.local_snapshot.cache import read_cached_report
from app.adapters.local_snapshot.content import decode_text_candidate
from app.adapters.local_snapshot.reader import load_real_snapshot, report_for_scope
from app.main import app
from app.research.snapshot_paging import SnapshotPager


def _timestamp(year, month, day, hour=12):
    return int(datetime(year, month, day, hour, tzinfo=timezone(timedelta(hours=8))).timestamp())


def _write_account(folder, messages, *, contact=True):
    folder.mkdir(parents=True)
    contact_db = sqlite3.connect(folder / "contact.db")
    contact_db.execute("CREATE TABLE contact(username TEXT, remark TEXT, nick_name TEXT)")
    if contact:
        contact_db.executemany(
            "INSERT INTO contact VALUES(?,?,?)",
            [
                ("friend-user", "测试好友", "好友昵称"),
                ("group-user@chatroom", "演示群", ""),
                ("archived-user", "历史联系人", ""),
            ],
        )
    contact_db.commit()
    contact_db.close()
    session_db = sqlite3.connect(folder / "session.db")
    session_db.execute("CREATE TABLE SessionTable(username TEXT)")
    session_db.executemany(
        "INSERT INTO SessionTable VALUES(?)",
        [
            ("friend-user",),
            ("group-user@chatroom",),
            ("no-contact",),
        ],
    )
    session_db.commit()
    session_db.close()
    friend = hashlib.md5(b"friend-user").hexdigest()
    group = hashlib.md5(b"group-user@chatroom").hexdigest()
    unknown = hashlib.md5(b"no-contact").hexdigest()
    archived = hashlib.md5(b"archived-user").hexdigest()
    shard = sqlite3.connect(folder / "message_0.db")
    shard.execute("CREATE TABLE Name2Id(user_name TEXT, is_session INTEGER)")
    shard.executemany(
        "INSERT INTO Name2Id VALUES(?,1)",
        [("friend-user",), ("group-user@chatroom",), ("no-contact",), ("archived-user",)],
    )
    for digest in (friend, group, unknown, archived):
        shard.execute(
            f'CREATE TABLE "Msg_{digest}" ('
            "local_id INTEGER, server_id INTEGER, local_type INTEGER, sort_seq INTEGER, "
            "real_sender_id INTEGER, create_time INTEGER, message_content BLOB, "
            "compress_content TEXT)"
        )
    shard.executemany(
        f'INSERT INTO "Msg_{friend}" VALUES(?,?,?,?,?,?,?,?)',
        [
            (1, 101, 1, 1, 1, _timestamp(2025, 1, 2, 21), b"hello", ""),
            (2, 102, 3, 2, 2, _timestamp(2024, 12, 30), b"binary", ""),
        ],
    )
    shard.execute(
        f'INSERT INTO "Msg_{group}" VALUES(?,?,?,?,?,?,?,?)',
        (1, 201, 47, 1, 3, _timestamp(2025, 2, 3, 8), b"\x00media", ""),
    )
    shard.execute(
        f'INSERT INTO "Msg_{unknown}" VALUES(?,?,?,?,?,?,?,?)',
        (1, 301, 1, 1, 4, _timestamp(2025, 2, 4), b"excluded", ""),
    )
    shard.execute(
        f'INSERT INTO "Msg_{archived}" VALUES(?,?,?,?,?,?,?,?)',
        (1, 401, 1, 1, 5, _timestamp(2025, 3, 5), b"mapped from Name2Id", ""),
    )
    shard.commit()
    shard.close()
    if messages:
        second = sqlite3.connect(folder / "message_1.db")
        second.execute(
            f'CREATE TABLE "Msg_{friend}" ('
            "local_id INTEGER, server_id INTEGER, local_type INTEGER, sort_seq INTEGER, "
            "real_sender_id INTEGER, create_time INTEGER, message_content BLOB, "
            "compress_content TEXT)"
        )
        second.execute(
            f'INSERT INTO "Msg_{friend}" VALUES(?,?,?,?,?,?,?,?)',
            (1, 101, 1, 1, 1, _timestamp(2025, 1, 2, 21), b"hello", ""),
        )
        second.commit()
        second.close()
    return friend, group, archived


def test_existing_snapshot_reader_pages_and_isolates_real_report_scopes(tmp_path):
    folder = tmp_path / "untrusted_folder_label"
    friend, group, archived = _write_account(folder, messages=True)
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.glob("*.db")}
    message_db = folder / "message_0.db"
    uri = message_db.resolve().as_uri() + "?mode=ro&immutable=1"
    read_connection = sqlite3.connect(uri, uri=True)
    pager = SnapshotPager(
        read_connection,
        snapshot_id=before["message_0.db"],
        scope="fixture-account:fixture-shard:friend",
        table=f"Msg_{friend}",
    )
    page = pager.read_message_batch(page_size=1)
    assert len(page.records) == 1 and page.records[0].local_id == 1
    assert page.records[0].server_id == 101 and page.records[0].local_type == 1
    assert page.records[0].sort_seq == 1 and page.records[0].real_sender_id == 1
    assert page.records[0].create_time == _timestamp(2025, 1, 2, 21)
    with pytest.raises(sqlite3.OperationalError):
        read_connection.execute(f'UPDATE "Msg_{friend}" SET local_id=9 WHERE rowid=1')
    read_connection.close()
    stats = load_real_snapshot(str(tmp_path), 2025)
    all_report = report_for_scope(stats, kind="all")
    friend_report = report_for_scope(stats, kind="person", conversation_id=friend)
    group_report = report_for_scope(stats, kind="group", conversation_id=group)
    assert stats.account_label.startswith("匿名本地账号")
    assert all_report["total_messages"] == 5
    assert friend_report["total_messages"] == 2
    assert group_report["total_messages"] == 1
    archived_report = report_for_scope(stats, kind="person", conversation_id=archived)
    assert archived_report["total_messages"] == 1
    assert all_report["coverage"]["session_table_mapped_tables"] == 4
    assert all_report["coverage"]["shard_name2id_is_session_mapped_tables"] == 1
    assert all_report["coverage"]["multi_table_rows_retained"] == 2
    assert all_report["coverage"]["cross_shard_deduplication"] is False
    assert all_report["coverage"]["excluded_selected_year_rows"] == 0
    assert all_report["coverage"]["pages_read_rowid_ascending"] >= 3
    assert all_report["actual_min_timestamp"] == _timestamp(2025, 1, 2, 21)
    assert "message_content" not in str(all_report)
    assert (
        "outgoing" not in friend_report["threads"][0]
        or friend_report["threads"][0]["outgoing"] is None
    )
    after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.glob("*.db")}
    assert before == after


def test_scope_rejects_unknown_or_wrong_kind_conversation(tmp_path):
    folder = tmp_path / "acct"
    friend, _, _ = _write_account(folder, messages=False)
    stats = load_real_snapshot(str(tmp_path), 2025)
    with pytest.raises(ValueError, match="outside the selected scope"):
        report_for_scope(stats, kind="group", conversation_id=friend)
    with pytest.raises(ValueError, match="outside the selected scope"):
        report_for_scope(stats, kind="person", conversation_id="0" * 32)


def test_duplicate_shard_session_identity_is_not_used_to_map_a_table(tmp_path):
    folder = tmp_path / "acct"
    _, _, archived = _write_account(folder, messages=False)
    shard = sqlite3.connect(folder / "message_0.db")
    shard.execute("INSERT INTO Name2Id VALUES(?,1)", ("archived-user",))
    shard.commit()
    shard.close()

    stats = load_real_snapshot(str(tmp_path), 2025)
    report = report_for_scope(stats, kind="all")
    assert archived not in stats.conversations
    assert report["coverage"]["excluded_tables"] == 1
    assert report["coverage"]["excluded_selected_year_rows"] == 1


def test_wal_sidecar_blocks_snapshot_read(tmp_path):
    folder = tmp_path / "acct"
    _write_account(folder, messages=False)
    (folder / "message_0.db-wal").write_bytes(b"synthetic sidecar")
    with pytest.raises(ValueError, match="no valid frozen"):
        load_real_snapshot(str(tmp_path), 2025)


def test_readonly_payload_decoder_handles_utf8_and_bounded_zstandard():
    import zstandard

    plain = decode_text_candidate(b"hello synthetic")
    compressed = zstandard.ZstdCompressor().compress("本地合成内容".encode())
    decoded = decode_text_candidate(compressed)
    assert (plain.text, plain.encoding) == ("hello synthetic", "utf8")
    assert (decoded.text, decoded.encoding) == ("本地合成内容", "zstd_utf8")
    assert decode_text_candidate(b"\x00media").text is None
    with pytest.raises(ValueError, match="input limit"):
        decode_text_candidate(b"x" * (1024 * 1024 + 1))


def test_local_report_api_returns_scope_isolated_aggregates_only(tmp_path, monkeypatch):
    folder = tmp_path / "account"
    friend, group, _ = _write_account(folder, messages=False)
    snapshot = load_real_snapshot(str(tmp_path), 2025)
    monkeypatch.setattr("app.main.load_real_snapshot", lambda _root, _year: snapshot)
    monkeypatch.setattr("app.main._PROJECT_ROOT", tmp_path)
    client = TestClient(app)
    headers = {"Host": "127.0.0.1:18765"}
    all_response = client.get("/api/local-data/real-report?year=2025&kind=all", headers=headers)
    person_response = client.get(
        f"/api/local-data/real-report?year=2025&kind=person&conversation_id={friend}",
        headers=headers,
    )
    group_response = client.get(
        f"/api/local-data/real-report?year=2025&kind=group&conversation_id={group}",
        headers=headers,
    )
    assert (
        all_response.status_code == person_response.status_code == group_response.status_code == 200
    )
    assert all_response.json()["total_messages"] == 4
    assert person_response.json()["total_messages"] == 1
    assert group_response.json()["total_messages"] == 1
    assert all_response.json()["source"] == "real"
    assert "messages" not in all_response.json() and "message_content" not in all_response.text
    assert person_response.json()["coverage"]["sender_direction_verified"] is False
    wrong_scope = client.get(
        f"/api/local-data/real-report?year=2025&kind=group&conversation_id={friend}",
        headers=headers,
    )
    assert wrong_scope.status_code == 400


def test_local_aggregate_cache_is_scope_checked_and_rejects_message_bodies(tmp_path):
    path = tmp_path / "aggregate.json"
    source_root = tmp_path / "snapshots"
    source_folder = source_root / "copy"
    source_folder.mkdir(parents=True)
    (source_folder / "session.db").write_bytes(b"session snapshot")
    (source_folder / "message_0.db").write_bytes(b"message snapshot")
    source_files = {
        file.name: {"size": file.stat().st_size, "mtime_ns": file.stat().st_mtime_ns}
        for file in source_folder.iterdir()
    }
    report = {
        "source": "real",
        "year": 2025,
        "kind": "all",
        "conversation_id": None,
        "total_messages": 12,
        "conversations": [{"id": "a" * 32, "messages": 12}],
    }
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "source_manifest": {
                    "session_sha256": hashlib.sha256(b"session snapshot").hexdigest(),
                    "files": source_files,
                },
                "reports": {"all": report},
            }
        ),
        encoding="utf-8",
    )
    assert (
        read_cached_report(path, kind="all", conversation_id=None, source_root=source_root)
        == report
    )
    assert read_cached_report(path, kind="person", conversation_id="a" * 32) is None

    (source_folder / "message_0.db").write_bytes(b"changed message snapshot")
    assert (
        read_cached_report(path, kind="all", conversation_id=None, source_root=source_root) is None
    )

    report["message_content"] = "private body"
    path.write_text(
        json.dumps({"version": 1, "reports": {"all": report}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="forbidden message field"):
        read_cached_report(path, kind="all", conversation_id=None)
