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
        "keep-warm: would wait\n") % desk.path, "")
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


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_exits_4_after_four_hours_of_wakes_that_only_start_keep_warm_again(desk):
    desk.transcript(human(0), reply(10), *restarts(50, 250))
    desk.time = 260 * MIN
    assert desk.run() == (4, IDLE + "\n", "")
    assert desk.time == 241 * MIN


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_wake_that_also_runs_git_status_starts_the_four_hours_again(desk):
    desk.transcript(human(0), reply(10), *restarts(50, 250, extra=50))
    desk.time = 260 * MIN
    assert desk.run() == (4, IDLE + "\n", "")
    assert desk.time == 291 * MIN


@pytest.mark.xfail(strict=True, reason="waiting for the code")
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
