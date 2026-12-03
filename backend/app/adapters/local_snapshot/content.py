"""Bounded local payload decoding; callers decide whether type semantics are known."""

from dataclasses import dataclass

from app.research.zstd_probe import decode_single_utf8_frame

_MAX_FIELD_BYTES = 1024 * 1024
_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


@dataclass(frozen=True)
class DecodedPayload:
    text: str | None
    encoding: str


def decode_text_candidate(value: bytes | str | None) -> DecodedPayload:
    """Decode only bounded UTF-8 or one bounded Zstandard frame, without type claims.

    The returned text is transient caller-owned data. This helper never writes or logs it.
    """
    if value is None:
        return DecodedPayload(None, "missing")
    if isinstance(value, str):
        raw = value.encode("utf-8", errors="strict")
        if len(raw) > _MAX_FIELD_BYTES:
            raise ValueError("payload exceeds input limit")
        return DecodedPayload(
            value if "\x00" not in value else None, "utf8_text" if "\x00" not in value else "binary"
        )
    if not isinstance(value, bytes) or len(value) > _MAX_FIELD_BYTES:
        raise ValueError("payload exceeds input limit")
    if value.startswith(_ZSTD_MAGIC):
        return DecodedPayload(decode_single_utf8_frame(value), "zstd_utf8")
    if b"\x00" in value:
        return DecodedPayload(None, "binary")
    try:
        return DecodedPayload(value.decode("utf-8", errors="strict"), "utf8")
    except UnicodeDecodeError:
        return DecodedPayload(None, "binary_or_invalid_utf8")
