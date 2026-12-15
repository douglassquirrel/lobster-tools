"""session-check context's pure parts (Request 79; PLAN.md "`session-check context`"; "Settled" 97):
reading a transcript from its end, the newest reply that is not a helper agent's, the figures of a
reply, the percentage, the line, and the window setting. The reading is bernstein-tools' own,
taken over; its tests were the model for these. Every transcript here is invented.

The module is imported inside each test, so that these tests could be committed, marked as waiting,
before the module existed."""
import importlib
import json

import pytest

PRIVATE = "PRIVATE WORDS said in the session"


def context():
    return importlib.import_module("lobstertools.context")


def reply(tokens=(5, 100, 900), when="2026-12-15T23:10:04.123Z", side=False, text=PRIVATE):
    usage = dict(zip(("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"),
                     tokens), output_tokens=77)
    return {"type": "assistant", "isSidechain": side, "timestamp": when,
            "message": {"model": "claude-opus-5-5", "content": text, "usage": usage}}


def write(tmp_path, *rows, tail=b""):
    path = tmp_path / "t.jsonl"
    path.write_bytes(b"".join(json.dumps(r).encode("utf-8") + b"\n" for r in rows) + tail)
    return str(path)


# lines_from_the_end

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_lines_come_last_first_with_or_without_a_final_newline(tmp_path):
    path = tmp_path / "f"
    path.write_bytes(b"one\ntwo\nthree\n")
    assert list(context().lines_from_the_end(str(path))) == [b"", b"three", b"two", b"one"]
    path.write_bytes(b"one\ntwo\nthree")
    assert list(context().lines_from_the_end(str(path))) == [b"three", b"two", b"one"]


@pytest.mark.parametrize("block", [1, 2, 3, 5, 8, 1 << 20])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_lines_are_the_same_whatever_size_of_block_is_read(tmp_path, block):
    path = tmp_path / "f"
    path.write_bytes(b"alpha\nbe\n\nga\xc3\xbcmma\ndelta")
    assert list(context().lines_from_the_end(str(path), block)) == [
        b"delta", "gaümma".encode(), b"", b"be", b"alpha"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_empty_file_has_one_empty_line(tmp_path):
    path = tmp_path / "f"
    path.write_bytes(b"")
    assert list(context().lines_from_the_end(str(path))) == [b""]


# newest_reply

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_newest_reply_is_the_one_nearest_the_end(tmp_path):
    path = write(tmp_path, reply((1, 1, 1)), reply((2, 2, 2)), reply((3, 3, 3)))
    assert context().newest_reply(path)["message"]["usage"]["input_tokens"] == 3


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_helper_agents_reply_is_not_the_newest_reply(tmp_path):
    path = write(tmp_path, reply((1, 1, 1)), reply((2, 2, 2)), reply((9, 9, 9), side=True))
    assert context().newest_reply(path)["message"]["usage"]["input_tokens"] == 2


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_line_half_written_at_the_end_is_passed_over(tmp_path):
    path = write(tmp_path, reply((1, 1, 1)), reply((2, 2, 2)), tail=b'{"type": "assistant", "mes')
    assert context().newest_reply(path)["message"]["usage"]["input_tokens"] == 2


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_words_that_look_like_a_reply_inside_a_message_are_not_one(tmp_path):
    fake = {"type": "user", "message": {"content": '{"type": "assistant", "usage": '
                                                   '{"input_tokens": 999999}}'}}
    path = write(tmp_path, reply((2, 2, 2)), fake)
    assert context().newest_reply(path)["message"]["usage"]["input_tokens"] == 2


@pytest.mark.parametrize("block", [7, 64, 1 << 20])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_newest_reply_is_found_across_blocks(tmp_path, block):
    path = write(tmp_path, reply((1, 1, 1)), reply((2, 2, 2)), {"type": "user", "x": "y" * 300})
    assert context().newest_reply(path, block)["message"]["usage"]["input_tokens"] == 2


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_no_reply_at_all_is_none(tmp_path):
    assert context().newest_reply(write(tmp_path, {"type": "user"})) is None
    assert context().newest_reply(write(tmp_path)) is None


# stamp and figures_of

@pytest.mark.parametrize("when, stamped", [
    ("2026-12-15T23:10:04.123Z", "2026-12-15T23:10:04Z"),
    ("2026-12-15T23:10:04Z", "2026-12-15T23:10:04Z"),
    ("2026-12-15 23:10:04", None), ("2026-12-15T23:10:04+01:00", None), ("soon", None),
    (None, None), (20261215, None),
])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_time_is_a_utc_stamp_to_the_second_or_not_one(when, stamped):
    assert context().stamp(when) == stamped


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_three_input_figures_are_summed_and_output_is_not_counted():
    assert context().figures_of(reply((5, 100, 900))) == (1005, "2026-12-15T23:10:04Z")


@pytest.mark.parametrize("row", [
    {}, {"message": {}, "timestamp": "2026-12-15T23:10:04Z"},
    {"message": {"usage": {"input_tokens": 1}}, "timestamp": "2026-12-15T23:10:04Z"},
    reply((0, 0, 0)), reply((-1, 5, 5)), reply((True, 5, 5)), reply(("5", 5, 5)),
    reply((5.5, 5, 5)), reply((5, 5, 5), when="yesterday"), reply((5, 5, 5), when=None),
    {"message": {"usage": []}, "timestamp": "2026-12-15T23:10:04Z"},
    {"message": None, "timestamp": "2026-12-15T23:10:04Z"},
])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_reply_without_figures_it_knows_has_none_and_is_never_zero_per_cent(row):
    assert context().figures_of(row) is None


# percent

@pytest.mark.parametrize("tokens, window, share", [
    (0, 1000000, 0), (1, 1000000, 0), (4999, 1000000, 0), (5000, 1000000, 1),
    (494999, 1000000, 49), (495000, 1000000, 50), (500000, 1000000, 50),
    (505000, 1000000, 51), (1000000, 1000000, 100), (150000, 200000, 75),
    (1250000, 1000000, 125),
])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_percentage_is_whole_with_a_half_rounded_up(tokens, window, share):
    assert context().percent(tokens, window) == share


# line

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_line_gives_tokens_window_percentage_and_the_time_of_the_reply():
    assert context().line(512300, 1000000, 51, "2026-12-15T23:10:04Z") == (
        "Context: 512,300 of 1,000,000 tokens (51%), from the reply of 2026-12-15T23:10:04Z")


# the window setting

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_window_is_the_flag_then_the_setting_then_a_million():
    c = context()
    assert c.window_of(None, {}) == 1000000
    assert c.window_of(None, {"CONTEXT_WINDOW": "200000"}) == 200000
    assert c.window_of(300000, {"CONTEXT_WINDOW": "200000"}) == 300000


@pytest.mark.parametrize("text", ["", "abc", "0", "999", "100000001", "1e6", "-5", " 5000 x",
                                  "1,000,000", "٣٠٠٠٠٠"])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_window_setting_that_is_not_a_whole_number_from_1000_to_100000000_is_refused(text):
    with pytest.raises(ValueError):
        context().window_of(None, {"CONTEXT_WINDOW": text})


@pytest.mark.parametrize("text, number", [("1000", 1000), ("100000000", 100000000),
                                          ("200000", 200000)])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_ends_of_the_range_are_allowed(text, number):
    assert context().window_of(None, {"CONTEXT_WINDOW": text}) == number
