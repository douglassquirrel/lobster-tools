"""job turn (Request 27; PLAN.md "`job turn`"): one command at a time over every project, run by the session that asks.
The stand-in command is tests/stubs/jobstub. Time is turned by hand, but for the tests that start `job turn` as a
program, to kill it or to run two."""
import json
import os
import re
import signal
import subprocess
import sys
import time

import pytest
from job_helpers import COMMAND, NOW, STUB

SINCE = NOW
KEPT_LINE = re.compile(r"job turn: the whole output is in .*\n")


class Pond:
    """A scene whose turns are in a scratch folder, with a clock that moves only when `job turn` sleeps."""

    def __init__(self, scene, monkeypatch):
        self.scene, self.patch = scene, monkeypatch
        self.turns = scene.tmp / "turns"
        self.home = scene.tmp / "home"
        self.home.mkdir()
        # a project that asks for job turn's output to be kept (test_job_turn_kept.py has the ones that do not)
        (scene.tmp / "lobster.conf").write_text("KEEP_OUTPUT=yes\n", encoding="utf-8")
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.setenv("LOBSTER_TURNS_DIR", str(self.turns))
        monkeypatch.setenv("LOBSTER_DISK_LOW_GB", "0")     # so that no test depends on how full this disk is
        for name in ("LOBSTER_JOB_TURN", "LOBSTER_TURN_AT_MOST", "LOBSTER_TURN_UNDER", "LOBSTER_JOB_KEEPS", "LOBSTER_SECRETS_RUN"):
            monkeypatch.delenv(name, raising=False)
        self.clock, self.at = 0.0, {}

    def by_hand(self):
        """Time by hand: SECOND in `at` maps to what happens once that many seconds have been slept."""
        from lobstertools import turn

        def sleep(seconds):
            self.clock += seconds
            assert self.clock < 10000, "waited for ever"
            for moment in sorted(m for m in self.at if m <= self.clock):
                self.at.pop(moment)()
        self.patch.setattr(turn, "sleep", sleep)
        self.patch.setattr(turn, "now", lambda: self.clock)
        self.patch.setattr(turn, "load", lambda: 2.504)

    def other(self, project, how="turn", running=True):
        """Another program's place in the queue, held by this test."""
        from lobstertools import turn
        turns = turn.Turns(str(self.turns), "default")
        place = turns.enter(project, "make %s" % project, how)
        if running:
            turns.start(place)
        return lambda: turns.leave(place, turn.ENDED)

    def turn(self, *argv):
        """(exit code, stdout, what job turn says). The last line of a run, naming the file that keeps its output, is left
        out here and pinned in test_job_turn_kept.py."""
        self.by_hand()
        code, out, err = self.scene.run("turn", "--as", "pond", *argv)
        return code, out, KEPT_LINE.sub("", err)

    def program(self, project, *command):
        """`job turn` as a program of its own."""
        started = subprocess.Popen([sys.executable, COMMAND, "turn", "--as", project, "--", *command],
                                   cwd=str(self.scene.tmp), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.scene.runners.append(started)
        return started

    def places(self):
        folder = self.turns / "default" / "places"
        return [json.loads(p.read_text("utf-8")) for p in sorted(folder.iterdir())] if folder.exists() else []

    def states(self):
        return [(p["project"], p["state"]) for p in self.places()]

    def record(self):
        return [json.loads(line) for line in
                (self.turns / "default" / "runs.jsonl").read_text("utf-8").splitlines()]


@pytest.fixture
def pond(scene, monkeypatch):
    return Pond(scene, monkeypatch)


# The command, run by the session that asks

def test_with_nobody_before_the_command_runs_at_once_and_its_output_and_code_are_its_own(pond, capfd):
    code, out, err = pond.turn("--", STUB, "a", "3", "x  y", "$(touch z)", "--queue", "é")
    assert (code, out, err) == (3, "", "")
    assert capfd.readouterr() == ("x  y\0$(touch z)\0--queue\0é\0", "err a\n")
    assert pond.scene.log() == ["start a %s" % os.path.realpath(str(pond.scene.tmp)), "end a"]
    assert pond.states() == [("pond", "ended")]


def test_a_command_not_there_is_127_and_the_turn_is_given_back(pond):
    code, out, err = pond.turn("--", "no-such-command")
    assert (code, out, err) == (127, "", "job turn: no-such-command: command not found\n")
    assert pond.states() == [("pond", "ended")]
    assert pond.record()[0]["exit"] == 127


# One at a time

def test_the_second_waits_says_for_whom_and_starts_when_the_first_has_ended(pond):
    first, second = pond.other("brook"), pond.other("mere", running=False)
    pond.at = {60: first, 100: second}
    code, _, err = pond.turn("--", STUB, "a", "0")
    assert code == 0
    assert err == ("job turn: waiting: 2 before this; brook has the turn since %s: make brook\n"
                   "job turn: waiting: 1 before this; mere is waiting since %s: make mere\n"
                   "job turn: the turn is yours after 1m40s\n" % (SINCE, SINCE))
    assert pond.record()[0]["waited"] == 100


def test_two_asked_for_together_never_run_at_once_and_a_red_one_does_not_stop_the_next(pond):
    pond.scene.hold("a")
    one = pond.program("brook", STUB, "a", "1")
    pond.scene.wait_until(lambda: pond.scene.log())
    two = pond.program("mere", STUB, "b", "4")
    pond.scene.wait_until(lambda: ("mere", "waiting") in pond.states())
    assert len(pond.scene.log()) == 1
    pond.scene.go("a")
    assert (one.wait(20), two.wait(20)) == (1, 4)
    assert [line.split()[:2] for line in pond.scene.log()] == [
        ["start", "a"], ["end", "a"], ["start", "b"], ["end", "b"]]


def test_a_holder_that_was_killed_is_passed_over_by_name(pond):
    pond.scene.hold("a")
    killed = pond.program("brook", STUB, "a", "0")
    pond.scene.wait_until(lambda: pond.scene.log())
    killed.send_signal(signal.SIGKILL)
    killed.wait(20)
    code, _, err = pond.turn("--", STUB, "b", "0")
    assert code == 0
    assert err == ("job turn: passed over brook, whose program is gone (it had the turn since %s): %s a 0\n"
                   % (SINCE, STUB))
    assert pond.states() == [("brook", "passed over"), ("pond", "ended")]
    assert pond.turn("--", STUB, "c", "0")[2] == ""            # said once


def test_a_place_whose_process_number_is_in_use_again_is_still_passed_over(pond):
    pond.other("brook")()
    path = pond.turns / "default" / "places" / "0001"
    left = json.loads(path.read_text("utf-8"))
    path.write_text(json.dumps(dict(left, state="waiting", pid=os.getpid())), "utf-8")
    code, _, err = pond.turn("--", STUB, "a", "0")
    assert code == 0
    assert "passed over brook, whose program is gone (it was waiting since " in err


def test_places_are_used_again_and_their_numbers_are_not(pond):
    for name in "abc":
        assert pond.turn("--", STUB, name, "0")[0] == 0
    assert [(p["number"], p["state"]) for p in pond.places()] == [(3, "ended")]


def test_a_place_file_cut_short_is_no_bar(pond):
    pond.other("brook")()
    (pond.turns / "default" / "places" / "0001").write_text('{"numb', "utf-8")
    assert pond.turn("--", STUB, "a", "0")[0] == 0


def test_another_queue_does_not_wait_for_this_one(pond):
    pond.other("brook")
    assert pond.turn("--queue", "renders", "--", STUB, "a", "0")[::2] == (0, "")


# --at-most and --under

def test_when_at_most_has_passed_it_says_so_once_and_waits_on_until_none_runs(pond):
    pond.at = {1200: pond.other("brook")}
    code, _, err = pond.turn("--at-most", "10m", "--", STUB, "a", "0")
    assert code == 0
    assert err.splitlines()[1:] == [
        "job turn: waited 10m00s, the most asked for, and still waiting: one long run at a time; brook has the turn since "
        "%s: make brook (process %d; if it hangs, a person must stop it)" % (SINCE, os.getpid()),
        "job turn: the turn is yours after 20m00s"]
    assert [(r["how"], r["waited"]) for r in pond.record()] == [("turn", 1200)]


def test_of_three_that_wait_past_their_time_one_runs_at_every_moment(pond):      # real programs, the real clock
    pond.patch.setenv("LOBSTER_TURN_AT_MOST", "0.1s")
    pond.scene.hold("a")
    started = [pond.program("brook", STUB, "a", "0")]
    pond.scene.wait_until(lambda: pond.scene.log())
    started += [pond.program(name, STUB, name, "0") for name in ("mere", "fen", "tarn")]
    pond.scene.wait_until(lambda: sum(state != "ended" for _, state in pond.states()) == 4)
    time.sleep(1.5)                                          # each has looked again, its time long past
    assert len(pond.scene.log()) == 1
    pond.scene.go("a")
    assert [program.wait(20) for program in started] == [0, 0, 0, 0]
    log = [line.split()[:2] for line in pond.scene.log()]
    assert [verb for verb, _ in log] == ["start", "end"] * 4 and [a for _, a in log[::2]] == [a for _, a in log[1::2]]


def test_a_run_with_a_later_number_that_already_runs_is_waited_for(pond):
    from lobstertools import turn
    turns = turn.Turns(str(pond.turns), "default")
    mine, later = turns.enter("pond", "make"), turns.enter("brook", "make", "at most")
    later.write(state="running", started=NOW)                                       # as an older version starts one
    assert [p["project"] for p in turns.start(mine)[1]] == ["brook"]


def test_those_after_one_that_runs_beside_wait_for_it_too(pond):
    pond.at = {30: pond.other("brook", how="at most")}
    assert pond.turn("--", STUB, "a", "0")[0] == 0
    assert pond.record()[0]["waited"] == 30


def test_under_runs_at_once_and_nobody_waits_for_it(pond):
    pond.other("brook")
    code, _, err = pond.turn("--under", "5m", "--", STUB, "a", "0")
    assert (code, err) == (0, "")
    assert (pond.record()[0]["how"], pond.record()[0]["waited"]) == ("under", 0)


def test_nobody_waits_for_one_that_runs_under(pond):
    pond.other("brook", how="under")
    assert pond.turn("--", STUB, "a", "0")[::2] == (0, "")


def test_one_that_runs_under_for_longer_than_the_setting_is_waited_for(pond):
    pond.patch.setenv("LOBSTER_JOB_NOW", "2026-11-21T16:24:59+00:00")         # five minutes and a second before NOW
    pond.at = {30: pond.other("brook", how="under")}
    pond.patch.setenv("LOBSTER_JOB_NOW", NOW)
    code, _, err = pond.turn("--", STUB, "a", "0")
    assert code == 0 and pond.record()[0]["waited"] == 30
    assert "brook runs without a turn, as short, since 2026-11-21T16:24:59+00:00: make brook" in err


def test_under_more_than_the_setting_takes_its_turn_and_says_so(pond):
    pond.at = {30: pond.other("brook")}
    (pond.home / ".lobster-tools.conf").write_text("TURN_UNDER=2m\n")
    code, _, err = pond.turn("--under", "3m", "--", STUB, "a", "0")
    assert code == 0
    assert err.splitlines()[0] == "job turn: --under 3m is more than TURN_UNDER (2m), so it takes its turn"
    assert pond.record()[0]["how"] == "turn"


def test_the_most_to_wait_can_be_set_once_for_every_session_and_the_flag_wins(pond):
    (pond.home / ".lobster-tools.conf").write_text("TURN_AT_MOST=2m\n")
    pond.at = {300: pond.other("brook")}
    assert "waited 2m00s, the most asked for, and still waiting" in pond.turn("--", STUB, "a", "0")[2]
    pond.at = {600: pond.other("brook")}
    assert "waited 1m00s, the most asked for, and still waiting" in pond.turn("--at-most", "1m", "--", STUB, "b", "0")[2]


# Stopped

@pytest.mark.parametrize("signum, code", [(signal.SIGINT, 130), (signal.SIGTERM, 143)])
def test_a_stop_while_waiting_gives_up_the_place_and_never_runs_the_command(pond, signum, code):
    pond.other("brook")
    pond.at = {5: lambda: signal.raise_signal(signum)}
    before = signal.getsignal(signum)
    got, _, err = pond.turn("--", STUB, "a", "0")
    assert got == code
    assert err.splitlines()[-1] == "job turn: stopped while waiting: the place is given up, the command not run"
    assert pond.scene.log() == [] and pond.states()[1] == ("pond", "given up")
    assert not (pond.turns / "default" / "runs.jsonl").exists()
    assert signal.getsignal(signum) is before


def test_a_stop_while_the_command_runs_is_passed_on_to_it_and_the_run_recorded(pond):
    pond.scene.hold("a")
    running = pond.program("brook", STUB, "a", "0")
    pond.scene.wait_until(lambda: pond.scene.log())
    running.send_signal(signal.SIGTERM)
    assert running.wait(20) == 143
    assert "end a" not in pond.scene.log()
    assert pond.states() == [("brook", "ended")]
    assert pond.record()[0]["exit"] == 143


# The record

def test_each_run_leaves_one_whole_line_in_the_record(pond):
    pond.turn("--", STUB, "a", "0", "x y")
    pond.turn("--", STUB, "b", "1")
    first, second = pond.record()
    assert first.pop("output").endswith(".out")        # where the run's output is kept: test_job_turn_kept.py
    assert first == {"ended": NOW, "project": "pond", "command": "%s a 0 'x y'" % STUB, "how": "turn",
                     "waited": 0, "took": 0, "exit": 0, "load_start": 2.5, "load_end": 2.5}
    assert second["exit"] == 1


def test_a_record_that_cannot_be_written_is_said_and_the_code_stays_the_commands(pond):
    (pond.turns / "default" / "runs.jsonl").mkdir(parents=True)
    code, _, err = pond.turn("--", STUB, "a", "3")
    assert code == 3
    assert err == ("job turn: this run is not recorded: %s: Is a directory\n"
                   % (pond.turns / "default" / "runs.jsonl"))


# Where it is, and what it is given

def test_the_folder_is_under_home_unless_it_is_set_or_given(pond):
    pond.patch.delenv("LOBSTER_TURNS_DIR")
    assert pond.turn("--", STUB, "a", "0")[0] == 0
    assert (pond.home / ".lobster-tools" / "turns" / "default" / "runs.jsonl").is_file()
    (pond.home / ".lobster-tools.conf").write_text("TURNS_DIR=~/shared\n")
    assert pond.turn("--", STUB, "b", "0")[0] == 0
    assert (pond.home / "shared" / "default" / "runs.jsonl").is_file()
    assert pond.turn("--dir", "here", "--", STUB, "c", "0")[0] == 0
    assert (pond.scene.tmp / "here" / "default" / "runs.jsonl").is_file()


def test_a_folder_that_cannot_be_used_is_125_and_the_command_is_not_run(pond):
    pond.turns.write_text("a file")
    code, _, err = pond.turn("--", STUB, "a", "0")
    assert code == 125
    assert err.startswith("job turn: cannot use the folder of turns %s: " % pond.turns)
    assert err.endswith("; the command is not run (--dir or TURNS_DIR names another folder)\n")
    assert pond.scene.log() == []


def test_inside_a_turn_the_command_runs_with_no_second_place(pond):
    pond.other("brook")
    pond.patch.setenv("LOBSTER_JOB_TURN", str(pond.turns / "default"))
    code, _, err = pond.turn("--", STUB, "a", "5")
    assert (code, err) == (5, "job turn: inside a turn already: running at once\n")
    assert pond.states() == [("brook", "running")]


def test_the_command_is_told_that_it_is_inside_a_turn(pond, capfd):
    assert pond.turn("--", "/usr/bin/printenv", "LOBSTER_JOB_TURN")[0] == 0
    assert capfd.readouterr().out == "%s\n" % (pond.turns / "default")


def test_a_dry_run_says_what_it_would_do_and_writes_nothing(pond):
    assert pond.turn("--dry-run", "--", STUB, "a b", "0") == (
        0, "Would run at once: %s 'a b' 0\n" % STUB, "")
    assert not pond.turns.exists()
    pond.other("brook")
    before = pond.places()
    assert pond.turn("--dry-run", "--", STUB, "a", "0") == (
        0, "Would run in its turn: %s a 0\nwaiting: 1 before this; brook has the turn since %s: make brook\n"
        % (STUB, SINCE), "")
    assert pond.places() == before and pond.scene.log() == []


@pytest.mark.parametrize("argv, said", [
    (["turn", "echo", "x"], "put the command after --: job turn [--queue NAME] -- COMMAND [ARG ...]"),
    (["turn", "--"], "no command after --"),
    (["turn", "--queue", "../x", "--", "echo"], "a queue name is letters"),
    (["turn", "--at-most", "10x", "--", "echo"], "'10x' is not a length of time"),
    (["turn", "--under", "", "--", "echo"], "'' is not a length of time"),
    (["turn", "--at", "10m", "--", "echo"], "unrecognized arguments: --at"),
    (["add", "--go", "--", "echo"], "unrecognized arguments: --go"),
    (["run", "--que", "x"], "unrecognized arguments: --que"),
    (["list", "--que", "x"], "unrecognized arguments: --que"),
    (["wait", "--time", "1"], "unrecognized arguments: --time"),
    (["cancel", "--run", "1"], "unrecognized arguments: --run"),
])
def test_wrong_arguments_and_shortened_flags_are_refused(pond, argv, said):
    code, _, err = pond.scene.run(*argv)
    assert code == 2 and said in err
    assert not pond.turns.exists() and not (pond.scene.tmp / "jobs").exists()


@pytest.mark.parametrize("line, said", [
    ("TURN_AT_MOST=soon", "TURN_AT_MOST: 'soon' is not a length of time"),
    ("TURN_UNDER=0m", "TURN_UNDER: '0m' is not a length of time"),
    ("no equals sign", "~/.lobster-tools.conf cannot be read: line 1"),
])
def test_a_wrong_setting_is_refused_before_anything_runs(pond, line, said):
    (pond.home / ".lobster-tools.conf").write_text(line + "\n")
    code, _, err = pond.turn("--", STUB, "a", "0")
    assert code == 2 and said in err
    assert pond.scene.log() == [] and not pond.turns.exists()


@pytest.mark.parametrize("folder", ["~/turns", "$HOME/turns", "turns"])
def test_a_turns_dir_that_is_not_a_full_path_is_refused_wherever_it_is_asked(pond, folder):
    pond.patch.setenv("LOBSTER_TURNS_DIR", folder)
    for code, out, err in (pond.turn("--", STUB, "a", "0"), pond.scene.run("list", "--turns")):
        assert (code, out) == (2, "")
        assert ("TURNS_DIR: '%s' is not a full path, so each project would have a queue of its own" % folder) in err
    assert pond.scene.log() == []


# job list --turns

def test_the_list_shows_who_has_the_turn_who_waits_and_whose_program_is_gone(pond):
    pond.other("brook"), pond.other("mere", running=False), pond.other("fen", how="under")
    pond.other("tarn")()
    path = pond.turns / "default" / "places" / "0004"
    path.write_text(json.dumps(dict(json.loads(path.read_text("utf-8")), state="running")), "utf-8")
    code, out, err = pond.scene.run("list", "--turns")
    assert (code, err) == (0, "")
    assert out == ("Turns default (%s):\n"
                   "  brook has the turn since %s: make brook\n"
                   "  mere is waiting since %s: make mere\n"
                   "  fen runs without a turn, as short, since %s: make fen\n"
                   "  tarn: its program is gone; the next turn passes it over: make tarn\n"
                   "Each run is a line in %s\n"
                   % (pond.turns / "default", SINCE, SINCE, SINCE, pond.turns / "default" / "runs.jsonl"))


def test_the_list_of_no_turns_says_so_and_makes_nothing(pond):
    assert pond.scene.run("list", "--turns") == (
        0, "Turns default (%s): nobody has the turn or waits\n" % (pond.turns / "default"), "")
    assert not pond.turns.exists()


def test_a_dry_run_inside_a_turn_runs_nothing(pond):
    pond.other("brook")
    pond.patch.setenv("LOBSTER_JOB_TURN", str(pond.turns / "default"))
    assert pond.turn("--dry-run", "--", STUB, "a", "0") == (0, "Would run at once: %s a 0\n" % STUB, "")
    assert pond.scene.log() == []


def test_a_list_of_turns_that_cannot_be_read_is_said_plainly(pond):
    (pond.turns / "default" / "places").mkdir(parents=True)
    (pond.turns / "default" / "places").chmod(0)
    try:
        code, out, err = pond.scene.run("list", "--turns")
    finally:
        (pond.turns / "default" / "places").chmod(0o755)
    assert (code, out) == (125, "")
    assert err.startswith("job: cannot use the folder of turns %s: " % pond.turns) and "Traceback" not in err
    assert "the command is not run" not in err
