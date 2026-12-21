"""keep-warm's pure parts (Request 117 from bernstein; PLAN.md "`keep-warm`"; open questions 155 to 157):
reading the times of a transcript's requests and the kind of turn each belongs to, and deciding from
them. Invented rows and times only; no text of any real transcript, and nothing is read or written."""
import calendar
import json

import pytest

BASE = calendar.timegm((2026, 12, 21, 10, 0, 0))
MIN = 60
MARK = "PRIVATE WORDS said in the session"


def iso(seconds, fraction=True):
    import time
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(BASE + seconds))
    return stamp + (".250Z" if fraction else "Z")


def human(at, **more):
    return dict({"type": "user", "timestamp": iso(at), "origin": {"kind": "human"}, "turnOrigin": "human",
                 "message": {"role": "user", "content": MARK}}, **more)


def peer(at):
    return {"type": "user", "timestamp": iso(at), "isMeta": True, "origin": {"kind": "peer"},
            "turnOrigin": "peer", "message": {"role": "user", "content": MARK}}


def background(at):
    return {"type": "user", "timestamp": iso(at), "origin": {"kind": "task-notification"},
            "turnOrigin": "task_notification", "message": {"role": "user", "content": MARK}}


def scheduled(at):
    return {"type": "user", "timestamp": iso(at), "isMeta": True, "turnOrigin": "scheduled",
            "message": {"role": "user", "content": MARK}}


def result(at):
    return {"type": "user", "timestamp": iso(at),
            "message": {"role": "user", "content": [{"type": "tool_result", "content": MARK}]}}


def old_prompt(at):
    """A person's message as older transcripts hold it: no origin, a plain string."""
    return {"type": "user", "timestamp": iso(at), "message": {"role": "user", "content": MARK}}


def reply(at, work=False, side=False):
    block = {"type": "tool_use", "name": "Bash", "input": {"command": MARK}} if work else \
        {"type": "text", "text": MARK}
    return {"type": "assistant", "isSidechain": side, "timestamp": iso(at),
            "message": {"role": "assistant", "content": [block]}}


def jsonl(*rows):
    return "".join(json.dumps(row) + "\n" for row in rows).encode("utf-8")


def scanned(*rows):
    from lobstertools import keepwarm
    scan = keepwarm.Scanner()
    scan.feed(jsonl(*rows))
    return scan


def test_the_last_request_is_the_newest_reply_and_nothing_before_a_reply_is_one():
    scan = scanned(human(0), reply(10), result(20), reply(30, work=True))
    assert scan.last_request == BASE + 30
    assert scanned(human(0)).last_request is None


def test_a_helper_agents_reply_is_not_a_request_of_the_session():
    scan = scanned(human(0), reply(10), reply(500, side=True))
    assert scan.last_request == BASE + 10


def test_a_time_with_or_without_a_fraction_is_read():
    from lobstertools import keepwarm
    scan = keepwarm.Scanner()
    scan.feed(jsonl(human(0), dict(reply(7), timestamp=iso(7, fraction=False))))
    assert scan.last_request == BASE + 7


def test_a_turn_a_person_began_is_real_and_so_is_the_message_itself():
    scan = scanned(human(0), reply(10))
    assert scan.last_real == BASE + 10
    assert scanned(human(5)).last_real == BASE + 5


def test_a_turn_a_peer_began_is_real():
    assert scanned(peer(0), reply(10)).last_real == BASE + 10


def test_a_person_s_message_in_the_older_form_is_real():
    assert scanned(old_prompt(0), reply(10)).last_real == BASE + 10


@pytest.mark.parametrize("wake", [background, scheduled])
def test_a_wake_answered_with_text_alone_is_a_request_but_not_a_real_turn(wake):
    scan = scanned(human(0), reply(10), wake(3000), reply(3010))
    assert scan.last_request == BASE + 3010
    assert scan.last_real == BASE + 10


