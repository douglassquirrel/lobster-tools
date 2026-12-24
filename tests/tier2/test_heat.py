"""heat, the command (Request 123; PLAN.md "`heat`"). Called in-process with macOS's notification
library replaced by a fake, the wall clock and the pause replaced, and the stand-in
tests/stubs/pmset linked onto PATH. Every level and charge here is invented."""
import contextlib
import importlib
import io
import json
import os
import pathlib
import subprocess
import sys

import pytest

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")

HERE = pathlib.Path(__file__).resolve().parent
STUB = HERE.parent / "stubs" / "pmset"
COMMAND = HERE.parents[1] / "heat"
WORDS = ["nominal", "moderate", "heavy", "trapping", "sleeping"]
KEY = b"com.apple.system.thermalpressurelevel"
ON_BATTERY = ("Now drawing from 'Battery Power'\n -InternalBattery-0 (id=4242424)\t62%; "
              "discharging; 2:05 remaining present: true\n")
ON_MAINS = ("Now drawing from 'AC Power'\n -InternalBattery-0 (id=4242424)\t80%; charging; 1:02 "
            "remaining present: true\n")


class Library:
    """notify(3) as heat calls it: answers each reading from a list, the last repeating."""

    def __init__(self):
        self.levels, self.registered, self.reads = [0], [], 0
        self.register_status = self.state_status = 0

        def notify_register_file_descriptor(name, fd, flags, token):
            self.registered.append((name, flags))
            fd._obj.value, token._obj.value = 77, 5
            return self.register_status

        def notify_get_state(token, state):
            assert token == 5 or token.value == 5
            self.reads += 1
            state._obj.value = self.levels[min(self.reads, len(self.levels)) - 1]
            return self.state_status

        self.notify_register_file_descriptor = notify_register_file_descriptor
        self.notify_get_state = notify_get_state


