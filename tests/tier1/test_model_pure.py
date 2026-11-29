"""session-check model's pure parts: the ranks, the verdict, and the newest reply of a transcript
(PLAN.md "`session-check model`"). Every transcript here is invented."""
import json

import pytest

from lobstertools import model

ID = "11111111-2222-3333-4444-555555555555"


@pytest.mark.parametrize("text, rank", [
    ("haiku", 0), ("sonnet", 1), ("opus", 2), ("fable", 3),
    ("claude-opus-5-5", 2), ("claude-haiku-5-5", 0), ("us.anthropic.claude-sonnet-5-5-v1", 1),
    ("opus[1m]", 2), ("claude-fable-5-2[1m]", 3), ("OPUS", 2),
])
def test_a_model_is_ranked_by_the_one_word_in_its_id(text, rank):
    assert model.model_rank(text) == rank


@pytest.mark.parametrize("text", [
    "", "claude-5", "gpt", "opusculum", "claude-magnopus-1", "sonnet-opus", "<synthetic>",
    "opus; rm -rf /", "opus\nhaiku", "opus $HOME", "öpus", "opus" + "x" * 80,
])
def test_a_model_id_with_none_or_two_of_the_words_or_odd_characters_has_no_rank(text):
    assert model.model_rank(text) is None


def test_an_effort_is_ranked_from_low_to_max():
    assert [model.effort_rank(e) for e in ("low", "medium", "high", "xhigh", "max")] == [
        0, 1, 2, 3, 4]
    assert model.effort_rank("HIGH") == 2


@pytest.mark.parametrize("text", ["", "highest", "none", "high ", "extra high", "hi\ngh"])
def test_an_unknown_effort_has_no_rank(text):
    assert model.effort_rank(text) is None


@pytest.mark.parametrize("shown, wanted, expected", [
    (("claude-opus-5-5", "high"), ("opus", "high"), "passes"),
    (("claude-fable-5-2", "max"), ("opus", "high"), "passes"),
    (("claude-sonnet-5-5", "max"), ("opus", "high"), "lower"),
    (("claude-opus-5-5", "medium"), ("opus", "high"), "lower"),
    (("claude-fable-5-2", "low"), ("opus", "high"), "lower"),
])
def test_the_verdict_needs_both_the_model_and_the_effort_to_be_at_least_as_asked(
        shown, wanted, expected):
    assert model.verdict(shown, wanted) == expected


def reply(name="claude-opus-5-5", effort="high", side=False, session=ID, **more):
    line = {"type": "assistant", "isSidechain": side, "sessionId": session, "effort": effort,
            "message": {"model": name, "role": "assistant", "content": "SECRET WORDS"}}
    line.update(more)
    return line


def jsonl(*lines):
    return "".join(json.dumps(x) + "\n" for x in lines).encode("utf-8")


USER = {"type": "user", "isSidechain": False, "sessionId": ID, "message": {"content": "hello"}}


def test_the_newest_main_reply_counts():
    assert model.newest_reply(jsonl(USER, reply("claude-haiku-5-5", "low"), USER, reply()),
                              ID) == ("claude-opus-5-5", "high")


def test_a_lower_model_newest_counts_over_a_better_one_before_it():
    assert model.newest_reply(jsonl(reply("claude-fable-5-2"), reply("claude-sonnet-5-5")),
                              ID) == ("claude-sonnet-5-5", "high")


def test_a_sidechain_reply_is_passed_over():
    assert model.newest_reply(jsonl(reply(), reply("claude-haiku-5-5", "low", side=True)),
                              ID) == ("claude-opus-5-5", "high")


def test_a_made_up_model_is_passed_over():
    assert model.newest_reply(jsonl(reply(), reply("<synthetic>", None)), ID) == (
        "claude-opus-5-5", "high")


def test_a_line_separator_inside_a_string_does_not_split_a_line():
    line = json.dumps(reply(note="a b\u0085c"), ensure_ascii=False) + "\n"
    assert model.newest_reply(line.encode("utf-8"), ID) == ("claude-opus-5-5", "high")


def test_a_last_line_with_no_newline_is_read_when_it_is_whole():
    assert model.newest_reply(jsonl(reply())[:-1], ID) == ("claude-opus-5-5", "high")


def without(key):
    line = reply()
    del line[key]
    return line


NO_FORM = "the newest reply in the transcript is in a form this command does not know"


@pytest.mark.parametrize("data, reason", [
    (b"", "the transcript is empty"),
    (jsonl(USER), "the transcript has no reply of the main conversation yet"),
    (jsonl(reply(side=True)), "the transcript has no reply of the main conversation yet"),
    (jsonl(reply("<synthetic>")), "the transcript has no reply of the main conversation yet"),
    (jsonl(reply())[:-9], "line 1 of the transcript is not JSON"),
    (jsonl(reply()) + b"not json\n" + jsonl(reply()), "line 2 of the transcript is not JSON"),
    (jsonl(reply()) + b"\n" + jsonl(reply()), "line 2 of the transcript is not JSON"),
    (jsonl(reply()) + b"\xff\xfe\n", "line 2 of the transcript is not JSON"),
    (b"[" * 100000 + b"\n", "line 1 of the transcript is not JSON"),
    (jsonl(reply()) + b"[1, 2]\n", "line 2 of the transcript is not a JSON object"),
    (jsonl(reply(), without("isSidechain")), NO_FORM + " (no isSidechain)"),
    (jsonl(reply(), reply(side="no")), NO_FORM + " (no isSidechain)"),
    (jsonl(reply(), without("message")), NO_FORM + " (no message.model)"),
    (jsonl(reply(), reply(message="text")), NO_FORM + " (no message.model)"),
    (jsonl(reply(), reply(message={"model": 7})), NO_FORM + " (no message.model)"),
    (jsonl(reply(), without("effort")), NO_FORM + " (no effort)"),
    (jsonl(reply(), reply(effort=None)), NO_FORM + " (no effort)"),
    (jsonl(reply(), without("sessionId")), "the newest reply is of another session"),
    (jsonl(reply(), reply(session="other")), "the newest reply is of another session"),
])
def test_what_is_not_understood_cannot_be_told_and_says_why(data, reason):
    with pytest.raises(model.CannotTell) as failure:
        model.newest_reply(data, ID)
    assert str(failure.value) == reason
    assert "SECRET" not in str(failure.value)
