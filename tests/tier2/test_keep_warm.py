"""keep-warm, the command (Request 117 from bernstein; PLAN.md "`keep-warm`"). Called in-process with
the clock and the sleep replaced, against invented transcripts in a scratch home, but for the runs of
the program itself. No line of a real transcript is here."""
import calendar
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

BASE = calendar.timegm((2026, 12, 21, 10, 0, 0))
MIN = 60
ID = "11111111-2222-3333-4444-555555555555"
MARK = "PRIVATE WORDS said in the session"
COMMAND = pathlib.Path(__file__).resolve().parents[2] / "keep-warm"
STOP = "Stop me before the handover: a session with a command still running is not archived."
IDLE = ('Keep-warm: idle 4 hours. Mail bernstein "Idle: still needed?" and do not start me again until '
        "told.")


def iso(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(BASE + seconds)) + ".125Z"


def human(at):
    return {"type": "user", "timestamp": iso(at), "origin": {"kind": "human"}, "turnOrigin": "human",
            "message": {"role": "user", "content": MARK}}


def wake(at):
    return {"type": "user", "timestamp": iso(at), "origin": {"kind": "task-notification"},
            "turnOrigin": "task_notification", "message": {"role": "user", "content": MARK}}


def reply(at):
    return {"type": "assistant", "isSidechain": False, "timestamp": iso(at),
            "message": {"role": "assistant", "content": [{"type": "text", "text": MARK}]}}


def jsonl(*rows):
    return "".join(json.dumps(row) + "\n" for row in rows).encode("utf-8")