class Mac:
    def __init__(self, tmp_path, monkeypatch):
        self.heat = importlib.import_module("lobstertools.heat")
        battery = importlib.import_module("lobstertools.battery")
        self.stub, self.work = tmp_path / "stub", tmp_path / "work"
        for folder in (self.stub, self.work, tmp_path / "bin"):
            folder.mkdir()
        os.symlink(str(STUB), str(tmp_path / "bin" / "pmset"))
        (self.work / "notes.txt").write_text("kept\n")
        monkeypatch.chdir(self.work)
        monkeypatch.setenv("HOME", str(self.work))
        monkeypatch.setenv("PATH", "%s:/usr/bin:/bin" % (tmp_path / "bin"))
        monkeypatch.setenv("PMSTUB_DIR", str(self.stub))
        monkeypatch.setattr(battery, "platform", "darwin")
        monkeypatch.setattr(self.heat, "platform", "darwin")
        self.library = Library()
        monkeypatch.setattr(self.heat, "library", lambda: self.library)
        self.time, self.pauses = 5000.0, []
        monkeypatch.setattr(self.heat, "clock", lambda: self.time)
        monkeypatch.setattr(self.heat, "wait_for_notice", self.pause)
        self.says(ON_BATTERY)

    def pause(self, fd, seconds):
        assert fd == 77 and seconds > 0
        self.pauses.append(seconds)
        self.time += seconds

    def says(self, text):
        (self.stub / "answer").write_text(text)

    def run(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = self.heat.main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()


@pytest.fixture
def mac(tmp_path, monkeypatch):
    return Mac(tmp_path, monkeypatch)


# status

@pytest.mark.parametrize("level", range(5))
def test_status_says_each_level_in_words_with_its_number(mac, level):
    mac.library.levels = [level]
    line = "Heat level %d, %s; on battery, charge 62%%.\n" % (level, WORDS[level])
    assert mac.run("status") == (0, line, "")
    assert mac.library.registered == [(KEY, 0)]


@pytest.mark.parametrize("level", range(5))
def test_status_json_gives_the_same_facts_on_one_line(mac, level):
    mac.library.levels = [level]
    mac.says(ON_MAINS)
    code, out, err = mac.run("status", "--json")
    assert (code, err, out.count("\n")) == (0, "", 1)
    assert json.loads(out) == {"level": level, "name": WORDS[level], "power": "mains",
                               "percent": 80}


def test_status_still_gives_the_heat_when_the_battery_cannot_be_read(mac):
    mac.says("nonsense\n")
    code, out, err = mac.run("status")
    assert (code, out) == (0, "Heat level 0, nominal; battery or mains power not known.\n")
    assert err.startswith("heat: the heat was read, but not the battery: could not understand")
    code, out, _ = mac.run("status", "--json")
    assert code == 0
    assert json.loads(out) == {"level": 0, "name": "nominal", "power": None, "percent": None}


# the level cannot be read: exit 4, and never a level

def test_a_machine_that_is_not_a_mac_is_told_so(mac, monkeypatch):
    monkeypatch.setattr(mac.heat, "platform", "linux")
    for argv in (["status"], ["status", "--json"], ["wait", "--below", "1"]):
        code, out, err = mac.run(*argv)
        assert (code, out) == (4, "")
        assert err.startswith("heat: this command is for a session on the Mac")
    assert mac.library.registered == []


def test_a_refused_registration_is_cannot_tell(mac):
    mac.library.register_status = 7
    assert mac.run("status") == (
        4, "", ("heat: macOS's notification service would not give the heat level (status 7), so "
                "it cannot be read. Try again.\n"))


def test_a_refused_reading_is_cannot_tell(mac):
    mac.library.state_status = 2
    code, out, err = mac.run("wait", "--below", "1")
    assert (code, out) == (4, "") and "(status 2)" in err


def test_a_library_without_the_calls_is_cannot_tell(mac, monkeypatch):
    monkeypatch.setattr(mac.heat, "library", object)
    code, out, err = mac.run("status")
    assert (code, out) == (4, "")
    assert err.startswith("heat: macOS's notification library could not be used (")


@pytest.mark.parametrize("number", [5, 30, 2 ** 64 - 1])
def test_a_number_that_is_no_level_is_cannot_tell(mac, number):
    mac.library.levels = [number]
    assert mac.run("status") == (
        4, "", "heat: macOS gave %d as the heat level, which is not one of the five it has on a "
               "Mac (0 to 4), so no level is given.\n" % number)


def test_a_reading_that_fails_during_a_wait_ends_it(mac):
    mac.library.levels = [0, 1, 9]
    code, out, err = mac.run("wait", "--at-or-above", "2")
    assert (code, out) == (4, "") and "macOS gave 9" in err


# wait

def test_wait_at_or_above_returns_only_at_the_level(mac):
    mac.library.levels = [0, 1, 0, 1, 2]
    assert mac.run("wait", "--at-or-above", "2") == (
        0, "Heat level 2, heavy; on battery, charge 62%.\n", "")
    assert mac.library.reads == 5 and len(mac.library.registered) == 1
    assert (mac.stub / "count").read_text() == "x\n"      # the battery is read once, at the end


def test_wait_at_or_above_returns_at_once_when_it_is_hotter_already(mac):
    mac.library.levels = [3]
    assert mac.run("wait", "--at-or-above", "2")[:2] == (
        0, "Heat level 3, trapping; on battery, charge 62%.\n")
    assert mac.pauses == []


def test_wait_below_returns_only_under_the_level(mac):
    mac.library.levels = [3, 2, 1]
    assert mac.run("wait", "--below", "2") == (
        0, "Heat level 1, moderate; on battery, charge 62%.\n", "")
    assert mac.library.reads == 3


@pytest.mark.parametrize("option, now, said", [
    ("--at-or-above", 1, "the level was never 2 (heavy) or more; it is now 1, moderate"),
    ("--below", 3, "the level was never under 2 (heavy); it is now 3, trapping"),
])
def test_the_timeout_has_its_own_exit_code_and_a_line(mac, option, now, said):
    mac.library.levels = [now]
    assert mac.run("wait", option, "2", "--timeout", "90") == (
        5, "", "heat: nothing to report: in 90 seconds %s. Run it again to keep watching.\n" % said)
    assert sum(mac.pauses) == 90


def test_the_timeout_is_45_minutes_unless_given_and_0_never_gives_up(mac):
    assert mac.run("wait", "--at-or-above", "2")[0] == 5
    assert sum(mac.pauses) == 2700
    mac.library.levels, mac.library.reads = [0] * 500 + [2], 0
    assert mac.run("wait", "--at-or-above", "2", "--timeout", "0")[0] == 0


def test_stopping_a_wait_by_hand_is_not_a_traceback(mac, monkeypatch):
    def stopped(fd, seconds):
        raise KeyboardInterrupt
    monkeypatch.setattr(mac.heat, "wait_for_notice", stopped)
    assert mac.run("wait", "--at-or-above", "2") == (130, "", "heat: stopped.\n")


# refusals

@pytest.mark.parametrize("option", ["--at-or-above", "--below"])
@pytest.mark.parametrize("level", ["5", "-1", "hot", "", "1.5", "02", "٢", "2\n"])
def test_a_level_that_is_not_0_to_4_is_refused(mac, option, level):
    code, out, err = mac.run("wait", option, level)
    assert (code, out) == (2, "")
    assert ("%s must be a whole number from 0 to 4 (0 nominal, 1 moderate, 2 heavy, 3 trapping, 4 "
            "sleeping), not %r" % (option, level)) in err
    assert mac.library.registered == []


def test_below_0_is_refused_since_nothing_is_under_it(mac):
    code, out, err = mac.run("wait", "--below", "0")
    assert (code, out) == (2, "") and "--below 0 could never be: 0 is the lowest level" in err


@pytest.mark.parametrize("argv, said", [
    ([], "required"),
    (["wait"], "one of the arguments --at-or-above --below is required"),
    (["wait", "--below", "2", "--at-or-above", "3"], "not allowed with"),
    (["wait", "--below", "2", "--below", "3"], "--below is given twice; give it once"),
    (["wait", "--bel", "2"], "required"),
    (["status", "--js"], "unrecognized arguments: --js"),
    (["wait", "--below", "2", "--timeout", "-5"], "--timeout must be a number of seconds from 0"),
    (["wait", "--below", "2", "--timeout", "nan"], "--timeout must be a number of seconds from 0"),
    (["wait", "--below", "2", "--timeout", "inf"], "--timeout must be a number of seconds from 0"),
])
def test_usage_errors_exit_2(mac, argv, said):
    code, out, err = mac.run(*argv)
    assert (code, out) == (2, "") and said in err


# what it never does

def test_no_run_writes_anything(mac):
    mac.library.levels = [0, 2]
    for argv in (["status"], ["status", "--json"], ["wait", "--at-or-above", "2"],
                 ["wait", "--below", "1", "--timeout", "3"], ["wait", "--below", "9"]):
        mac.run(*argv)
    assert [p.name for p in mac.work.rglob("*")] == ["notes.txt"]
    assert (mac.work / "notes.txt").read_text() == "kept\n"


def test_the_program_itself_runs_from_any_folder(tmp_path):
    for argv, code in ((["--help"], 0), (["wait", "--help"], 0), (["wait", "--below", "7"], 2)):
        done = subprocess.run([sys.executable, str(COMMAND)] + argv, cwd=str(tmp_path),
                              capture_output=True, check=False)
        assert done.returncode == code
        assert b"Traceback" not in done.stderr
    assert list(tmp_path.iterdir()) == []
