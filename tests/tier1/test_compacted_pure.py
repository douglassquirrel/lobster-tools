"""session-check compacted's pure parts: the line about the compaction, the newest compaction record
of a transcript, and the transcript the hook's input names (PLAN.md "`session-check compacted`").
Every transcript here is invented."""
import json

import pytest

from lobstertools import compacted


def boundary(timestamp="2026-12-04T09:53:21.923Z", trigger="auto", pre=606632, **more):
    meta = {"trigger": trigger, "preTokens": pre, "postTokens": 19675}
    record = {"type": "system", "subtype": "compact_boundary", "content": "Conversation compacted",
              "timestamp": timestamp, "compactMetadata": meta}
    record.update(more)
    return record


def raw(*records):
    return [json.dumps(r).encode("utf-8") + b"\n" for r in records]


# The line about the compaction

def test_the_line_gives_the_time_the_trigger_and_the_tokens_before():
    assert compacted.when_line(boundary()) == (
        "Compacted at 09:53Z on 4 December 2026, automatically, from 606,632 tokens.")


def test_a_compaction_asked_for_is_said_to_be_by_hand():
    assert compacted.when_line(boundary(trigger="manual", pre=1234)) == (
        "Compacted at 09:53Z on 4 December 2026, by hand, from 1,234 tokens.")


def test_a_time_with_an_offset_is_given_in_utc():
    assert compacted.when_line(boundary(timestamp="2026-12-05T00:30:00+01:00")) == (
        "Compacted at 23:30Z on 4 December 2026, automatically, from 606,632 tokens.")


def test_a_time_with_no_fraction_of_a_second_is_read():
    assert compacted.when_line(boundary(timestamp="2026-01-31T07:05:09Z", trigger="", pre=None)) == (
        "Compacted at 07:05Z on 31 January 2026.")


@pytest.mark.parametrize("timestamp", [
    None, "", 5, "yesterday", "2026-12-04", "2026-12-04T09:53:21", "2026-13-04T09:53:21Z",
    ["2026-12-04T09:53:21Z"],
])
def test_a_time_missing_or_not_understood_is_left_out(timestamp):
    assert compacted.when_line(boundary(timestamp=timestamp)) == (
        "Compacted automatically, from 606,632 tokens.")


@pytest.mark.parametrize("trigger", [None, "", "sometimes", 1, "auto; rm -rf /"])
def test_a_trigger_other_than_auto_or_manual_is_left_out(trigger):
    assert compacted.when_line(boundary(trigger=trigger)) == (
        "Compacted at 09:53Z on 4 December 2026, from 606,632 tokens.")


@pytest.mark.parametrize("pre", [None, "606632", -1, True, 1.5, [1]])
def test_a_token_count_that_is_not_a_whole_number_is_left_out(pre):
    assert compacted.when_line(boundary(pre=pre)) == (
        "Compacted at 09:53Z on 4 December 2026, automatically.")


def test_no_time_trigger_or_count_gives_no_line():
    assert compacted.when_line(boundary(timestamp=None, trigger=None, pre=None)) is None


@pytest.mark.parametrize("meta", [None, "auto", [], 7])
def test_metadata_that_is_not_an_object_leaves_only_the_time(meta):
    record = boundary()
    record["compactMetadata"] = meta
    assert compacted.when_line(record) == "Compacted at 09:53Z on 4 December 2026."


def test_a_line_never_carries_other_text_of_the_record():
    record = boundary(content="PRIVATE WORDS said in the session")
    assert "PRIVATE" not in compacted.when_line(record)


# The newest compaction record of a transcript

def test_the_one_compaction_record_is_found_among_other_lines():
    lines = raw({"type": "user", "message": {"content": "compact_boundary is a word here"}},
                boundary(), {"type": "assistant"})
    assert compacted.newest_boundary(lines) == (boundary(), [])


def test_the_newest_of_two_compaction_records_is_the_one():
    newer = boundary(timestamp="2026-12-04T12:00:00Z", pre=800000)
    assert compacted.newest_boundary(raw(boundary(), {"type": "user"}, newer)) == (newer, [])


def test_a_transcript_with_no_compaction_record_gives_none_and_says_so():
    assert compacted.newest_boundary(raw({"type": "user"}, {"type": "assistant"})) == (
        None, ["the transcript holds no compaction record"])


def test_an_empty_transcript_gives_none_and_says_so():
    assert compacted.newest_boundary([]) == (None, ["the transcript holds no compaction record"])


def test_a_damaged_line_that_may_be_a_record_is_passed_over_and_counted():
    lines = raw(boundary()) + [b'{"type":"system","subtype":"compact_boundary",\n',
                               b'\xff\xfe compact_boundary\n']
    assert compacted.newest_boundary(lines) == (
        boundary(), ["2 lines of the transcript that mention a compaction are not JSON; passed over"])


def test_one_damaged_line_is_said_in_the_singular():
    lines = [b'compact_boundary {\n'] + raw(boundary())
    assert compacted.newest_boundary(lines) == (
        boundary(), ["1 line of the transcript that mentions a compaction is not JSON; passed over"])


def test_a_line_of_another_type_or_subtype_is_not_a_record():
    lines = raw({"type": "user", "subtype": "compact_boundary"},
                {"type": "system", "subtype": "compact_boundary_note"},
                ["system", "compact_boundary"])
    assert compacted.newest_boundary(lines)[0] is None


# The transcript the hook's input names

def test_the_hook_input_names_the_transcript():
    data = json.dumps({"session_id": "abc", "transcript_path": "/invented/abc.jsonl",
                       "cwd": "/invented", "hook_event_name": "SessionStart",
                       "source": "compact"}).encode("utf-8")
    assert compacted.transcript_named(data) == ("/invented/abc.jsonl", [])


def test_a_path_with_a_tilde_is_expanded(monkeypatch):
    monkeypatch.setenv("HOME", "/invented-home")
    data = json.dumps({"transcript_path": "~/t.jsonl"}).encode("utf-8")
    assert compacted.transcript_named(data) == ("/invented-home/t.jsonl", [])


@pytest.mark.parametrize("data", [None, b"", b"  \n"])
def test_no_input_names_no_transcript_and_is_no_fault(data):
    assert compacted.transcript_named(data) == (None, [])


@pytest.mark.parametrize("data, fault", [
    (b"not json", "the hook's input is not JSON"),
    (b"\xff\xfe", "the hook's input is not JSON"),
    (b"[1, 2]", "the hook's input is not a JSON object"),
    (b'{"source": "compact"}', "the hook's input names no transcript"),
    (b'{"transcript_path": ""}', "the hook's input names no transcript"),
    (b'{"transcript_path": 5}', "the hook's input names no transcript"),
])
def test_input_that_names_no_transcript_says_why(data, fault):
    assert compacted.transcript_named(data) == (None, [fault])
