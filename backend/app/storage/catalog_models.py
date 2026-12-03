"""Local index contracts; these objects never query a data source."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictStr, field_validator

ConversationKind = Literal["friend", "group", "enterprise_friend", "enterprise_group", "unknown"]


class _ScopedIndex(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    account_id: StrictStr
    snapshot_id: StrictStr

    @field_validator("account_id")
    @classmethod
    def validate_account(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("account is required")
        return value


class ContactIndex(_ScopedIndex):
    username: StrictStr
    kind: ConversationKind = "unknown"
    nickname: StrictStr | None = None
    remark: StrictStr | None = None
    avatar: StrictStr | None = None

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("username is required")
        return value


class ConversationIndex(_ScopedIndex):
    conversation_id: StrictStr
    kind: ConversationKind = "unknown"
    title: StrictStr | None = None

    @field_validator("conversation_id")
    @classmethod
    def validate_conversation(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("conversation is required")
        return value
