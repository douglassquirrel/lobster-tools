"""running.py (gardener's Request 67): a program run, and at a stop given its time. Real programs, at a real terminal (terminal.py), so that
the system decides who hears what; their times are short."""
import os
import pathlib
import signal
import subprocess
import sys
import textwrap
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FOUR = [signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT]

# A program that notes each signal it hears and, after the first TERM, clears up for a while.
PROGRAM = '''
import os, signal, sys, time
def note(word):
    with open(sys.argv[1], "a") as log:
        log.write(word + "\\n")
def heard(number, frame):
    note(signal.Signals(number).name)
    if number == signal.SIGTERM:
        asked.append(number)
asked = []
for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
    signal.signal(number, heard)
note("ready")
until = time.monotonic() + 8
while not asked and time.monotonic() < until:
    time.sleep(0.01)
until = time.monotonic() + 0.15
while time.monotonic() < until:
    time.sleep(0.01)
print("a line after the stop", flush=True)
note("cleared")
sys.exit(7)
'''

# A command that runs it, and is stopped: each stop raises, as in the claws' commands.
COMMAND = '''
import signal, sys
sys.path.insert(0, %r)
from lobstertools import running
def note(word):
    with open(sys.argv[2], "a") as log:
        log.write(word + "\\n")
def raises(number, frame):
    raise KeyboardInterrupt(signal.Signals(number).name)
for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    signal.signal(number, raises)
def told(ended):
    note("told %%s %%s" %% (ended.how, ended.code))
    running.say(ended)
#MORE#
try:
    running.run([sys.executable, sys.argv[1], sys.argv[2]], time=4, told=told)
except KeyboardInterrupt as stop:
    note("the command has " + str(stop))
    sys.exit(130)
''' % ROOT

# The same, and a second program that clears up after it.
CLEARS = '''
CLEARING = "echo it begins >> $0; sleep 0.25; echo gone; echo all is removed >> $0"
def told(ended):
    note("told %s %s" % (ended.how, ended.code))
    done = running.clear_up(["/bin/sh", "-c", CLEARING, sys.argv[2]], limit=4)
    note("clearing up: " + done.how)
'''


@pytest.fixture
def scene(tmp_path):
    return Scene(tmp_path)


class Scene:
    def __init__(self, folder):
        self.folder, self.log = folder, folder / "log"
        (folder / "program.py").write_text(PROGRAM)

    def start(self, more=""):
        from lobstertools import terminal
        (self.folder / "command.py").write_text(COMMAND.replace("#MORE#", more))
        self.window = terminal.Terminal([sys.executable, str(self.folder / "command.py"), str(self.folder / "program.py"), str(self.log)])
        self.until("ready")

    def lines(self):
        return self.log.read_text().split("\n")[:-1] if self.log.exists() else []

    def until(self, line, seconds=6):
        end = time.monotonic() + seconds
        while line not in self.lines():
            assert time.monotonic() < end, "%r never came: %s" % (line, self.lines())
            time.sleep(0.01)


WAYS = {"Ctrl-C": ("ctrl_c", "SIGINT"), "TERM to the command alone": ("term", "SIGTERM"), "the window closed": ("close", "SIGHUP")}


@pytest.mark.parametrize("way", WAYS)
def test_whichever_stop_the_program_is_asked_once_and_clears_up_and_the_command_has_its_stop(scene, way):
    do, name = WAYS[way]
    scene.start()
    getattr(scene.window, do)()
    assert scene.window.wait(6) == 130
    assert scene.lines() == ["ready", "SIGTERM", "cleared", "told asked 7", "the command has " + name]


@pytest.mark.parametrize(("first", "second"), [("Ctrl-C", "Ctrl-C"), ("Ctrl-C", "the window closed"), ("TERM to the command alone", "Ctrl-C"),
                                               ("Ctrl-C", "TERM to the command alone")])