@pytest.mark.parametrize("wake", [background, scheduled])
def test_a_wake_in_which_the_session_did_work_is_real(wake):
    scan = scanned(human(0), reply(10), wake(3000), reply(3010, work=True), result(3020), reply(3030))
    assert scan.last_real == BASE + 3030


def test_a_tool_result_belongs_to_the_turn_before_it():
    scan = scanned(human(0), reply(10, work=True), result(20), reply(30),
                   background(3000), reply(3010), result(3020), reply(3030))
    assert scan.last_request == BASE + 3030
    assert scan.last_real == BASE + 30


def test_a_person_s_message_after_a_wake_makes_the_next_replies_real_again():
    scan = scanned(human(0), reply(10), background(3000), reply(3010), human(3500), reply(3510))
    assert scan.last_real == BASE + 3510


def test_lines_that_are_not_understood_change_nothing():
    from lobstertools import keepwarm
    scan = keepwarm.Scanner()
    scan.feed(b"this is not json\n" + jsonl(
        human(0), {"type": "attachment", "timestamp": iso(50)}, {"type": "queue-operation"},
        dict(reply(60), timestamp="not a time"), dict(reply(70), timestamp=12345),
        {"type": "assistant", "timestamp": iso(80), "message": "plain"}, reply(10)) + b"[1, 2]\n\n")
    assert (scan.last_request, scan.last_real) == (BASE + 80, BASE + 80)   # the newest time, not the last line