class Desk:
    """A scratch home and working folder, the session's id set, and a fake clock that starts at
    BASE + start and runs each action planned for a moment as the clock reaches it."""

    def __init__(self, tmp_path, monkeypatch):
        from lobstertools import keepwarm
        self.keepwarm = keepwarm
        self.home, self.work = tmp_path / "home", tmp_path / "work"
        self.home.mkdir()
        self.work.mkdir()
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", ID)
        monkeypatch.chdir(self.work)
        self.path = self.home / ".claude" / "projects" / "-invented-garden" / (ID + ".jsonl")
        self.time, self.sleeps, self.plan = 0, [], []
        monkeypatch.setattr(keepwarm, "now", lambda: BASE + self.time)
        monkeypatch.setattr(keepwarm, "sleep", self.sleep)

    def transcript(self, *rows, data=None):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(jsonl(*rows) if data is None else data)

    def append(self, *rows):
        with open(self.path, "ab") as handle:
            handle.write(jsonl(*rows))

    def at(self, seconds, action):
        self.plan.append((seconds, action))

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.time += seconds
        for when, action in list(self.plan):
            if self.time >= when:
                self.plan.remove((when, action))
                action()

    def run(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = self.keepwarm.main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def tree(self):
        """Every file under the scratch folders, with its bytes and its time."""
        found = {}
        for folder in (self.home, self.work):
            for path in sorted(folder.rglob("*")):
                found[str(path)] = (path.read_bytes() if path.is_file() else None,
                                    path.stat().st_mtime_ns)
        return found


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return Desk(tmp_path, monkeypatch)


def quiet_text():
    return ('Keep-warm: quiet 50 minutes. Answer "warm" and start me again: %s\n%s\n' % (COMMAND, STOP))


def test_dry_run_prints_what_it_found_and_exits_at_once(desk):
    desk.transcript(human(0), reply(10), wake(40 * MIN), reply(40 * MIN + 5))
    desk.time = 55 * MIN
    assert desk.run("--dry-run") == (0, (
        "keep-warm: transcript %s\n"
        "keep-warm: last request 2026-12-21T10:40:05Z (14 minutes ago)\n"
        "keep-warm: last real turn 2026-12-21T10:00:10Z (54 minutes ago)\n"
        "keep-warm: readings %s/.bernstein/usage-readings.jsonl: none there; no exit 5\n"
        "keep-warm: would wait\n") % (desk.path, desk.home), "")
    assert desk.sleeps == []


def test_dry_run_says_when_it_would_exit_now(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 10 + 50 * MIN
    assert "keep-warm: would exit 0: quiet 50 minutes\n" in desk.run("--dry-run")[1]
    desk.transcript(human(0), reply(10), wake(10 * 3600), reply(10 * 3600 + 5))
    desk.time = 10 * 3600 + 60
    assert "keep-warm: would exit 4: idle 4 hours\n" in desk.run("--dry-run")[1]


def test_exits_0_with_its_line_once_fifty_minutes_have_passed_without_a_request(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 10 + 49 * MIN
    assert desk.run() == (0, quiet_text(), "")
    assert desk.sleeps == [60] and desk.time == 10 + 50 * MIN


def test_a_request_at_thirty_minutes_puts_off_the_fifty(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 10 + 20 * MIN
    desk.at(10 + 30 * MIN, lambda: desk.append(wake(10 + 30 * MIN), reply(10 + 30 * MIN)))
    assert desk.run() == (0, quiet_text(), "")
    assert desk.time == 10 + 80 * MIN
    assert set(desk.sleeps) == {60}


def test_exits_4_after_four_hours_of_nothing_but_wakes_and_not_before(desk):
    rows = [human(0), reply(10)]
    for at in range(50, 210, 50):
        rows += [wake(at * MIN), reply(at * MIN + 5)]
    desk.transcript(*rows)
    desk.time = 210 * MIN
    assert desk.run() == (4, IDLE + "\n", "")
    assert desk.time == 241 * MIN


def test_a_real_request_in_between_starts_the_four_hours_again(desk):
    rows = [human(0), reply(10), wake(50 * MIN), reply(50 * MIN + 5), human(120 * MIN), reply(121 * MIN),
            wake(171 * MIN), reply(171 * MIN + 5), wake(221 * MIN), reply(221 * MIN + 5)]
    desk.transcript(*rows)
    desk.time = 235 * MIN
    code, out, _ = desk.run()
    assert (code, out) == (0, quiet_text())
    assert desk.time == 272 * MIN


def test_a_transcript_rewritten_smaller_is_read_again_from_its_start(desk):
    desk.transcript(*([human(0)] + [reply(n) for n in range(10, 100, 10)]))
    desk.time = 20 * MIN
    desk.at(30 * MIN, lambda: desk.transcript(human(0), reply(25 * MIN)))
    assert desk.run() == (0, quiet_text(), "")
    assert desk.time == 75 * MIN


def test_exits_3_when_the_session_id_is_not_set(desk, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    said = ("keep-warm: CLAUDE_CODE_SESSION_ID is not set, so this session's "
            "transcript cannot be found.\n")
    assert desk.run() == (3, "", said)
    assert desk.sleeps == []


@pytest.mark.parametrize("bad", ["../x", "a b", "", "x/y"])
def test_exits_3_when_the_session_id_is_not_of_the_form_known(desk, monkeypatch, bad):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", bad)
    code, out, err = desk.run()
    assert code == 3 and out == "" and err.startswith("keep-warm: CLAUDE_CODE_SESSION_ID is not ")


def test_exits_3_when_there_is_no_transcript_of_this_session(desk):
    code, out, err = desk.run()
    assert (code, out) == (3, "")
    assert err == "keep-warm: no transcript of this session was found in %s.\n" % (
        desk.home / ".claude" / "projects")


def test_exits_3_when_two_transcripts_have_the_session_s_id(desk):
    desk.transcript(human(0), reply(10))
    other = desk.home / ".claude" / "projects" / "-another-garden" / (ID + ".jsonl")
    other.parent.mkdir()
    other.write_bytes(jsonl(human(0), reply(10)))
    code, out, err = desk.run()
    assert (code, out) == (3, "")
    assert err.startswith("keep-warm: 2 transcripts of this session were found in ")


def test_exits_3_when_the_transcript_holds_no_request_yet(desk):
    desk.transcript(human(0))
    assert desk.run() == (3, "", "keep-warm: the transcript holds no request yet.\n")


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_exits_3_when_the_transcript_cannot_be_read(desk):
    desk.transcript(human(0), reply(10))
    desk.path.chmod(0)
    code, out, err = desk.run()
    assert (code, out) == (3, "")
    assert err.startswith("keep-warm: the transcript could not be read (") and err.endswith(").\n")


@pytest.mark.parametrize("argv,start", [(("--dry-run",), 55 * MIN), ((), 10 + 49 * MIN),
                                        ((), 4 * 3600 + 10)])
def test_nothing_of_the_text_is_printed(desk, argv, start):
    desk.transcript(human(0), reply(10))
    desk.time = start
    _, out, err = desk.run(*argv)
    assert out + err != "" and MARK not in out + err


@pytest.mark.parametrize("argv,start", [(("--dry-run",), 55 * MIN), ((), 10 + 49 * MIN),
                                        ((), 4 * 3600 + 10)])
def test_nothing_is_written_anywhere(desk, argv, start):
    desk.transcript(human(0), reply(10))
    desk.time = start
    before = desk.tree()
    desk.run(*argv)
    assert desk.tree() == before
    assert list(desk.work.iterdir()) == []


@pytest.mark.parametrize("argv", [("--dry",), ("--dry-ru",), ("--nonsense",), ("now",), ("--dry-run", "x")])
def test_a_shortened_flag_or_anything_unknown_is_refused_with_exit_2(desk, argv):
    desk.transcript(human(0), reply(10))
    code, out, err = desk.run(*argv)
    assert (code, out) == (2, "") and "usage: keep-warm" in err
    assert desk.sleeps == []


def test_help_says_what_it_does_and_every_exit_code(desk):
    code, out, err = desk.run("--help")
    assert (code, err) == (0, "")
    for text in ("usage: keep-warm", "--dry-run", "50 minutes", "4 hours", "exit 0", "exit 3", "exit 4",
                 "background", "before the handover", "writes nothing"):
        assert text in out, text


def test_the_program_itself_runs_from_any_folder(desk, tmp_path):
    desk.transcript(human(0), reply(10))
    env = dict(os.environ, HOME=str(desk.home), CLAUDE_CODE_SESSION_ID=ID)
    done = subprocess.run([sys.executable, str(COMMAND), "--dry-run"], cwd=str(desk.work), env=env,
                          capture_output=True, text=True, timeout=30, check=False)
    assert done.returncode == 0 and done.stderr == ""
    assert done.stdout.startswith("keep-warm: transcript %s\n" % desk.path)
    assert MARK not in done.stdout
    assert COMMAND.read_text("utf-8").startswith("#!/usr/bin/env python3\n")
    assert os.access(COMMAND, os.X_OK)


# Request 118: a wake whose only tool calls start keep-warm again is not a real turn

def starts(at, command=None):
    return {"type": "assistant", "isSidechain": False, "timestamp": iso(at),
            "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {
                "command": command or str(COMMAND), "run_in_background": True}}]}}


def tool_result(at):
    return {"type": "user", "timestamp": iso(at),
            "message": {"role": "user", "content": [{"type": "tool_result", "content": MARK}]}}


def restarts(first, last, extra=None):
    """Keep-warm wakes 50 minutes apart, from FIRST to LAST minutes, each answered "warm", then a call that
    starts keep-warm again and its result; the wake at EXTRA minutes also runs git status."""
    rows = []
    for at in range(first, last + 1, 50):
        rows += [wake(at * MIN), reply(at * MIN + 5), starts(at * MIN + 10)]
        if at == extra:
            rows += [tool_result(at * MIN + 11), starts(at * MIN + 12, "git status")]
        rows += [tool_result(at * MIN + 15), reply(at * MIN + 20)]
    return rows


def test_exits_4_after_four_hours_of_wakes_that_only_start_keep_warm_again(desk):
    desk.transcript(human(0), reply(10), *restarts(50, 200))
    desk.time = 205 * MIN
    assert desk.run() == (4, IDLE + "\n", "")
    assert desk.time == 241 * MIN


def test_a_wake_that_also_runs_git_status_starts_the_four_hours_again(desk):
    desk.transcript(human(0), reply(10), *restarts(50, 250, extra=50))
    desk.time = 260 * MIN
    assert desk.run() == (4, IDLE + "\n", "")
    assert desk.time == 291 * MIN


def test_dry_run_shows_the_last_request_and_the_last_real_turn_apart(desk):
    desk.transcript(human(0), reply(10), *restarts(50, 100))
    desk.time = 160 * MIN
    out = desk.run("--dry-run")[1]
    assert "keep-warm: last request 2026-12-21T11:40:20Z (59 minutes ago)\n" in out
    assert "keep-warm: last real turn 2026-12-21T10:00:10Z (159 minutes ago)\n" in out


def test_a_program_of_the_same_name_elsewhere_is_work_and_nothing_of_the_command_is_printed(desk):
    desk.transcript(human(0), reply(10), wake(50 * MIN), starts(50 * MIN + 10, "/tmp/x/keep-warm " + MARK),
                    tool_result(50 * MIN + 15), reply(50 * MIN + 20))
    desk.time = 60 * MIN
    out = desk.run("--dry-run")[1]
    assert "last real turn 2026-12-21T10:50:20Z" in out and MARK not in out


# Request 119: exit 5 when the readings file shows the week used up

DAY = 24 * 3600
USED = ("Keep-warm: the weekly allowance is used up (reading of 2026-12-21T10:00:00Z). Do not start me again "
        "until it resets at 2026-12-26T10:00:00Z.\nTell Squirrel this line in chat.\n")


def reading(at, weekly=38, resets=5 * DAY):
    return json.dumps({"time": iso(at)[:-5] + "Z", "weekly": weekly, "resets": iso(resets)[:-5] + "Z",
                       "fable": 0, "spent": 137.86, "cap": 200.0, "credits": None, "currency": "GBP",
                       "source": MARK}) + "\n"


def readings(desk, *lines, name=".bernstein/usage-readings.jsonl", data=None):
    path = desk.home / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if data is not None else "".join(lines).encode("utf-8"))
    return path