def test_a_second_stop_half_way_through_cuts_nothing_short(scene, first, second):
    scene.start()
    getattr(scene.window, WAYS[first][0])()
    scene.until("SIGTERM")
    getattr(scene.window, WAYS[second][0])()
    assert scene.window.wait(6) == 130
    assert scene.lines() == ["ready", "SIGTERM", "cleared", "told asked 7", "the command has " + WAYS[first][1]]


@pytest.mark.parametrize("second", ["TERM to the command alone", "the window closed"])
def test_what_clears_up_after_it_is_not_cut_short_either(scene, second):
    scene.start(CLEARS)
    scene.window.ctrl_c()
    scene.until("it begins")
    getattr(scene.window, WAYS[second][0])()
    assert scene.window.wait(6) == 130
    assert scene.lines()[3:] == ["told asked 7", "it begins", "all is removed", "clearing up: itself", "the command has SIGINT"]


def test_a_ctrl_c_leaves_the_waiting_and_the_clearing_up_goes_on_and_ends(scene):
    """It writes a line after the command has gone, and then does its last step."""
    scene.start(CLEARS)
    scene.window.ctrl_c()
    scene.until("it begins")
    scene.window.ctrl_c()
    assert scene.window.wait(6) == 130
    assert scene.lines()[3:] == ["told asked 7", "it begins", "clearing up: left", "the command has SIGINT"]
    scene.until("all is removed")
    said = scene.window.text()
    assert "goes on without us; what it writes is in " in said
    files = [pathlib.Path(path) for path in said.split("what it writes is in ")[1].split("\n")[0].split(" and ")]
    assert files[0].read_text() == "gone\n"
    for path in files:
        path.unlink()


# In this process

@pytest.fixture
def raising():
    """Each of the four stops raises, as in a command; and they are put back."""
    class Stop(BaseException):
        pass

    def raises(number, frame):
        raise Stop(signal.Signals(number).name)

    before = {number: signal.signal(number, raises) for number in FOUR}
    yield Stop
    for number, handler in before.items():
        signal.signal(number, handler)


def sh(script):
    return ["/bin/sh", "-c", script]


def stop_after(seconds, *numbers):
    timers = [threading.Timer(seconds * (place + 1), os.kill, (os.getpid(), number)) for place, number in enumerate(numbers)]
    for timer in timers:
        timer.start()


def test_a_program_that_ends_gives_its_code_and_both_outputs_whole(tmp_path):
    from lobstertools import running
    big = "i=0; while [ $i -lt 3000 ]; do echo out-$i-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx; echo err-$i >&2; i=$((i+1)); done; pwd; cat; echo $OTTER; exit 5"
    done = running.run(sh(big), data=b"given\n", cwd=str(tmp_path), env={"OTTER": "wet"})
    assert (done.code, done.how, done.more, done.files) == (5, "itself", False, ())
    assert done.out.count(b"\n") == 3003 and done.out.endswith(os.path.realpath(str(tmp_path)).encode() + b"\ngiven\nwet\n")
    assert done.err.count(b"\n") == 3000


def test_a_program_that_is_not_there_is_an_error_as_ever(tmp_path):
    from lobstertools import running
    with pytest.raises(FileNotFoundError):
        running.run([str(tmp_path / "none")])


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("ask", [signal.SIGINT, signal.SIGTERM, None])
def test_after_its_limit_it_is_asked_with_the_signal_named(ask):
    from lobstertools import running
    script = "trap 'echo INT; exit 3' INT; trap 'echo TERM; exit 3' TERM; i=0; while [ $i -lt 25 ]; do sleep 0.01; i=$((i+1)); done; echo end; exit 4"
    done = running.run(sh(script), limit=0.1, ask=ask, time=3)
    assert done.why == "limit"
    assert (done.code, done.how, done.out) == ((4, "itself", b"end\n") if ask is None else (3, "asked", ask.name[3:].encode() + b"\n"))


