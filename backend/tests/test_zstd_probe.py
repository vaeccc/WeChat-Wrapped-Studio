import sqlite3

import pytest
import zstandard

from app.research.zstd_probe import decode_single_utf8_frame, inspect_zstd_frames


def test_valid_utf8_frame_preserves_text_exactly():
    text = "  synthetic 中英文 &amp; \n"
    frame = zstandard.ZstdCompressor().compress(text.encode())
    assert decode_single_utf8_frame(frame) == text


@pytest.mark.parametrize("data", [
    b"plain text", b"\x28\xb5\x2f\xfdgarbled",
    zstandard.ZstdCompressor().compress(b"\xff"),
    zstandard.ZstdCompressor().compress(b"ok") + b"trailing",
    zstandard.ZstdCompressor().compress(b"one") + zstandard.ZstdCompressor().compress(b"two"),
    b"\x28\xb5\x2f\xfd" + b"x" * (1024 * 1024),
])
def test_invalid_frames_are_rejected_without_echoing_data(data):
    with pytest.raises(ValueError) as error:
        decode_single_utf8_frame(data)
    assert "plain text" not in str(error.value)


@pytest.mark.parametrize("write_content_size", [True, False])
def test_decompression_bomb_exceeds_output_cap(write_content_size):
    data = zstandard.ZstdCompressor(write_content_size=write_content_size).compress(
        b"a" * (4 * 1024 * 1024 + 1)
    )
    with pytest.raises(ValueError):
        decode_single_utf8_frame(data)


def test_sample_returns_counts_only_and_preserves_unknowns():
    conn = sqlite3.connect(":memory:")
    conn.execute('CREATE TABLE "msg_' + 'a' * 32 + '" (message_content)')
    secret = "synthetic private content"
    good = zstandard.ZstdCompressor().compress(secret.encode())
    conn.executemany('INSERT INTO "msg_' + 'a' * 32 + '" VALUES (?)', [
        (good,), (b"\x28\xb5\x2f\xfdinvalid",), ("ordinary",), (good,),
    ])
    conn.commit()
    result = inspect_zstd_frames(conn, rows_per_table=3)
    assert (result.sampled_rows, result.candidate_frames, result.valid_utf8_frames) == (3, 2, 1)
    assert result.rejected_frames == 1 and result.truncated_tables == 1
    assert not result.complete_history_proven and not result.message_semantics_verified
    assert secret not in repr(result)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute('DELETE FROM "msg_' + 'a' * 32 + '"')