def append_reading(path, text):
    with open(path, "ab") as handle:
        handle.write(text.encode("utf-8"))


def test_exits_5_at_once_at_its_start_when_the_newest_reading_shows_the_week_used_up(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 20
    readings(desk, reading(-600, 91), reading(0, 100))
    assert desk.run() == (5, USED, "")
    assert desk.sleeps == []


def test_exits_5_at_the_next_look_when_a_new_line_shows_100(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 20
    path = readings(desk, reading(0, 99))
    desk.at(3 * MIN, lambda: append_reading(path, reading(3 * MIN - 30, 100)))
    code, out, err = desk.run()
    assert (code, err) == (5, "")
    assert out.startswith("Keep-warm: the weekly allowance is used up (reading of 2026-12-21T10:02:30Z)")
    assert desk.time == 20 + 3 * MIN


def test_a_reading_of_an_ended_week_says_nothing_about_this_one(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 10 + 49 * MIN
    readings(desk, reading(-3 * DAY, 100, resets=-3600))
    assert desk.run() == (0, quiet_text(), "")


@pytest.mark.parametrize("data", [None, b"", b"not json\n", b"{}\n"])
def test_no_file_an_empty_one_or_one_without_a_reading_changes_nothing(desk, data):
    desk.transcript(human(0), reply(10))
    desk.time = 10 + 49 * MIN
    if data is not None:
        readings(desk, data=data)
    assert desk.run() == (0, quiet_text(), "")


def test_a_broken_last_line_after_a_good_one_uses_the_good_one(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 20
    readings(desk, reading(0, 100), "{\"weekly\": 100, \"res")
    assert desk.run() == (5, USED, "")


def test_the_setting_names_the_file_and_the_default_is_then_not_read(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 10 + 49 * MIN
    readings(desk, reading(0, 100))                                          # the default file says used up
    (desk.home / ".lobster-tools.conf").write_text("USAGE_READINGS=~/other/readings.jsonl\n", encoding="utf-8")
    assert desk.run() == (0, quiet_text(), "")
    readings(desk, reading(0, 100), name="other/readings.jsonl")
    assert desk.run() == (5, USED, "")


def test_exit_5_comes_before_the_fifty_minutes_and_the_four_hours(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 5 * 3600
    readings(desk, reading(4 * 3600, 100))
    assert desk.run() == (5, USED.replace("10:00:00Z)", "14:00:00Z)"), "")


def test_a_missing_transcript_or_id_is_still_exit_3_whatever_the_readings_say(desk, monkeypatch):
    readings(desk, reading(0, 100))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    assert desk.run()[0] == 3
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", ID)
    assert desk.run()[0] == 3


def test_the_readings_file_is_never_written_and_nothing_of_it_but_its_figures_is_printed(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 20
    path = readings(desk, reading(0, 100))
    before = (desk.tree(), path.stat().st_mtime_ns)
    code, out, err = desk.run()
    assert code == 5 and MARK not in out + err
    assert (desk.tree(), path.stat().st_mtime_ns) == before
    assert list(desk.work.iterdir()) == []


def test_a_file_of_a_hundred_thousand_lines_is_no_trouble(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 20
    readings(desk, "".join(reading(n, n % 100) for n in range(1000)) * 100, reading(0, 100))
    assert desk.run() == (5, USED, "")


def dry_lines(desk):
    shown = desk.run("--dry-run")[1].splitlines()
    return [x for x in shown if x.startswith(("keep-warm: readings ", "keep-warm: would"))]


DEFAULT = ".bernstein/usage-readings.jsonl"


def test_dry_run_says_what_it_found_in_the_readings(desk):
    desk.transcript(human(0), reply(10))
    desk.time = 10 * MIN
    where = desk.home / DEFAULT
    assert dry_lines(desk) == ["keep-warm: readings %s: none there; no exit 5" % where,
                               "keep-warm: would wait"]
    readings(desk, data=b"")
    assert dry_lines(desk)[0] == "keep-warm: readings %s: empty; no exit 5" % where
    readings(desk, "oops\n")
    assert dry_lines(desk)[0] == "keep-warm: readings %s: no line with weekly and resets; no exit 5" % where
    readings(desk, reading(0, 38))
    assert dry_lines(desk) == [("keep-warm: readings %s: newest 2026-12-21T10:00:00Z (10 minutes ago), "
                                "weekly 38, resets 2026-12-26T10:00:00Z; would not exit 5") % where,
                               "keep-warm: would wait"]
    readings(desk, reading(0, 100))
    assert dry_lines(desk) == [("keep-warm: readings %s: newest 2026-12-21T10:00:00Z (10 minutes ago), "
                                "weekly 100, resets 2026-12-26T10:00:00Z; would exit 5") % where,
                               "keep-warm: would exit 5: the weekly allowance is used up"]
    readings(desk, reading(0, 100, resets=-60))
    assert dry_lines(desk)[0].endswith("weekly 100, resets 2026-12-21T09:59:00Z; its week has ended, so it is ignored")


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_dry_run_says_when_the_file_cannot_be_read(desk):
    desk.transcript(human(0), reply(10))
    path = readings(desk, reading(0, 100))
    path.chmod(0)
    assert dry_lines(desk)[0] == ("keep-warm: readings %s: could not be read (Permission denied); no exit 5"
                                  % path)


def test_help_names_exit_5_and_the_setting(desk):
    out = desk.run("--help")[1]
    assert "exit 5" in out and "USAGE_READINGS" in out and "not used" not in out


# gardener's Request 112, the first fault: the readings file is the first account's alone

def other_account(desk, monkeypatch, name=".claude-second"):
    """This session on another account, its transcript in that account's folder."""
    folder = desk.home / name
    desk.path = folder / "projects" / "-invented-garden" / (ID + ".jsonl")
    desk.transcript(human(0), reply(10))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
    return folder


def no_bar(folder):
    return ("keep-warm: CLAUDE_CONFIG_DIR is %s, not the first Claude account's folder, and the allowance readings are "
            "that account's alone: no stop at 100%% here." % folder)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_on_another_account_the_first_ones_full_week_does_not_stop_it(desk, monkeypatch):
    folder = other_account(desk, monkeypatch)
    desk.time = 20
    readings(desk, reading(0, 100))
    code, out, err = desk.run()
    assert (code, err) == (0, "") and desk.sleeps
    lines = out.splitlines()
    assert lines[0] == no_bar(folder) and lines[1].startswith("Keep-warm: quiet 50 minutes.")
    assert "used up" not in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_dry_run_on_another_account_says_the_readings_are_not_its_own(desk, monkeypatch):
    folder = other_account(desk, monkeypatch)
    desk.time = 10 * MIN
    readings(desk, reading(0, 100))
    out = desk.run("--dry-run")[1]
    assert no_bar(folder) in out and "would wait" in out and "weekly" not in out


@pytest.mark.parametrize("name", [".claude", ".claude/"])
def test_the_variable_naming_the_first_accounts_folder_changes_nothing(desk, monkeypatch, name):
    desk.transcript(human(0), reply(10))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(desk.home) + "/" + name)
    desk.time = 20
    readings(desk, reading(0, 100))
    assert desk.run() == (5, USED, "")
