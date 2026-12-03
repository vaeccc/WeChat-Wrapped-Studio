import pytest
from pydantic import ValidationError

from app.adapters.wechat_data_analysis.schema import map_message_page


def response(rows):
    return {"status": "success", "account": "account-a", "username": "chat-a",
            "source": "decrypted", "messages": rows}


def test_map_candidate_preserves_scope_and_missing_values():
    rows = [{"id": "db:table:1", "createTime": 1700000000, "isSent": False,
             "renderType": "text", "content": "sample", "type": 1, "localId": 1},
            {"id": "db:table:2", "renderType": "image", "content": "placeholder"}]
    text, image = map_message_page(response(rows), account="account-a", conversation="chat-a")
    assert (text.message_id, text.is_outgoing, text.content) == ("db:table:1", False, "sample")
    assert text.sender_id is None and text.content_provenance == "upstream_rendered"
    assert image.message_type == "image" and image.content is None and image.timestamp is None


@pytest.mark.parametrize("change", [
    {"account": "account-b"}, {"username": "chat-b"}, {"source": "realtime"},
    {"source": None}, {"status": "error"}, {"messages": None},
])
def test_reject_mismatched_response(change):
    payload = response([])
    payload.update(change)
    with pytest.raises(ValueError):
        map_message_page(payload, account="account-a", conversation="chat-a")


@pytest.mark.parametrize("row", [{"createTime": "1700000000"}, {"isSent": 0}, 7])
def test_reject_bad_types_instead_of_guessing(row):
    with pytest.raises((ValueError, ValidationError)):
        map_message_page(response([row]), account="account-a", conversation="chat-a")
