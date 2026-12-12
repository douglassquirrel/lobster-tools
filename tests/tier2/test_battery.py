"""battery, the command (Request 53 from bernstein; PLAN.md "Settled" 91). Called in-process with
the stand-in tests/stubs/pmset linked onto PATH and the wall clock and the sleep replaced, but for
the runs of the program itself at the end. Every output the stand-in gives is invented."""
import contextlib
import hashlib
import io
import json
import os
import pathlib
import subprocess
import sys

import pytest

from lobstertools import battery

HERE = pathlib.Path(__file__).resolve().parent
STUB = HERE.parent / "stubs" / "pmset"
COMMAND = HERE.parents[1] / "battery"

HEAD_BATTERY = "Now drawing from 'Battery Power'\n"
HEAD_MAINS = "Now drawing from 'AC Power'\n"


def on_battery(percent, left="2:05 remaining"):
    return HEAD_BATTERY + (" -InternalBattery-0 (id=4242424)\t%d%%; discharging; %s present: "
                           "true\n" % (percent, left))


def on_mains(percent, state="charging; 1:02 remaining"):
    return HEAD_MAINS + (" -InternalBattery-0 (id=4242424)\t%d%%; %s present: true\n"
                         % (percent, state))


@pytest.fixture(scope="module", autouse=True)
def the_pmset_stand_in_is_never_written_over():
    before = hashlib.sha256(STUB.read_bytes()).hexdigest()
    yield
    assert hashlib.sha256(STUB.read_bytes()).hexdigest() == before


