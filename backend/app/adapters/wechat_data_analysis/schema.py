"""Experimental, network-free message mapping; not evidence of coverage."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr


class NormalizedMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    message_id: StrictStr | None = None
    account_id: StrictStr
    conversation_id: StrictStr
    sender_id: StrictStr | None = None
    sender_name: StrictStr | None = None
    timestamp: StrictInt | None = None
    message_type: StrictStr | None = None
    content: StrictStr | None = None
    is_outgoing: StrictBool | None = None
    source: Literal["decrypted"] = "decrypted"
    raw_type: StrictInt | None = None
    raw_local_id: StrictInt | None = None
    content_provenance: Literal["upstream_rendered"] | None = None


def _nonempty(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} is required")
    return value


def _optional_text(row: dict[str, Any], key: str) -> str | None:
    value = row.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(f"invalid {key}")
    return value


def map_message_page(payload: Any, *, account: str, conversation: str) -> list[NormalizedMessage]:
    """Map a validated response in isolation; this function never performs a request.

    This is a candidate mapping from public 2.10.0 source, not a verified adapter.
    Reject mismatched scope or source before inspecting any individual message.
    """
    _nonempty(account, "account")
    _nonempty(conversation, "conversation")
    if not isinstance(payload, dict) or payload.get("status") != "success":
        raise ValueError("upstream message response failed")
    if (payload.get("account"), payload.get("username"), payload.get("source")) != (
        account, conversation, "decrypted"
    ):
        raise ValueError("response scope or source mismatch")
    rows = payload.get("messages")
    if not isinstance(rows, list):
        raise ValueError("missing message list")
    messages = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid message row")
        render_type = _optional_text(row, "renderType")
        # Non-text content can be an upstream-generated media description.
        content = _optional_text(row, "content") if render_type == "text" else None
        messages.append(NormalizedMessage(
            message_id=_optional_text(row, "id"), account_id=account,
            conversation_id=conversation, sender_id=_optional_text(row, "senderUsername"),
            sender_name=_optional_text(row, "senderDisplayName"), timestamp=row.get("createTime"),
            message_type=render_type, content=content, is_outgoing=row.get("isSent"),
            raw_type=row.get("type"), raw_local_id=row.get("localId"),
            content_provenance="upstream_rendered" if content is not None else None,
        ))
    return messages
