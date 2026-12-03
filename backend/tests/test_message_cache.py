import sqlite3

import pytest

from app.adapters.wechat_data_analysis.schema import NormalizedMessage
from app.storage import message_cache
from app.storage.message_cache import Scope

HASH = "a" * 64


def message(identifier, account="account-a", conversation="conversation-a"):
    return NormalizedMessage(
        message_id=identifier, account_id=account, conversation_id=conversation,
        timestamp=100, message_type="text", content="synthetic",
    )


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(message_cache, "_PROJECT_ROOT", tmp_path)
    store = message_cache.open_private_cache()
    yield store
    store.close()


def test_scope_isolation_and_durable_resume(tmp_path, monkeypatch):
    monkeypatch.setattr(message_cache, "_PROJECT_ROOT", tmp_path)
    first = Scope("account-a", "conversation-a", HASH)
    other_account = Scope("account-b", "conversation-a", HASH)
    other_conversation = Scope("account-a", "conversation-b", HASH)
    other_snapshot = Scope("account-a", "conversation-a", "b" * 64)
    store = message_cache.open_private_cache()
    result = store.save_batch(first, [message("id")], expected_cursor=0, next_cursor=10)
    assert result.cursor == 10 and result.message_count == 1 and result.coverage == "unverified"
    assert store.read_messages(first)[0].content == "synthetic"
    store.save_batch(other_account, [message("id", account="account-b")],
                     expected_cursor=0, next_cursor=1)
    assert store.state(other_conversation).message_count == 0
    assert store.read_messages(other_conversation) == []
    assert store.state(other_snapshot).message_count == 0
    store.close()
    reopened = message_cache.open_private_cache()
    try:
        assert reopened.state(first).cursor == 10
        assert reopened.state(other_account).message_count == 1
        final = reopened.save_batch(first, [], expected_cursor=10, next_cursor=11,
                                    source_exhausted=True)
        assert final.source_exhausted and final.coverage == "unverified"
        with pytest.raises(ValueError, match="exhausted"):
            reopened.save_batch(first, [], expected_cursor=11, next_cursor=12)
    finally:
        reopened.close()
    assert (tmp_path / ".runtime" / "cache" / "wrapped-cache.sqlite3").is_file()


def test_duplicate_in_later_batch_rolls_back_everything(cache):
    scope = Scope("account-a", "conversation-a", HASH)
    cache.save_batch(scope, [message("one")], expected_cursor=0, next_cursor=1)
    with pytest.raises(ValueError, match="duplicate"):
        cache.save_batch(scope, [message("new"), message("one")],
                         expected_cursor=1, next_cursor=2)
    assert cache.state(scope).cursor == 1 and cache.state(scope).message_count == 1
    cache.save_batch(scope, [message("new")], expected_cursor=1, next_cursor=2)
    assert cache.state(scope).message_count == 2


def test_wrong_scope_missing_ids_and_stale_cursors_are_rejected(cache):
    scope = Scope("account-a", "conversation-a", HASH)
    with pytest.raises(ValueError, match="scope"):
        cache.save_batch(scope, [message("id", account="account-b")],
                         expected_cursor=0, next_cursor=1)
    with pytest.raises(ValueError, match="ID"):
        cache.save_batch(scope, [message(None)], expected_cursor=0, next_cursor=1)
    with pytest.raises(ValueError, match="duplicate"):
        cache.save_batch(scope, [message("id"), message("id")],
                         expected_cursor=0, next_cursor=1)
    with pytest.raises(ValueError, match="cursor"):
        cache.save_batch(scope, [], expected_cursor=0, next_cursor=0)
    cache.save_batch(scope, [message("id")], expected_cursor=0, next_cursor=1)
    with pytest.raises(ValueError, match="stale"):
        cache.save_batch(scope, [], expected_cursor=0, next_cursor=2)
    assert cache.state(scope).message_count == 1