def test_a_line_cut_between_two_feeds_is_read_whole_when_the_rest_comes():
    from lobstertools import keepwarm
    data = jsonl(human(0), reply(10), background(3000), reply(3010))
    for cut in (1, len(data) // 2, len(data) - 3):
        scan = keepwarm.Scanner()
        scan.feed(data[:cut])
        scan.feed(data[cut:])
        assert (scan.last_request, scan.last_real) == (BASE + 3010, BASE + 10), cut


def test_the_reading_never_keeps_a_word_of_the_text():
    scan = scanned(human(0), reply(10), background(3000), reply(3010, work=True))
    assert MARK not in repr(vars(scan))


@pytest.mark.parametrize("age,verdict", [
    (49 * MIN + 59, "wait"), (50 * MIN, "quiet"), (50 * MIN + 1, "quiet")])
def test_quiet_is_fifty_minutes_exactly_and_counted_from_the_last_request(age, verdict):
    from lobstertools import keepwarm
    scan = scanned(human(0), reply(100))
    assert keepwarm.decide(scan, BASE + 100 + age) == verdict


@pytest.mark.parametrize("age,verdict", [
    (4 * 3600 - 1, "quiet"), (4 * 3600, "idle"), (4 * 3600 + 1, "idle")])
def test_idle_is_four_hours_exactly_from_the_last_real_turn_and_beats_quiet(age, verdict):
    from lobstertools import keepwarm
    scan = scanned(human(0), reply(10), background(3000), reply(3010))
    assert keepwarm.decide(scan, BASE + 10 + age) == verdict


def test_a_recent_wake_does_not_put_off_the_four_hours():
    from lobstertools import keepwarm
    scan = scanned(human(0), reply(10), background(5 * 3600), reply(5 * 3600 + 5))
    assert keepwarm.decide(scan, BASE + 5 * 3600 + 60) == "idle"


def test_the_two_lines_are_worded_as_the_request_has_them():
    from lobstertools import keepwarm
    assert keepwarm.quiet_line("/a b/keep-warm") == (
        'Keep-warm: quiet 50 minutes. Answer "warm" and start me again: /a b/keep-warm')
    assert keepwarm.IDLE_LINE == (
        'Keep-warm: idle 4 hours. Mail bernstein "Idle: still needed?" and do not start me again '
        "until told.")


@pytest.mark.parametrize("marks", [{"turnOrigin": "host_synthetic"}, {"turnOrigin": "system"},
                                   {"origin": {"kind": "auto-continuation"}}])
def test_a_turn_with_a_mark_that_is_not_a_person_s_is_a_wake(marks):
    row = {"type": "user", "timestamp": iso(3000), "isMeta": True, "message": {"role": "user", "content": MARK}}
    row.update(marks)
    scan = scanned(human(0), reply(10), row, reply(3010))
    assert (scan.last_request, scan.last_real) == (BASE + 3010, BASE + 10)


def test_a_line_that_names_a_user_but_is_damaged_is_passed_over():
    from lobstertools import keepwarm
    scan = keepwarm.Scanner()
    scan.feed(b'{"type": "user", "timestamp": \n' + jsonl(human(0), reply(10)))
    assert (scan.last_request, scan.last_real) == (BASE + 10, BASE + 10)


@pytest.mark.parametrize("when", ["2026-13-21T10:00:00Z", "2026-12-32T10:00:00Z", "2026-12-21T25:00:00Z"])
def test_a_time_that_is_not_a_real_time_is_not_one(when):
    from lobstertools import keepwarm
    assert keepwarm.seconds(when) is None
    scan = keepwarm.Scanner()
    scan.feed(jsonl(human(0), dict(reply(10), timestamp=when), reply(5)))
    assert scan.last_request == BASE + 5


# Request 118: a wake whose only tool calls start keep-warm again is not a real turn (question 159)

def program():
    from lobstertools import keepwarm
    return keepwarm.own_command()


def runs(at, command, name="Bash", background=True):
    """A reply holding one tool call, as the app records it: its name and its input."""
    given = {"command": command}
    if background:
        given["run_in_background"] = True
    return {"type": "assistant", "isSidechain": False, "timestamp": iso(at),
            "message": {"role": "assistant", "content": [{"type": "tool_use", "name": name, "input": given}]}}


def text_reply(at):
    return reply(at)


@pytest.mark.parametrize("wake", [background, scheduled])
def test_a_wake_that_only_starts_keep_warm_again_is_a_request_but_not_a_real_turn(wake):
    scan = scanned(human(0), reply(10), wake(3000), text_reply(3010), runs(3020, program()), result(3030),
                   reply(3040))
    assert (scan.last_request, scan.last_real) == (BASE + 3040, BASE + 10)


@pytest.mark.parametrize("command", ["%s", "%s --dry-run", "%s  --dry-run   ", "'%s'", '"%s" --dry-run'])
def test_whatever_follows_the_program_s_own_path_it_is_still_keep_warm(command):
    scan = scanned(human(0), reply(10), background(3000), runs(3010, command % program()), result(3020), reply(3030))
    assert scan.last_real == BASE + 10


def test_a_dry_run_and_then_the_real_start_are_both_keep_warm_and_not_work():
    scan = scanned(human(0), reply(10), background(3000), runs(3010, program() + " --dry-run"), result(3020),
                   runs(3030, program()), result(3040), reply(3050))
    assert scan.last_real == BASE + 10


def test_the_tilde_form_of_the_path_is_the_same_program(monkeypatch):
    import os
    home = os.path.dirname(os.path.dirname(program()))
    monkeypatch.setenv("HOME", home)
    scan = scanned(human(0), reply(10), background(3000),
                   runs(3010, "~/%s/keep-warm" % os.path.basename(os.path.dirname(program()))), result(3020))
    assert scan.last_real == BASE + 10


def test_one_other_tool_call_in_the_wake_makes_it_real_again_from_that_call():
    scan = scanned(human(0), reply(10), background(3000), runs(3010, program()), result(3020),
                   runs(3030, "git status"), result(3040), reply(3050))
    assert scan.last_real == BASE + 3050


@pytest.mark.parametrize("command", [
    "git status", "cd /somewhere && %s", "%s; ls", "%s | cat", "%s > out.txt", "echo $(%s)", "%s &", "`%s`",
    "(%s)", "{ %s; }", "%s\nls", "/tmp/x/keep-warm", "/tmp/x/keep-warm --dry-run", "keep-warm", "%s-not",
    "", "   ", "'unbalanced %s"])
def test_any_other_command_is_work(command):
    scan = scanned(human(0), reply(10), background(3000), runs(3010, command.replace("%s", program())),
                   result(3020))
    assert scan.last_real == BASE + 3010


@pytest.mark.parametrize("call", [
    {"type": "tool_use", "name": "Read", "input": {"command": "%s"}},
    {"type": "tool_use", "name": "Bash", "input": {}},
    {"type": "tool_use", "name": "Bash", "input": {"command": 5}},
    {"type": "tool_use", "name": "Bash", "input": "plain"},
    {"type": "tool_use", "name": "Bash"},
    {"type": "tool_use", "input": {"command": "%s"}},
    {"type": "tool_use", "name": 7, "input": {"command": "%s"}}])
def test_a_tool_call_of_another_shape_is_work(call):
    row = reply(3010)
    shown = dict(call)
    if isinstance(shown.get("input"), dict) and isinstance(shown["input"].get("command"), str):
        shown["input"] = {"command": shown["input"]["command"].replace("%s", program())}
    row["message"]["content"] = [shown]
    scan = scanned(human(0), reply(10), background(3000), row)
    assert scan.last_real == BASE + 3010


def test_a_person_s_turn_that_starts_keep_warm_is_still_real():
    scan = scanned(human(0), runs(10, program()), result(20), reply(30))
    assert scan.last_real == BASE + 30


def test_a_person_s_turn_with_no_tool_call_is_still_real():
    assert scanned(human(0), reply(10)).last_real == BASE + 10


def test_the_command_is_never_kept_in_the_reading():
    scan = scanned(human(0), reply(10), background(3000), runs(3010, program() + " --dry-run " + MARK))
    assert MARK not in repr(vars(scan))


# Request 119: exit 5 from the readings file (question 160)

DAY = 24 * 3600


def line(at, weekly=38, resets=5 * DAY, **more):
    """One reading as `conduct usage record` appends it, with invented figures."""
    given = {"time": iso(at, fraction=False), "weekly": weekly, "resets": iso(resets, fraction=False),
             "fable": 0, "spent": 137.86, "cap": 200.0, "credits": None, "currency": "GBP", "source": MARK}
    given.update(more)
    return json.dumps(given) + "\n"


def readings_file(tmp_path, *lines, data=None, name="usage-readings.jsonl"):
    path = tmp_path / name
    path.write_bytes(data if data is not None else "".join(lines).encode("utf-8"))
    return str(path)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_newest_line_is_the_reading(tmp_path):
    from lobstertools import keepwarm
    path = readings_file(tmp_path, line(0, 10), line(600, 38), line(1200, 41))
    reading, why = keepwarm.newest_reading(path)
    assert why is None
    assert (reading.time, reading.weekly, reading.resets) == (
        "2026-12-21T10:20:00Z", 41, "2026-12-26T10:00:00Z")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("bad", [
    "not json\n", "[1, 2]\n", "42\n", "{}\n", '{"weekly": 100}\n', '{"resets": "2026-12-26T10:00:00Z"}\n',
    '{"weekly": "100", "resets": "2026-12-26T10:00:00Z"}\n',
    '{"weekly": true, "resets": "2026-12-26T10:00:00Z"}\n',
    '{"weekly": null, "resets": "2026-12-26T10:00:00Z"}\n',
    '{"weekly": 100, "resets": "soon"}\n', '{"weekly": 100, "resets": 5}\n',
    '{"weekly": NaN, "resets": "2026-12-26T10:00:00Z"}\n',
    '{"weekly": 1e999, "resets": "2026-12-26T10:00:00Z"}\n', '\n', '   \n', '{"weekly": 100, "res'])
def test_a_last_line_that_is_no_reading_is_passed_over_for_the_one_before(tmp_path, bad):
    from lobstertools import keepwarm
    path = readings_file(tmp_path, line(0, 61), bad)
    reading, why = keepwarm.newest_reading(path)
    assert why is None and (reading.weekly, reading.time) == (61, "2026-12-21T10:00:00Z")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_no_file_an_empty_one_and_one_with_no_reading_say_why(tmp_path):
    from lobstertools import keepwarm
    assert keepwarm.newest_reading(str(tmp_path / "none.jsonl")) == (None, "none there")
    assert keepwarm.newest_reading(readings_file(tmp_path, data=b"")) == (None, "empty")
    assert keepwarm.newest_reading(readings_file(tmp_path, data=b"\n  \n\n")) == (None, "empty")
    assert keepwarm.newest_reading(readings_file(tmp_path, "oops\n", "{}\n")) == (
        None, "no line with weekly and resets")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_that_cannot_be_read_says_so(tmp_path):
    import os

    from lobstertools import keepwarm
    if os.geteuid() == 0:
        pytest.skip("root reads everything")
    path = readings_file(tmp_path, line(0))
    os.chmod(path, 0)
    reading, why = keepwarm.newest_reading(path)
    assert reading is None and why == "could not be read (Permission denied)"
    assert keepwarm.newest_reading(str(tmp_path))[1].startswith("could not be read (")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_big_file_is_read_from_its_end_and_no_further_than_it_must(tmp_path, monkeypatch):
    from lobstertools import context, keepwarm
    body = "".join(line(n, n % 100) for n in range(100000))
    path = readings_file(tmp_path, data=(body + line(100000, 77)).encode("utf-8"))
    taken = []
    real = context.lines_from_the_end

    def counting(*args, **kwargs):
        for row in real(*args, **kwargs):
            taken.append(row)
            yield row

    monkeypatch.setattr(context, "lines_from_the_end", counting)
    reading, _ = keepwarm.newest_reading(path)
    assert reading.weekly == 77 and len(taken) <= 2


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("weekly,resets,now,used", [
    (100, 5 * DAY, 0, True), (99, 5 * DAY, 0, False), (99.9, 5 * DAY, 0, False), (100.5, 5 * DAY, 0, True),
    (100, 5 * DAY, 5 * DAY - 1, True), (100, 5 * DAY, 5 * DAY, False), (100, 5 * DAY, 5 * DAY + 1, False),
    (250, -3600, 0, False)])
def test_the_week_is_used_up_at_100_and_only_until_it_resets(tmp_path, weekly, resets, now, used):
    from lobstertools import keepwarm
    reading, _ = keepwarm.newest_reading(readings_file(tmp_path, line(0, weekly, resets)))
    assert keepwarm.used_up(reading, BASE + now) is used


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_readings_file_is_the_default_or_the_setting(tmp_path):
    from lobstertools import keepwarm
    home = str(tmp_path)
    assert keepwarm.readings_path(home) == home + "/.bernstein/usage-readings.jsonl"
    (tmp_path / ".lobster-tools.conf").write_text("MAIL_ROOT=/x\nUSAGE_READINGS=~/elsewhere/r.jsonl\n", "utf-8")
    assert keepwarm.readings_path(home) == home + "/elsewhere/r.jsonl"
    (tmp_path / ".lobster-tools.conf").write_text("USAGE_READINGS=\n", "utf-8")
    assert keepwarm.readings_path(home) == home + "/.bernstein/usage-readings.jsonl"
    (tmp_path / ".lobster-tools.conf").write_text("this is not a setting\n", "utf-8")
    assert keepwarm.readings_path(home) == home + "/.bernstein/usage-readings.jsonl"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_lines_say_the_week_is_used_up_without_any_free_text_of_the_file():
    from lobstertools import keepwarm
    assert keepwarm.used_lines("2026-12-21T19:24:22Z", "2026-12-26T02:00:00Z") == [
        ("Keep-warm: the weekly allowance is used up (reading of 2026-12-21T19:24:22Z). Do not start me again "
         "until it resets at 2026-12-26T02:00:00Z."),
        "Tell Squirrel this line in chat."]