STUBBORN = "trap 'echo heard' TERM; echo $$; i=0; while [ $i -lt 35 ]; do sleep 0.01; i=$((i+1)); done; echo the last step"


def test_one_that_passes_over_it_is_killed_with_what_is_in_its_group(raising):
    from lobstertools import running
    told = []
    stop_after(0.1, signal.SIGTERM)
    with pytest.raises(raising, match="SIGTERM"):
        running.run(sh("sleep 8 & " + STUBBORN), time=0.1, after=running.KILL, told=told.append)
    (ended,) = told
    assert (ended.how, ended.code, ended.more) == ("killed", -signal.SIGKILL, False) and b"heard" in ended.out
    with pytest.raises(OSError):
        os.killpg(ended.pid, 0)


def test_or_it_is_left_and_named_and_does_its_last_step(raising, capfd):
    from lobstertools import running
    told = []
    stop_after(0.1, signal.SIGHUP)
    with pytest.raises(raising, match="SIGHUP"):
        running.run(sh(STUBBORN), time=0.1, after=running.LEAVE, told=lambda ended: (told.append(ended), running.say(ended)))
    (ended,) = told
    assert (ended.how, ended.code) == ("left", None)
    assert capfd.readouterr().err == ("sh (process %d) was asked to end and goes on without us; what it writes is in %s and %s\n"
                                      % (ended.pid, *ended.files))
    end = time.monotonic() + 5
    while "the last step" not in pathlib.Path(ended.files[0]).read_text():
        assert time.monotonic() < end
        time.sleep(0.02)
    for path in ended.files:
        os.unlink(path)


def test_one_that_ended_by_itself_as_the_stop_came_has_its_own_code_and_nothing_is_said(raising, capfd, monkeypatch):
    from lobstertools import running
    told, look = [], running.stopped
    monkeypatch.setattr(running, "stopped", lambda came: (time.sleep(0.15), look(came))[1] if came else False)     # it ends between the two
    stop_after(0.05, signal.SIGTERM)
    with pytest.raises(raising):
        running.run(sh("sleep 0.1; exit 6"), told=lambda ended: (told.append(ended), running.say(ended)))
    assert [(ended.how, ended.code) for ended in told] == [("itself", 6)] and capfd.readouterr().err == ""


def test_what_it_had_started_and_that_still_runs_is_said(raising, capfd):
    from lobstertools import running
    stop_after(0.05, signal.SIGINT)
    with pytest.raises(raising, match="SIGINT"):
        running.run(sh("trap 'exit 3' TERM; sleep 1 & sleep 0.1; sleep 0.1"))
    said = capfd.readouterr().err
    assert said.startswith("sh has ended, but something it had started still runs in its group (")


def test_with_standard_error_gone_the_clearing_up_is_done_all_the_same(raising, monkeypatch, tmp_path):
    from lobstertools import running

    class Gone:
        def write(self, text):
            raise OSError(5, "Input/output error")
        flush = write

    monkeypatch.setattr(sys, "stderr", Gone())
    stop_after(0.05, signal.SIGHUP)
    with pytest.raises(raising):
        running.run(sh(STUBBORN), time=0.05, told=lambda ended: (running.say(ended), running.clear_up(sh("echo done > %s/done" % tmp_path))))
    assert (tmp_path / "done").read_text() == "done\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_clearing_up_has_a_limit_and_is_left_or_killed(capfd):
    from lobstertools import running
    left = running.clear_up(sh("sleep 0.3; echo done"), limit=0.05)
    killed = running.clear_up(sh("sleep 5"), limit=0.05, after=running.KILL)
    assert (left.how, killed.how, killed.code) == ("left", "killed", -signal.SIGKILL)
    said = capfd.readouterr().err.split("\n")
    assert said[0].startswith("sh (process %d) goes on without us; what it writes is in " % left.pid)
    assert said[1] == ("sh (process %d) had not ended in its time and was killed, with what was in its group: what it was to clear up may still be there"
                       % killed.pid)
    for path in left.files:
        os.unlink(path)


