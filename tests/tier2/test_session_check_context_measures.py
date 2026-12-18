"""session-check context --measures against invented transcripts in a scratch home (bernstein-tools'
Request 02; PLAN.md "`session-check context --measures`"; "Settled" 100), on the fixture of
test_session_check_context. No line of a real transcript is here."""
# ruff: noqa: F811  (every test takes the fixture desk by the name it is imported under)
import json
import os
import subprocess
import sys

import pytest
from test_session_check_context import COMMAND, ID, PRIVATE, desk, says  # noqa: F401  (desk: fixture)

from lobstertools import check

WHEN = "2026-12-15T23:10:04.5Z"
KEYS_TODAY = ["tokens", "window", "percent", "as_of", "warn"]
KEYS_MEASURES = ["requests", "startup", "latest", "growth", "read"]


def req(mid, total, stop=None, side=False):
    """One block of a reply of request MID that took in TOTAL tokens (the three fields, as real)."""
    usage = {"input_tokens": 3, "cache_creation_input_tokens": 7, "cache_read_input_tokens": total - 10,
             "output_tokens": 5}
    return {"type": "assistant", "isSidechain": side, "timestamp": WHEN,
            "message": {"id": mid, "stop_reason": stop, "content": PRIVATE, "usage": usage}}


def three(desk):
    """a ends in tool_use, b and c end their turn; every request's first block says nothing yet."""
    desk.transcript(req("a", 100000), req("a", 100000, stop="tool_use"),
                    req("b", 120000, stop="end_turn"), req("c", 125000), req("c", 130000, stop="end_turn"))


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_json_gives_todays_keys_and_the_five_measures_after_them(desk):
    three(desk)
    code, out, err = desk.run("--json", "--measures")
    assert (code, err) == (0, "")
    found = json.loads(out)
    assert list(found) == KEYS_TODAY + KEYS_MEASURES
    assert found == {"tokens": 130000, "window": 1000000, "percent": 13, "as_of": "2026-12-15T23:10:04Z",
                     "warn": None, "requests": 3, "startup": 120000, "latest": 130000,
                     "growth": 10000, "read": 350000}