def test_rejects_symlinked_cache_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(message_cache, "_PROJECT_ROOT", tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (tmp_path / ".runtime").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlink creation unavailable")
    with pytest.raises(ValueError, match="links"):
        message_cache.open_private_cache()
    assert list(outside.iterdir()) == []


def test_oversized_batch_and_malformed_scope_leave_no_checkpoint(cache):
    scope = Scope("account-a", "conversation-a", HASH)
    with pytest.raises(ValueError, match="500"):
        cache.save_batch(scope, [message(str(i)) for i in range(501)],
                         expected_cursor=0, next_cursor=501)
    with pytest.raises(ValueError, match="snapshot"):
        cache.state(Scope("account-a", "conversation-a", "invalid"))
    assert cache.state(scope).cursor == 0 and cache.state(scope).message_count == 0


def test_read_page_is_scoped_bounded_and_ordered_by_id(cache):
    scope = Scope("account-a", "conversation-a", HASH)
    cache.save_batch(scope, [message("b"), message("a")], expected_cursor=0, next_cursor=2)
    assert [m.message_id for m in cache.read_messages(scope, limit=1)] == ["a"]
    assert [m.message_id for m in cache.read_messages(scope, after_id="a")] == ["b"]
    with pytest.raises(ValueError, match="page"):
        cache.read_messages(scope, limit=501)


def test_remove_scope_deletes_only_exact_account_conversation_snapshot(cache):
    selected = Scope("account-a", "conversation-a", HASH)
    other_account = Scope("account-b", "conversation-a", HASH)
    other_conversation = Scope("account-a", "conversation-b", HASH)
    other_snapshot = Scope("account-a", "conversation-a", "b" * 64)
    cache.save_batch(selected, [message("id")], expected_cursor=0, next_cursor=1)
    cache.save_batch(other_account, [message("id", account="account-b")],
                     expected_cursor=0, next_cursor=1)
    cache.save_batch(other_conversation, [message("id", conversation="conversation-b")],
                     expected_cursor=0, next_cursor=1)
    cache.save_batch(other_snapshot, [message("id")], expected_cursor=0, next_cursor=1)
    assert cache.remove_scope(selected) == 1
    assert cache.state(selected).message_count == 0 and cache.read_messages(selected) == []
    for scope in (other_account, other_conversation, other_snapshot):
        assert cache.state(scope).message_count == 1 and len(cache.read_messages(scope)) == 1
    assert cache.remove_scope(selected) == 0


def test_remove_scope_rolls_back_if_checkpoint_deletion_fails(cache):
    scope = Scope("account-a", "conversation-a", HASH)
    cache.save_batch(scope, [message("id")], expected_cursor=0, next_cursor=1)
    cache._conn.execute(
        "CREATE TRIGGER reject_scope_delete BEFORE DELETE ON cache_scopes "
        "BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError):
        cache.remove_scope(scope)
    assert cache.state(scope).message_count == 1
    assert len(cache.read_messages(scope)) == 1


def test_cache_does_not_create_until_explicitly_opened(tmp_path, monkeypatch):
    monkeypatch.setattr(message_cache, "_PROJECT_ROOT", tmp_path)
    assert not (tmp_path / ".runtime").exists()
    with pytest.raises(sqlite3.OperationalError):
        sqlite3.connect((tmp_path / "missing.sqlite3").as_uri() + "?mode=ro", uri=True)


def test_rejects_external_database_before_creating_schema(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(message_cache, "_PROJECT_ROOT", project)
    external = tmp_path / "external.sqlite3"
    conn = sqlite3.connect(external)
    conn.execute("CREATE TABLE sentinel (value INTEGER)")
    conn.commit()
    before = external.read_bytes()
    try:
        with pytest.raises(ValueError, match="project-owned"):
            message_cache.MessageCache(conn)
        assert external.read_bytes() == before
        assert conn.execute("SELECT name FROM sqlite_master").fetchall() == [("sentinel",)]
    finally:
        conn.close()


def test_message_coverage_failure_resume_and_unknown_timestamps(cache):
    scope = Scope("account-a", "conversation-a", HASH)
    assert cache.state(scope).state == "not_started"
    first = message("first").model_copy(update={"timestamp": 300})
    missing = message("missing").model_copy(update={"timestamp": None})
    state = cache.save_batch(scope, [first, missing], expected_cursor=0, next_cursor=2)
    assert (state.observed_min_timestamp, state.observed_max_timestamp) == (300, 300)
    assert state.unknown_timestamps == 1 and state.coverage == "unverified"
    failed = cache.mark_message_failure(scope, expected_cursor=2, error_code="interrupted")
    assert failed.state == "failed" and failed.error_code == "interrupted"
    assert failed.cursor == 2 and failed.message_count == 2
    earlier = message("earlier").model_copy(update={"timestamp": 100})
    later = message("later").model_copy(update={"timestamp": 400})
    done = cache.save_batch(scope, [earlier, later], expected_cursor=2, next_cursor=4,
                            source_exhausted=True)
    assert (done.observed_min_timestamp, done.observed_max_timestamp) == (100, 400)
    assert done.unknown_timestamps == 1 and done.error_code is None
    assert done.state == "exhausted_unverified" and done.coverage == "unverified"


def test_legacy_coverage_never_treats_old_rows_as_known(cache):
    scope = Scope("account-a", "conversation-a", HASH)
    cache.save_batch(scope, [message("old")], expected_cursor=0, next_cursor=1)
    cache._conn.execute("DELETE FROM message_coverage")  # Simulate a pre-upgrade cache.
    prior = cache.state(scope)
    assert prior.preexisting_untracked and prior.unknown_timestamps is None
    current = cache.save_batch(scope, [message("new")], expected_cursor=1, next_cursor=2)
    assert current.preexisting_untracked and current.unknown_timestamps is None
    assert current.coverage == "unverified"


def test_message_failure_rejects_unbounded_details_and_stale_cursor(cache):
    scope = Scope("account-a", "conversation-a", HASH)
    with pytest.raises(ValueError, match="invalid"):
        cache.mark_message_failure(scope, expected_cursor=0, error_code="private text")
    cache.save_batch(scope, [message("id")], expected_cursor=0, next_cursor=1)
    with pytest.raises(ValueError, match="stale"):
        cache.mark_message_failure(scope, expected_cursor=0, error_code="source_error")
    assert cache.state(scope).state == "reading"


def test_corrupt_message_coverage_fails_closed(cache):
    scope = Scope("account-a", "conversation-a", HASH)
    cache.save_batch(scope, [message("id")], expected_cursor=0, next_cursor=1)
    cache._conn.execute("UPDATE message_coverage SET unknown_times=2")
    with pytest.raises(ValueError, match="corrupt"):
        cache.state(scope)
