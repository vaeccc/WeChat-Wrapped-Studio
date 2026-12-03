import pytest

from app.adapters.wechat_data_analysis.schema import NormalizedMessage
from app.storage import message_cache
from app.storage.catalog_models import ContactIndex, ConversationIndex
from app.storage.message_cache import Scope

HASH = "a" * 64


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(message_cache, "_PROJECT_ROOT", tmp_path)
    store = message_cache.open_private_cache()
    yield store
    store.close()


def contact(account="account-a", snapshot=HASH, username="friend", **kwargs):
    return ContactIndex(account_id=account, snapshot_id=snapshot, username=username, **kwargs)


def conversation(account="account-a", snapshot=HASH, identifier="group", **kwargs):
    return ConversationIndex(account_id=account, snapshot_id=snapshot,
                             conversation_id=identifier, **kwargs)


def test_catalog_isolation_pagination_and_durable_reopen(tmp_path, monkeypatch):
    monkeypatch.setattr(message_cache, "_PROJECT_ROOT", tmp_path)
    store = message_cache.open_private_cache()
    store.save_catalog(account="account-a", snapshot=HASH,
                       contacts=[contact(username="b"), contact(username="a")],
                       conversations=[conversation(kind="group")])
    store.save_catalog(account="account-b", snapshot=HASH,
                       contacts=[contact(account="account-b", username="a")], conversations=[])
    assert len(store.list_accounts()) == 2
    assert [c.username for c in store.read_catalog(account="account-a", snapshot=HASH,
            category="contacts", limit=1)] == ["a"]
    assert [c.username for c in store.read_catalog(account="account-a", snapshot=HASH,
            category="contacts", after_id="a")] == ["b"]
    assert store.read_catalog(account="account-a", snapshot="b" * 64, category="contacts") == []
    store.close()
    reopened = message_cache.open_private_cache()
    try:
        result = reopened.read_catalog(account="account-a", snapshot=HASH,
                                       category="conversations")
        assert len(result) == 1 and result[0].kind == "group"
        assert len(reopened.read_catalog(account="account-b", snapshot=HASH,
                                         category="contacts")) == 1
    finally:
        reopened.close()


def test_scope_mismatch_and_conflict_do_not_partially_write(cache):
    cache.save_catalog(account="account-a", snapshot=HASH,
                       contacts=[contact(nickname="original")], conversations=[])
    with pytest.raises(ValueError, match="scope"):
        cache.save_catalog(account="account-a", snapshot=HASH,
                           contacts=[contact(account="account-b")], conversations=[])
    with pytest.raises(ValueError, match="conflicting"):
        cache.save_catalog(account="account-a", snapshot=HASH,
                           contacts=[contact(username="new"), contact(nickname="changed")],
                           conversations=[conversation()])
    contacts = cache.read_catalog(account="account-a", snapshot=HASH, category="contacts")
    assert len(contacts) == 1 and contacts[0].nickname == "original"
    assert cache.read_catalog(account="account-a", snapshot=HASH, category="conversations") == []


def test_identical_retry_is_idempotent_but_duplicate_batch_is_rejected(cache):
    batch = [contact()]
    cache.save_catalog(account="account-a", snapshot=HASH, contacts=batch, conversations=[])
    cache.save_catalog(account="account-a", snapshot=HASH, contacts=batch, conversations=[])
    assert len(cache.read_catalog(account="account-a", snapshot=HASH, category="contacts")) == 1
    with pytest.raises(ValueError, match="duplicate"):
        cache.save_catalog(account="account-a", snapshot=HASH,
                           contacts=[contact(), contact()], conversations=[])


def test_unknown_type_is_not_guessed_and_limits_are_checked(cache):
    cache.save_catalog(account="account-a", snapshot=HASH,
                       contacts=[contact()], conversations=[conversation()])
    assert cache.read_catalog(account="account-a", snapshot=HASH, category="contacts")[0].kind == (
        "unknown"
    )
    with pytest.raises(ValueError, match="page"):
        cache.read_catalog(account="account-a", snapshot=HASH, category="contacts", limit=501)
    with pytest.raises(ValueError, match="500"):
        cache.save_catalog(account="account-a", snapshot=HASH,
                           contacts=[contact(username=str(i)) for i in range(501)],
                           conversations=[])


def test_catalog_search_and_type_filter_remain_scoped(cache):
    cache.save_catalog(account="account-a", snapshot=HASH, contacts=[
        contact(username="one", kind="friend", nickname="小明", remark="Team Alpha"),
        contact(username="two", kind="enterprise_friend", nickname="小明"),
        contact(username="three", kind="group", remark="周末群"),
    ], conversations=[conversation(identifier="room", kind="group", title="周末群")])
    matches = cache.read_catalog(account="account-a", snapshot=HASH, category="contacts",
                                 keyword="小明", kind="friend")
    assert [entry.username for entry in matches] == ["one"]
    matches = cache.read_catalog(account="account-a", snapshot=HASH, category="contacts",
                                 keyword="alpha")
    assert [entry.username for entry in matches] == ["one"]
    groups = cache.read_catalog(account="account-a", snapshot=HASH, category="conversations",
                                keyword="周末", kind="group")
    assert [entry.conversation_id for entry in groups] == ["room"]
    assert not cache.read_catalog(account="account-b", snapshot=HASH, category="contacts",
                                  keyword="小明")
    with pytest.raises(ValueError, match="page"):
        cache.read_catalog(account="account-a", snapshot=HASH, category="contacts", kind="other")


def test_corrupt_scope_is_rejected_without_disclosing_record(cache):
    cache.save_catalog(account="account-a", snapshot=HASH, contacts=[contact()], conversations=[])
    altered = contact(account="account-b").model_dump_json()
    cache._conn.execute("UPDATE catalog_contacts SET data=?", (altered,))
    with pytest.raises(ValueError, match="corrupt catalog entry") as error:
        cache.read_catalog(account="account-a", snapshot=HASH, category="contacts")
    assert "account-b" not in str(error.value)


def test_index_cleanup_is_scoped_and_keeps_message_cache(cache):
    cache.save_catalog(account="account-a", snapshot=HASH,
                       contacts=[contact()], conversations=[conversation()])
    cache.save_catalog(account="account-b", snapshot=HASH,
                       contacts=[contact(account="account-b")], conversations=[])
    scope = Scope("account-a", "conversation-a", HASH)
    item = NormalizedMessage(account_id="account-a", conversation_id="conversation-a",
                             message_id="id")
    cache.save_batch(scope, [item], expected_cursor=0, next_cursor=1)
    assert cache.remove_catalog(account="account-a", snapshot=HASH) == (1, 1)
    assert cache.list_accounts() == [("account-b", HASH)]
    assert len(cache.read_catalog(account="account-b", snapshot=HASH, category="contacts")) == 1
    assert len(cache.read_messages(scope)) == 1