def test_inside_somebodys_own_held_back_the_program_is_asked_and_the_stop_comes_after_the_outer_one(raising):
    from lobstertools import running, whole
    order = []
    stop_after(0.1, signal.SIGTERM)
    with pytest.raises(raising, match="SIGTERM"), whole.held_back():
        done = running.run(sh("trap 'exit 3' TERM; i=0; while [ $i -lt 90 ]; do sleep 0.01; i=$((i+1)); done"), told=lambda ended: order.append("told"))
        order += [done.how, done.code]
    assert order == ["told", "asked", 3]


def test_a_signal_that_is_ignored_on_purpose_is_no_stop_and_the_program_can_still_be_asked_with_it(raising):
    from lobstertools import running
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    stop_after(0.05, signal.SIGINT)
    done = running.run(sh("sleep 0.1; exit 2"))
    assert (done.how, done.code) == ("itself", 2)
    done = running.run([sys.executable, "-c", "import time; time.sleep(5)"], limit=0.3, ask=signal.SIGINT, time=3)
    assert done.how == "asked" and b"KeyboardInterrupt" in done.err
    assert signal.getsignal(signal.SIGINT) == signal.SIG_IGN


def test_a_timer_of_the_callers_does_not_ask_it_to_end_and_is_handed_on(raising):
    from lobstertools import running
    rang = []
    before = signal.signal(signal.SIGALRM, lambda number, frame: rang.append(number))
    signal.setitimer(signal.ITIMER_REAL, 0.05)
    done = running.run(sh("sleep 0.1; exit 2"), told=pytest.fail)
    signal.signal(signal.SIGALRM, before)
    assert (done.how, done.code, rang) == ("itself", 2, [signal.SIGALRM])


def test_a_stop_before_it_is_started_starts_nothing(raising, monkeypatch, tmp_path):
    from lobstertools import running
    told, make = [], running.tempfile.NamedTemporaryFile

    def stopping(*given, **options):
        os.kill(os.getpid(), signal.SIGTERM)
        return make(*given, **options)

    monkeypatch.setattr(running.tempfile, "NamedTemporaryFile", stopping)
    with pytest.raises(raising):
        running.run(sh("echo x > %s/started" % tmp_path), told=told.append)
    assert [ended.how for ended in told] == ["not started"] and not (tmp_path / "started").exists()


def test_from_another_thread_it_is_refused_in_words():
    from lobstertools import running
    said = []

    def work():
        with pytest.raises(RuntimeError) as caught:
            running.run(sh("true"))
        said.append(str(caught.value))

    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    assert said == ["running.run works in the main thread alone: a stop never reaches another, so the program would not hear of it"]


def test_an_older_whole_py_beside_it_is_found_as_it_is_loaded(tmp_path):
    package = tmp_path / "otter"
    package.mkdir()
    (package / "__init__.py").write_text("")
    text = pathlib.Path(ROOT, "lobstertools", "running.py").read_text()
    (package / "running.py").write_text(text)
    (package / "whole.py").write_text("import contextlib\n\n@contextlib.contextmanager\ndef held_back():\n    yield\n")
    done = subprocess.run([sys.executable, "-c", "import otter.running"], cwd=str(tmp_path), capture_output=True, text=True, check=False)
    assert done.returncode == 1 and "ImportError: the whole.py beside running.py is an older one: take both from lobster-tools" in done.stderr


def test_two_levels_the_outer_time_longer_than_the_inner(tmp_path):
    """A program that itself uses run: asked once, it asks its own once, which clears up."""
    from lobstertools import running
    inner = textwrap.dedent('''
        import signal, sys
        sys.path.insert(0, %r)
        from lobstertools import running
        def raises(number, frame):
            raise SystemExit(9)
        signal.signal(signal.SIGTERM, raises)
        running.run(["/bin/sh", "-c", "trap 'sleep 0.1; echo cleared > %s/cleared; exit 3' TERM; i=0; while [ $i -lt 300 ]; do sleep 0.01; i=$((i+1)); done"], time=2)
        ''' % (ROOT, tmp_path))
    done = running.run([sys.executable, "-c", inner], limit=0.4, time=4)
    assert (done.how, done.code) == ("asked", 9) and (tmp_path / "cleared").read_text() == "cleared\n"