class Mac:
    """A scratch folder to work in, the stand-in on PATH as pmset, and a fake wall clock that each
    sleep advances."""

    def __init__(self, tmp_path, monkeypatch):
        self.stub = tmp_path / "stub"
        self.stub.mkdir()
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        os.symlink(str(STUB), str(self.bin / "pmset"))
        self.work = tmp_path / "work"
        self.work.mkdir()
        (self.work / "notes.txt").write_text("kept\n")
        monkeypatch.chdir(self.work)
        monkeypatch.setenv("HOME", str(self.work))
        monkeypatch.setenv("PATH", "%s:/usr/bin:/bin" % self.bin)
        monkeypatch.setenv("PMSTUB_DIR", str(self.stub))
        monkeypatch.setenv("LC_ALL", "fr_FR.UTF-8")
        monkeypatch.setattr(battery, "platform", "darwin")
        self.time, self.sleeps = 5000.0, []
        monkeypatch.setattr(battery, "clock", lambda: self.time)
        monkeypatch.setattr(battery, "sleep", self.sleep)

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.time += seconds

    def says(self, text, look=None):
        name = "answer" if look is None else "answer-%d" % look
        (self.stub / name).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def run(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = battery.main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def looks(self):
        path = self.stub / "count"
        return len(path.read_text().splitlines()) if path.exists() else 0

    def argv(self, n):
        return (self.stub / ("argv-%d" % n)).read_bytes().split(b"\0")[:-1]

    def files(self):
        return sorted((str(p.relative_to(self.work)), p.read_bytes() if p.is_file() else None)
                      for p in self.work.rglob("*"))


@pytest.fixture
def mac(tmp_path, monkeypatch):
    return Mac(tmp_path, monkeypatch)


# status

def test_status_prints_one_line_and_exits_0(mac):
    mac.says(on_battery(73, "4:41 remaining"))
    line = "Battery 73%, on battery, not charging, about 4 h 41 min left (macOS's estimate).\n"
    assert mac.run("status") == (0, line, "")


def test_status_runs_pmset_once_with_g_batt_and_nothing_else(mac):
    mac.says(on_mains(80))
    assert mac.run("status") == (0, "Battery 80%, on mains power, charging.\n", "")
    assert mac.looks() == 1 and mac.argv(1) == [b"-g", b"batt"]
    assert (mac.stub / "lc-1").read_text() == "C"
    assert (mac.stub / "stdin-1").read_bytes() == b""


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_status_json_gives_the_same_facts_as_fields_on_one_line(mac):
    """Changed for Request 70: the facts gain "warning", null when macOS gives none."""
    mac.says(on_battery(73, "4:41 remaining"))
    code, out, err = mac.run("status", "--json")
    assert (code, err) == (0, "") and out.count("\n") == 1
    assert json.loads(out) == {"battery": True, "percent": 73, "power": "battery",
                               "charging": False, "minutes_left": 281, "warning": None}
    mac.says(on_battery(64, "(no estimate)"))
    assert json.loads(mac.run("status", "--json")[1])["minutes_left"] is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_status_on_a_mac_with_no_battery_says_so_and_exits_0(mac):
    """Changed for Request 70: the facts gain "warning"."""
    mac.says(HEAD_MAINS)
    assert mac.run("status") == (0, "No battery: this Mac runs on mains power only.\n", "")
    code, out, err = mac.run("status", "--json")
    assert (code, err) == (0, "")
    assert json.loads(out) == {"battery": False, "percent": None, "power": "mains",
                               "charging": False, "minutes_left": None, "warning": None}


NOT_UNDERSTOOD = ("battery: could not understand what `pmset -g batt` printed, so no figure is "
                  "given. It printed:\n%s\nIf macOS has changed what it prints, ask lobster-tools "
                  "to teach battery the new form.\n")


def test_output_it_cannot_understand_is_exit_4_saying_what_it_read_without_the_id(mac):
    mac.says(on_mains(80, "resting; 1:02 remaining"))
    code, out, err = mac.run("status")
    assert (code, out) == (4, "")
    assert err == NOT_UNDERSTOOD % ("    Now drawing from 'AC Power'\n     -InternalBattery-0 "
                                    "(id=…)\t80%; resting; 1:02 remaining present: true")
    assert "4242424" not in err


def test_no_output_at_all_is_not_understood(mac):
    code, out, err = mac.run("status", "--json")
    assert (code, out, err) == (4, "", NOT_UNDERSTOOD % "    (nothing)")


def test_output_that_is_not_text_is_not_understood_and_no_traceback(mac):
    mac.says(b"Now drawing from '\xff\xfe Power'\n")
    code, out, err = mac.run("status")
    assert (code, out) == (4, "") and err.startswith("battery: could not understand")
    assert "Traceback" not in err


def test_pmset_failing_is_exit_4_with_its_reason(mac):
    mac.says(on_battery(73))
    (mac.stub / "exit").write_text("3")
    (mac.stub / "err").write_text("pmset: no power management here\nmore\n")
    assert mac.run("status") == (4, "", (
        "battery: `pmset -g batt` failed (exit 3: pmset: no power management here), so the "
        "battery cannot be read. Run `pmset -g batt` yourself to see why.\n"))
    (mac.stub / "err").write_text("")
    assert mac.run("status")[2] == (
        "battery: `pmset -g batt` failed (exit 3), so the battery cannot be read. Run `pmset -g "
        "batt` yourself to see why.\n")


NO_PMSET = ("battery: pmset was not found, so the battery cannot be read. This command is for a "
            "session on the Mac, where pmset is in /usr/bin: check that /usr/bin is on PATH.\n")


def test_no_pmset_on_path_is_exit_4(mac, monkeypatch, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    assert mac.run("status") == (4, "", NO_PMSET)
    assert mac.run("wait", "--below", "30") == (4, "", NO_PMSET)


def test_pmset_that_does_not_answer_is_exit_4(mac, monkeypatch):
    def hang(argv, **options):
        raise subprocess.TimeoutExpired(argv, options["timeout"])
    monkeypatch.setattr(battery.subprocess, "run", hang)
    assert mac.run("status") == (4, "", (
        "battery: `pmset -g batt` did not answer in 10 seconds, so the battery cannot be read. "
        "Try again.\n"))


def test_pmset_that_cannot_be_started_is_exit_4(mac, monkeypatch):
    def refuse(argv, **options):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(battery.subprocess, "run", refuse)
    code, out, err = mac.run("status")
    assert (code, out) == (4, "")
    assert err == ("battery: pmset could not be run (Permission denied), so the battery cannot be "
                   "read.\n")


NOT_A_MAC = ("battery: this command is for a session on the Mac: it reads the battery with "
             "macOS's pmset, and this machine is not a Mac (it is %s). Run it from a session on "
             "the Mac.\n")


def test_a_machine_that_is_not_a_mac_is_refused_before_anything_is_run(mac, monkeypatch):
    monkeypatch.setattr(battery, "platform", "linux")
    mac.says(on_battery(20))
    assert mac.run("status") == (4, "", NOT_A_MAC % "linux")
    assert mac.run("status", "--json") == (4, "", NOT_A_MAC % "linux")
    assert mac.run("wait", "--below", "30") == (4, "", NOT_A_MAC % "linux")
    assert mac.looks() == 0 and mac.sleeps == []


# wait

def test_wait_returns_at_once_with_the_status_line_when_already_low(mac):
    mac.says(on_battery(25))
    assert mac.run("wait", "--below", "30") == (
        0, "Battery 25%, on battery, not charging, about 2 h 5 min left (macOS's estimate).\n", "")
    assert mac.sleeps == [] and mac.looks() == 1


def test_wait_does_not_return_on_mains_power_then_does_on_battery(mac):
    mac.says(on_mains(25), look=1)
    mac.says(on_mains(25), look=2)
    mac.says(on_battery(25))
    code, out, err = mac.run("wait", "--below", "30")
    assert (code, err) == (0, "") and out.startswith("Battery 25%, on battery")
    assert mac.looks() == 3 and mac.time == 5120


def test_wait_returns_on_the_third_look_and_its_line_says_29(mac):
    mac.says(on_battery(40), look=1)
    mac.says(on_battery(31), look=2)
    mac.says(on_battery(29), look=3)
    mac.says(on_battery(5))
    code, out, err = mac.run("wait", "--below", "30", "--every", "20")
    assert (code, err) == (0, "") and out.startswith("Battery 29%, on battery")
    assert mac.looks() == 3 and mac.time == 5040
    assert [mac.argv(n) for n in (1, 2, 3)] == [[b"-g", b"batt"]] * 3


def test_wait_at_the_level_exactly_gives_up_at_the_timeout_with_exit_5_and_no_warning(mac):
    mac.says(on_battery(30))
    code, out, err = mac.run("wait", "--below", "30", "--timeout", "90")
    assert (code, out) == (5, "")
    assert err == ("battery: nothing to report: in 90 seconds the Mac was never on its battery "
                   "with the charge under 30%. Run it again to keep watching.\n")
    assert mac.time == 5090 and mac.looks() == 3


def test_wait_waits_2700_seconds_and_looks_every_60_when_not_told(mac):
    args = battery.parse(["wait", "--below", "30"])
    assert (args.below, args.timeout, args.every) == (30, 2700, 60)
    assert battery.parse(["wait", "--below", "1", "--timeout", "0"]).timeout == 0
    assert battery.parse(["wait", "--below", "99", "--every", "1"]).every == 1


@pytest.mark.parametrize("level", ["0", "100", "ten", "30.5", "-5", "", " 30", "३०"])
def test_a_level_that_is_not_a_whole_number_from_1_to_99_is_refused(mac, level):
    mac.says(on_battery(5))
    code, out, err = mac.run("wait", "--below=%s" % level)
    assert (code, out) == (2, "")
    assert err.endswith("battery wait: error: --below must be a whole number from 1 to 99, not "
                        "%r\n" % level)
    assert mac.looks() == 0


def test_wait_without_a_level_is_refused(mac):
    code, out, err = mac.run("wait")
    assert (code, out) == (2, "") and "--below" in err and mac.looks() == 0


@pytest.mark.parametrize("flag, value, why", [
    ("--every", "0", "--every must be a number of seconds from 1 up, not 0"),
    ("--every", "0.5", "--every must be a number of seconds from 1 up, not 0.5"),
    ("--every", "-60", "--every must be a number of seconds from 1 up, not -60"),
    ("--every", "nan", "--every must be a number of seconds from 1 up, not nan"),
    ("--every", "inf", "--every must be a number of seconds from 1 up, not inf"),
    ("--timeout", "-1", "--timeout must be a number of seconds from 0 up, not -1"),
    ("--timeout", "nan", "--timeout must be a number of seconds from 0 up, not nan"),
    ("--timeout", "inf", "--timeout must be a number of seconds from 0 up, not inf"),
])
def test_a_bad_timeout_or_interval_is_refused(mac, flag, value, why):
    mac.says(on_battery(5))
    code, out, err = mac.run("wait", "--below", "30", "%s=%s" % (flag, value))
    assert (code, out) == (2, "")
    assert err.endswith("battery wait: error: %s\n" % why)
    assert mac.looks() == 0


def test_wait_on_a_mac_with_no_battery_refuses_since_it_could_never_return(mac):
    mac.says(HEAD_MAINS)
    assert mac.run("wait", "--below", "30") == (4, "", (
        "battery: this Mac has no battery, so `wait` could never return. `battery status` says "
        "what it runs on.\n"))
    assert mac.sleeps == []


def test_wait_stops_at_a_later_look_it_cannot_read_and_says_so(mac):
    mac.says(on_battery(80), look=1)
    mac.says(on_battery(79), look=2)
    mac.says("Now drawing from 'Somewhere Else'\n")
    code, out, err = mac.run("wait", "--below", "30")
    assert (code, out) == (4, "")
    assert err == (NOT_UNDERSTOOD % "    Now drawing from 'Somewhere Else'"
                   + "battery: stopped waiting at look 3; start it again once the battery can be "
                     "read.\n")
    assert mac.looks() == 3


def test_wait_stops_when_pmset_goes_quiet(mac):
    mac.says(on_battery(80), look=1)
    code, out, err = mac.run("wait", "--below", "30")
    assert (code, out) == (4, "") and mac.looks() == 2
    assert err.endswith("battery: stopped waiting at look 2; start it again once the battery can "
                        "be read.\n")


def test_wait_at_its_first_look_does_not_speak_of_stopping(mac):
    mac.says("gibberish\n")
    code, out, err = mac.run("wait", "--below", "30")
    assert (code, out, err) == (4, "", NOT_UNDERSTOOD % "    gibberish")


# what it never does

def test_no_verb_writes_changes_or_leaves_anything(mac):
    before = mac.files()
    mac.says(on_battery(20))
    for argv in (["status"], ["status", "--json"], ["wait", "--below", "30"],
                 ["wait", "--below", "10", "--timeout", "120"]):
        mac.run(*argv)
    mac.says("gibberish\n")
    mac.run("status")
    mac.run("wait", "--below", "30")
    assert mac.files() == before


# help and usage

def test_help_names_both_verbs_and_that_it_only_reads(mac):
    code, out, err = mac.run("--help")
    assert (code, err) == (0, "")
    assert "status" in out and "wait" in out and "only reads" in out
    code, out, err = mac.run("wait", "--help")
    assert (code, err) == (0, "")
    for word in ("--below", "--timeout", "--every", "2700", "exit 5"):
        assert word in out
    code, out, err = mac.run("status", "--help")
    assert (code, err) == (0, "") and "--json" in out
    assert mac.looks() == 0


def test_no_verb_or_an_unknown_one_is_a_usage_error(mac):
    for argv in ([], ["charge"], ["status", "--below", "30"], ["wait", "--below", "30", "--json"]):
        code, out, err = mac.run(*argv)
        assert (code, out) == (2, "") and err.startswith("usage: battery")
    assert mac.looks() == 0


# the program itself

def program(mac, *argv):
    env = dict(os.environ, PATH="%s:/usr/bin:/bin" % mac.bin, PMSTUB_DIR=str(mac.stub))
    done = subprocess.run([sys.executable, str(COMMAND)] + list(argv), capture_output=True,
                          text=True, cwd=str(mac.work), env=env, check=False)
    return done.returncode, done.stdout, done.stderr


def test_the_program_prints_its_help(mac):
    code, out, err = program(mac, "--help")
    assert (code, err) == (0, "") and out.startswith("usage: battery")


@pytest.mark.skipif(sys.platform != "darwin", reason="the program itself runs only on a Mac")
def test_runs_as_a_program_on_a_mac(mac):
    mac.says(on_battery(22, "(no estimate)"))
    line = "Battery 22%, on battery, not charging, no estimate of the time left yet.\n"
    assert program(mac, "status") == (0, line, "")
    assert program(mac, "wait", "--below", "30") == (0, line, "")
    code, out, err = program(mac, "wait", "--below", "10", "--timeout", "0.05")
    assert (code, out) == (5, "") and "in 0.05 seconds" in err


@pytest.mark.skipif(sys.platform == "darwin", reason="what a machine that is not a Mac is told")
def test_the_program_refuses_on_a_machine_that_is_not_a_mac(mac):
    code, out, err = program(mac, "status")
    assert (code, out) == (4, "") and "for a session on the Mac" in err


# Request 70 ("Settled" 96): macOS's Battery Warning line, and lines battery does not know after the
# battery's own line.

WARNING = "\tBattery Warning: Early\n"
PASSED_OVER = "battery: pmset printed a line battery does not know, passed over: %s\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_status_with_the_warning_says_it_and_exits_0(mac):
    mac.says(on_battery(9, "0:45 remaining") + WARNING)
    assert mac.run("status") == (0, ("Battery 9%, on battery, not charging, about 45 min left "
                                     "(macOS's estimate); macOS's battery warning: Early.\n"), "")
    code, out, err = mac.run("status", "--json")
    assert (code, err) == (0, "")
    assert json.loads(out) == {"battery": True, "percent": 9, "power": "battery",
                               "charging": False, "minutes_left": 45, "warning": "Early"}


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_status_with_a_final_warning(mac):
    mac.says(on_battery(3, "0:08 remaining") + "\tBattery Warning: Final\n")
    code, out, err = mac.run("status")
    assert (code, err) == (0, "") and out.endswith("; macOS's battery warning: Final.\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_status_with_a_line_it_does_not_know_reads_the_figure_and_names_the_line_once(mac):
    mac.says(on_battery(73, "4:41 remaining") + "\tSomething new (id=4242424)\n")
    code, out, err = mac.run("status")
    assert code == 0
    assert out == ("Battery 73%, on battery, not charging, about 4 h 41 min left (macOS's "
                   "estimate).\n")
    assert err == PASSED_OVER % "Something new (id=…)"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_wait_returns_at_9_with_the_warning_after_11(mac):
    mac.says(on_battery(11, "1:00 remaining"), look=1)
    mac.says(on_battery(9, "0:45 remaining") + WARNING)
    code, out, err = mac.run("wait", "--below", "10")
    assert (code, err) == (0, "")
    assert out == ("Battery 9%, on battery, not charging, about 45 min left (macOS's estimate); "
                   "macOS's battery warning: Early.\n")
    assert mac.looks() == 2


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_warning_alone_does_not_make_wait_return(mac):
    mac.says(on_battery(11, "1:00 remaining") + WARNING)
    code, out, err = mac.run("wait", "--below", "10", "--timeout", "90")
    assert (code, out) == (5, "") and err.startswith("battery: nothing to report")
    assert mac.looks() == 3


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_wait_names_a_line_it_does_not_know_once_however_many_looks_see_it(mac):
    odd = "\tSomething new\n"
    mac.says(on_battery(50) + odd, look=1)
    mac.says(on_battery(40) + odd, look=2)
    mac.says(on_battery(9) + "\tSomething else\n" + odd)
    code, out, err = mac.run("wait", "--below", "10")
    assert code == 0 and out.startswith("Battery 9%, on battery")
    assert err == PASSED_OVER % "Something new" + PASSED_OVER % "Something else"
    assert mac.looks() == 3