def test_without_measures_the_json_is_byte_for_byte_what_it_was(desk):
    # A guard that passed from the first run (the behaviour was there before the flag): it pins the
    # request's last test idea, and it breaks if a later change adds a key without being asked.
    three(desk)
    assert desk.run("--json") == (0, ('{"tokens": 130000, "window": 1000000, "percent": 13, "as_of": '
                                     '"2026-12-15T23:10:04Z", "warn": null}\n'), "")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_text_form_prints_todays_line_and_one_more_with_the_same_figures(desk):
    three(desk)
    assert desk.run("--measures") == (
        0, says(130000, 13) + "Requests: 3; start-up 120,000 tokens; latest 130,000 tokens; "
        "growth +10,000 tokens; read in all 350,000 tokens\n", "")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_session_with_requests_but_none_ended_gives_null_start_up_and_growth(desk):
    desk.transcript(req("a", 100000, stop="tool_use"), req("b", 150000, stop="tool_use"))
    found = json.loads(desk.run("--json", "--measures")[1])
    assert [found[k] for k in KEYS_MEASURES] == [2, None, 150000, None, 250000]
    assert "start-up not known" in desk.run("--measures")[1]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_helper_agents_reply_is_in_none_of_the_five(desk):
    desk.transcript(req("a", 100000, stop="end_turn"), req("h", 900000, stop="end_turn", side=True))
    found = json.loads(desk.run("--json", "--measures")[1])
    assert [found[k] for k in KEYS_MEASURES] == [1, 100000, 100000, 0, 100000]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_after_a_compaction_the_growth_is_negative(desk):
    desk.transcript(req("a", 80000, stop="end_turn"), req("b", 700000, stop="end_turn"),
                    {"type": "system", "subtype": "compact_boundary"}, req("c", 30000, stop="end_turn"))
    found = json.loads(desk.run("--json", "--measures")[1])
    assert [found[k] for k in KEYS_MEASURES] == [3, 80000, 30000, -50000, 810000]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_line_half_written_at_the_end_is_passed_over(desk):
    from test_session_check_context import jsonl
    desk.transcript(data=jsonl(req("a", 100000, stop="end_turn")) + b'{"type": "assistant", "message": {"us')
    found = json.loads(desk.run("--json", "--measures")[1])
    assert [found[k] for k in KEYS_MEASURES] == [1, 100000, 100000, 0, 100000]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_no_usage_at_all_is_what_it_was_with_the_flag_too(desk):
    desk.transcript({"type": "user", "message": {"content": "hello"}})
    assert desk.run("--json", "--measures") == (
        3, "null\n", "Cannot tell: the transcript has no reply yet.\n")
    assert desk.run("--measures") == (3, "Cannot tell: the transcript has no reply yet.\n", "")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_warn_still_decides_the_exit_code_with_the_flag(desk):
    three(desk)
    code, out, _ = desk.run("--json", "--measures", "--warn", "10")
    assert (code, json.loads(out)["warn"]) == (1, True)
    code, out, _ = desk.run("--json", "--measures", "--warn", "14")
    assert (code, json.loads(out)["warn"]) == (0, False)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_another_sessions_transcript_is_measured_with_transcript(desk):
    other = "99999999-8888-7777-6666-555555555555"
    desk.transcript(req("a", 100000, stop="end_turn"))
    desk.transcript(req("x", 40000, stop="end_turn"), req("y", 60000, stop="end_turn"), session=other,
                    folder="-invented-other")
    found = json.loads(desk.run("--json", "--measures", "--transcript", other)[1])
    assert [found[k] for k in KEYS_MEASURES] == [2, 40000, 60000, 20000, 100000]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_transcript_is_read_and_nothing_is_written_and_none_of_it_is_printed(desk):
    three(desk)
    before = desk.files()
    code, out, err = desk.run("--json", "--measures")
    assert desk.files() == before and code == 0
    assert PRIVATE not in out + err and desk.run("--measures")[1].count("\n") == 2


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_three_thousand_requests_of_two_blocks_are_counted_whole(desk):
    rows = []
    for i in range(3000):
        rows += [req("m%d" % i, 1000 + i), req("m%d" % i, 1000 + i, stop="end_turn")]
    desk.transcript(*rows)
    found = json.loads(desk.run("--json", "--measures")[1])
    assert [found[k] for k in KEYS_MEASURES] == [3000, 1000, 3999, 2999, sum(1000 + i for i in range(3000))]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("verb", ["start", "end", "model"])
def test_the_flag_is_refused_with_the_other_verbs(verb, capsys):
    with pytest.raises(SystemExit) as exit_:
        check.main([verb, "--measures"])
    assert exit_.value.code == 2
    assert "--measures is for session-check context only" in capsys.readouterr().err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_command_run_as_a_program_gives_the_measures(desk):
    three(desk)
    done = subprocess.run([sys.executable, str(COMMAND), "context", "--json", "--measures"], check=False,
                          capture_output=True, text=True, timeout=60,
                          env=dict(os.environ, HOME=str(desk.home), CLAUDE_CODE_SESSION_ID=ID))
    assert (done.returncode, done.stderr) == (0, "")
    assert json.loads(done.stdout)["read"] == 350000


# Rule 7 of the shared rules: no flag is taken from its first letters. session-check was made before
# the rule, and is put right at this change.

@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("argv", [["context", "--transcrip", ID], ["context", "--jso"],
                                  ["context", "--war", "50"], ["start", "--sess", "mac"],
                                  ["end", "--sin", "HEAD"], ["start", "--dry"]])
def test_a_shortened_flag_is_refused_never_read_as_another(argv, capsys):
    with pytest.raises(SystemExit) as exit_:
        check.main(argv)
    assert exit_.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err
