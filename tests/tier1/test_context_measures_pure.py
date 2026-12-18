"""The pure part of `session-check context --measures` (bernstein-tools' Request 02; PLAN.md
"`session-check context --measures`"; "Settled" 100): counting requests, the start-up's size, the
latest request's, the growth and the tokens read from the lines of a transcript. Invented lines only.

The module is imported inside each test, so that these tests could be committed, marked as waiting,
before the code existed."""
import importlib
import json

import pytest


def ctx():
    return importlib.import_module("lobstertools.context")


def row(mid, total, stop=None, side=False, usage=None, kind="assistant"):
    """One line of a transcript: a block of the reply with message id MID that took in TOTAL tokens."""
    if usage is None:
        usage = {"input_tokens": 3, "cache_creation_input_tokens": 7,
                 "cache_read_input_tokens": total - 10, "output_tokens": 5}
    message = {"stop_reason": stop, "usage": usage, "content": "words"}
    if mid is not None:
        message["id"] = mid
    return json.dumps({"type": kind, "isSidechain": side, "message": message}).encode()


def tally(*lines):
    return ctx().tally(list(lines))


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_request_whose_usage_is_repeated_over_three_blocks_counts_once():
    found = tally(row("a", 1000), row("a", 1000), row("a", 1000, stop="end_turn"))
    assert found == (1, 1000, 1000, 0, 1000)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_last_usage_seen_for_an_id_is_the_one_counted():
    found = tally(row("a", 900), row("a", 950), row("a", 1000, stop="end_turn"))
    assert found == (1, 1000, 1000, 0, 1000)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_start_up_is_the_first_request_that_ended_its_turn_not_the_first_request():
    found = tally(row("a", 1000, stop="tool_use"), row("b", 2000, stop="tool_use"),
                  row("c", 3000, stop="end_turn"), row("d", 5000, stop="end_turn"))
    assert found == (4, 3000, 5000, 2000, 11000)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_stop_reason_on_the_last_block_of_a_request_is_the_one_that_counts():
    found = tally(row("a", 1000), row("a", 1000), row("a", 1000, stop="end_turn"),
                  row("b", 2000, stop="tool_use"))
    assert found == (2, 1000, 2000, 1000, 3000)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_helper_agents_replies_are_counted_in_none_of_the_five():
    found = tally(row("a", 1000, stop="end_turn"), row("h", 900000, stop="end_turn", side=True),
                  row("b", 1500, stop="tool_use"))
    assert found == (2, 1000, 1500, 500, 2500)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_after_a_compaction_the_growth_is_negative_and_said_as_it_is():
    found = tally(row("a", 80000, stop="end_turn"), row("b", 700000, stop="end_turn"),
                  b'{"type": "system", "subtype": "compact_boundary"}',
                  row("c", 30000, stop="end_turn"))
    assert found == (3, 80000, 30000, -50000, 810000)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_requests_but_none_ended_its_turn_gives_no_start_up_and_no_growth_and_the_rest():
    found = tally(row("a", 1000, stop="tool_use"), row("b", 2500, stop="tool_use"))
    assert found == (2, None, 2500, None, 3500)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_no_usage_anywhere_is_none_never_zero():
    assert tally() is None
    assert tally(b'{"type": "user", "message": {"content": "hello"}}',
                 row("a", 0, usage={"output_tokens": 4})) is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("usage", [
    {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
    {"input_tokens": True, "cache_creation_input_tokens": 1, "cache_read_input_tokens": 1},
    {"input_tokens": -5, "cache_creation_input_tokens": 1, "cache_read_input_tokens": 1},
    {"input_tokens": "9", "cache_creation_input_tokens": 1, "cache_read_input_tokens": 1},
    {"input_tokens": 9, "cache_creation_input_tokens": 1}])
def test_a_request_whose_usage_is_not_the_shape_known_is_passed_over(usage):
    found = tally(row("a", 1000, stop="end_turn"), row("z", 0, stop="end_turn", usage=usage))
    assert found == (1, 1000, 1000, 0, 1000)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_reply_with_no_message_id_counts_as_a_request_of_its_own():
    found = tally(row(None, 1000, stop="end_turn"), row(None, 1200, stop="end_turn"))
    assert found == (2, 1000, 1200, 200, 2200)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_line_half_written_at_the_end_and_a_line_that_is_not_json_are_passed_over():
    found = tally(row("a", 1000, stop="end_turn"), b"not json but the word assistant",
                  b'{"type": "assistant", "message": {"id": "b", "us')
    assert found == (1, 1000, 1000, 0, 1000)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_words_that_look_like_usage_in_a_user_row_are_not_counted():
    fake = ('{"usage": {"input_tokens": 99999, "cache_creation_input_tokens": 1, '
            '"cache_read_input_tokens": 1}}')
    found = tally(row("a", 1000, stop="end_turn"),
                  json.dumps({"type": "user", "message": {"id": "u", "content": fake}}).encode(),
                  row("w", 1500, stop="tool_use", kind="user"))
    assert found == (1, 1000, 1000, 0, 1000)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_requests_are_taken_in_the_order_they_first_appear_whatever_their_blocks_do():
    # a's first block comes first, so a is the first request and b the second, although a's last
    # block (the one that ends its turn, with its final usage) comes after b's
    found = tally(row("a", 1000, stop="tool_use"), row("b", 1500, stop="end_turn"),
                  row("a", 1100, stop="end_turn"))
    assert found == (2, 1100, 1500, 400, 2600)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_text_line_gives_the_figures_with_commas_and_a_sign_on_the_growth():
    found = ctx().Measures(14, 78123, 512300, 434177, 3456789)
    assert ctx().measures_line(found) == (
        "Requests: 14; start-up 78,123 tokens; latest 512,300 tokens; growth +434,177 tokens; "
        "read in all 3,456,789 tokens")
    after = ctx().Measures(3, 80000, 30000, -50000, 810000)
    assert "growth -50,000 tokens" in ctx().measures_line(after)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_text_line_says_not_known_for_what_is_null():
    found = ctx().Measures(2, None, 2500, None, 3500)
    assert ctx().measures_line(found) == (
        "Requests: 2; start-up not known; latest 2,500 tokens; growth not known; "
        "read in all 3,500 tokens")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_measures_come_out_as_the_five_json_keys_in_order():
    found = ctx().Measures(2, None, 2500, None, 3500)
    assert list(ctx().measures_dict(found).items()) == [
        ("requests", 2), ("startup", None), ("latest", 2500), ("growth", None), ("read", 3500)]