# The edges (gardener's fresh reading, 25 December 2026). The program itself stops us, once it is there, so that nothing hangs on the clock.

STOPS_US = "kill -TERM $PPID; "
ENDS_WHEN_ASKED = "trap 'exit 3' TERM; " + STOPS_US + "while :; do sleep 0.01; done"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_clearing_up_that_fails_is_said_with_its_last_line(capfd):
    from lobstertools import running
    done = running.clear_up(sh("echo first >&2; echo 'the server \033[31mis gone' >&2; exit 255"))
    assert done.code == 255 and capfd.readouterr().err == (
        "sh (process %d) ended with 255: what it was to clear up may still be there; its last line: the server ?[31mis gone\n" % done.pid)
    assert running.clear_up(sh("echo words >&2")).code == 0 and capfd.readouterr().err == ""


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_clearing_up_that_cannot_start_is_said_and_raises_nothing(raising, capfd, tmp_path):
    from lobstertools import running
    done = []
    with pytest.raises(raising, match="SIGTERM"):
        running.run(sh(ENDS_WHEN_ASKED), told=lambda ended: done.append(running.clear_up([str(tmp_path / "none"), "rm"])))
    assert [(each.how, each.code, each.pid) for each in done] == [("not started", None, None)]
    said = capfd.readouterr().err
    assert "\nnone was not started (FileNotFoundError: " in said and said.endswith("): what it was to clear up may still be there\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_with_no_room_for_a_file_the_clearing_up_is_done_all_the_same(monkeypatch, tmp_path, capfd):
    from lobstertools import running

    def full(*given, **options):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(running.tempfile, "NamedTemporaryFile", full)
    with pytest.raises(OSError, match="No space left"):
        running.run(sh("echo x > %s/started" % tmp_path))
    assert not (tmp_path / "started").exists()
    done = running.clear_up(sh("echo words; echo done > %s/done" % tmp_path))
    assert (done.how, done.code, done.out) == ("itself", 0, b"") and (tmp_path / "done").read_text() == "done\n"
    left = running.clear_up(sh("sleep 0.2"), limit=0.02)
    assert (left.how, left.files) == ("left", ()) and "what it writes is kept nowhere" in capfd.readouterr().err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_error_in_told_is_said_before_the_stop_covers_it_and_at_a_limit_it_comes_out_itself(raising, capfd):
    from lobstertools import running

    def told(ended):
        raise NameError("no such otter")

    with pytest.raises(raising, match="SIGTERM"):
        running.run(sh(ENDS_WHEN_ASKED), told=told)
    assert capfd.readouterr().err.endswith("): what was to be done after it failed (NameError: no such otter)\n")
    with pytest.raises(NameError):
        running.run(sh("sleep 0.2"), limit=0.02, told=told)
    assert capfd.readouterr().err == ""


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_program_that_cannot_be_started_as_a_stop_comes_is_told_too(raising, monkeypatch):
    from lobstertools import running
    told = []

    def none(*given, **options):
        os.kill(os.getpid(), signal.SIGTERM)
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(running.subprocess, "Popen", none)
    with pytest.raises(raising, match="SIGTERM"):
        running.run(sh("true"), told=told.append)
    assert [(ended.how, ended.pid, ended.why) for ended in told] == [("not started", None, "stop")]
    assert told[0].trouble == "FileNotFoundError: [Errno 2] No such file or directory"


class Refuses(subprocess.Popen):
    """As a program under sudo."""
    def send_signal(self, number):
        raise PermissionError(1, "Operation not permitted")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_program_that_may_not_be_asked_is_waited_for_and_told(raising, monkeypatch):
    from lobstertools import running
    told = []
    monkeypatch.setattr(running.subprocess, "Popen", Refuses)
    with pytest.raises(raising, match="SIGTERM"):
        running.run(sh(STOPS_US + "sleep 0.1; exit 4"), told=told.append)
    assert [(ended.how, ended.asked, ended.code, ended.why, ended.trouble) for ended in told] == [
        ("itself", False, 4, "stop", "it could not be asked to end: Operation not permitted")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_that_may_not_be_killed_is_left_and_named(raising, monkeypatch, capfd):
    from lobstertools import running
    told = []

    def refused(group, number):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(running.os, "killpg", refused)
    with pytest.raises(raising, match="SIGTERM"):
        running.run(sh("trap '' TERM; " + STOPS_US + "sleep 0.5"), time=0.05, after=running.KILL, told=lambda ended: (told.append(ended), running.say(ended)))
    (ended,) = told
    assert (ended.how, ended.code, len(ended.files)) == ("left", None, 2)
    assert capfd.readouterr().err == "sh (process %d) was asked to end and goes on without us; what it writes is in %s and %s (%s)\n" % (
        ended.pid, *ended.files, "it could not be killed: Operation not permitted")
    for path in ended.files:
        os.unlink(path)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_that_ends_just_before_the_kill_has_its_own_code(raising, monkeypatch, tmp_path):
    """A Mac refuses the signal then: only programs that have ended are left in the group."""
    from lobstertools import running
    told = []

    def ended_already(group, number):
        if number == signal.SIGKILL:
            (tmp_path / "go").write_text("")
            time.sleep(0.3)
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(running.os, "killpg", ended_already)
    with pytest.raises(raising, match="SIGTERM"):
        running.run(sh("trap '' TERM; %s while [ ! -e %s/go ]; do sleep 0.01; done; exit 6" % (STOPS_US, tmp_path)), time=0.05, told=told.append)
    assert [(ended.how, ended.code, ended.files) for ended in told] == [("asked", 6, ())]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_that_does_not_end_even_when_killed_is_left_after_a_while(monkeypatch, capfd):
    from lobstertools import running
    monkeypatch.setattr(running.os, "killpg", lambda group, number: None)
    monkeypatch.setattr(running, "AFTER_KILL", 0.05)
    left = running.run(sh("trap '' TERM; sleep 0.6"), limit=0.02, time=0.02)
    assert (left.how, left.why) == ("left", "limit") and "(it was killed, and has not ended)" in capfd.readouterr().err
    for path in left.files:
        os.unlink(path)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize(("system", "error", "more"), [("linux", PermissionError, True), ("darwin", PermissionError, False), ("linux", ProcessLookupError, False)])
def test_a_group_that_may_not_be_looked_at_is_there_on_linux(monkeypatch, system, error, more):
    from lobstertools import running

    def answers(group, number):
        raise error(1, "x")

    monkeypatch.setattr(running.sys, "platform", system)
    monkeypatch.setattr(running.os, "killpg", answers)
    ended = running.run(sh("exit 2"))
    assert (ended.code, ended.more, ended.why) == (2, more, None)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_limit_that_was_reached_is_said_and_told_though_the_program_ended_with_0(capfd):
    from lobstertools import running
    tidy = sh("trap 'exit 0' TERM; while :; do sleep 0.01; done")
    done = running.run(tidy, limit=0.4, time=5)
    assert (done.code, done.how, done.why) == (0, "asked", "limit")
    assert capfd.readouterr().err == "sh (process %d) was over its limit and was asked to end; it ended with 0\n" % done.pid
    told = []
    assert running.run(tidy, limit=0.4, time=5, told=told.append) == told[0] and capfd.readouterr().err == ""
    done = running.run(sh("sleep 0.2; exit 4"), limit=0.02, ask=None, time=5)
    assert capfd.readouterr().err == "sh (process %d) was over its limit; it ended with 4\n" % done.pid


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("wrong", [{"after": "kil"}, {"time": None}, {"time": -1}, {"limit": "5"}, {"told": "say"}, {"ask": "TERM"}])
def test_what_is_given_wrongly_is_refused_before_the_start(tmp_path, wrong):
    from lobstertools import running
    (name, value), = wrong.items()
    with pytest.raises(ValueError, match="^%s is .*, not %r$" % (name, value)):
        running.run(sh("echo x > %s/started" % tmp_path), **wrong)
    assert not (tmp_path / "started").exists()


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_that_is_not_asked_is_left_and_not_killed_unless_that_is_said(raising):
    from lobstertools import running
    told = []
    with pytest.raises(raising, match="SIGTERM"):
        running.run(sh(STOPS_US + "sleep 0.3"), ask=None, time=0.02, told=told.append)
    assert [(ended.how, ended.why, ended.asked) for ended in told] == [("left", "stop", False)]
    for path in told[0].files:
        os.unlink(path)
    assert running.run(sh("sleep 5"), limit=0.02, ask=None, time=0.02, after=running.KILL, told=told.append).how == "killed"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_of_two_names_the_one_that_was_made_is_given(monkeypatch, capfd):
    from lobstertools import running
    link = os.link

    def only_one(one, other):
        if one.endswith(".err"):
            raise OSError(28, "No space left on device")
        link(one, other)

    monkeypatch.setattr(running.os, "link", only_one)
    left = running.clear_up(sh("sleep 0.2"), limit=0.02)
    (path,) = left.files
    assert path.endswith(".out.left") and "what it writes is in %s, and the rest nowhere\n" % path in capfd.readouterr().err
    os.unlink(path)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_its_output_is_read_though_somebody_has_tidied_the_folder(monkeypatch, tmp_path):
    from lobstertools import running
    monkeypatch.setattr(running.tempfile, "tempdir", str(tmp_path))
    done = running.run(sh("echo kept; rm %s/running-*; exit 2" % tmp_path))
    assert (done.code, done.out) == (2, b"kept\n") and list(tmp_path.iterdir()) == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_who_waits_is_told_so_once_the_program_has_been_asked_unless_the_terminal_is_held(raising, capfd, monkeypatch):
    from lobstertools import running
    told = []
    with pytest.raises(raising):
        running.run(sh(ENDS_WHEN_ASKED), time=70, told=told.append)
    assert capfd.readouterr().err == "waiting up to 70 s for sh (process %d) to end\n" % told[0].pid
    monkeypatch.setattr(running.select, "select", lambda *given: ([], [], []))
    with pytest.raises(raising):
        running.run(sh(ENDS_WHEN_ASKED), time=70, told=told.append)
    assert told[1].how == "asked" and capfd.readouterr().err == ""


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_readmes_example_removes_nothing_where_the_program_was_left_and_clears_up_before_it_speaks(capsys):
    import types

    from lobstertools import running
    text = pathlib.Path(ROOT, "README.md").read_text("utf-8").split("**`running.py`** runs a program")[1]
    example = text.split("```python\n")[1].split("\ndone = ")[0]
    done = []
    names = {"sys": sys, "running": types.SimpleNamespace(LEFT=running.LEFT, say=lambda ended: done.append("say"), clear_up=lambda *given, **options: done.append("clear up"))}
    exec(example, names)        # noqa: S102  (our own README's)
    names["then"](types.SimpleNamespace(how=running.KILLED, pid=12))
    assert done == ["clear up", "say"] and capsys.readouterr().err == ""
    names["then"](types.SimpleNamespace(how=running.LEFT, pid=12))
    assert done == ["clear up", "say", "say"]
    said = capsys.readouterr().err
    assert "12" in said and "rm -r jobs/17" in said
