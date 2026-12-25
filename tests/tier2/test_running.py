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
until = time.monotonic() + 0.4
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
%s
try:
    running.run([sys.executable, sys.argv[1], sys.argv[2]], time=4, told=told)
except KeyboardInterrupt as stop:
    note("the command has " + str(stop))
    sys.exit(130)
''' % (ROOT, "%s")

# The same, and a second program that clears up after it.
CLEARS = '''
CLEARING = "import sys, time; time.sleep(0.4); print('gone', flush=True); open(sys.argv[1], 'a').write('all is removed\\\\n')"
def told(ended):
    note("told %s %s" % (ended.how, ended.code))
    done = running.clear_up([sys.executable, "-c", CLEARING, sys.argv[2]], limit=4)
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
        (self.folder / "command.py").write_text(COMMAND % more)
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


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("way", WAYS)
def test_whichever_stop_the_program_is_asked_once_and_clears_up_and_the_command_has_its_stop(scene, way):
    do, name = WAYS[way]
    scene.start()
    getattr(scene.window, do)()
    assert scene.window.wait(6) == 130
    assert scene.lines() == ["ready", "SIGTERM", "cleared", "told asked 7", "the command has " + name]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("second", WAYS)
@pytest.mark.parametrize("first", ["Ctrl-C", "TERM to the command alone"])
def test_a_second_stop_half_way_through_cuts_nothing_short(scene, first, second):
    scene.start()
    getattr(scene.window, WAYS[first][0])()
    scene.until("SIGTERM")
    getattr(scene.window, WAYS[second][0])()
    assert scene.window.wait(6) == 130
    assert scene.lines() == ["ready", "SIGTERM", "cleared", "told asked 7", "the command has " + WAYS[first][1]]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("second", ["TERM to the command alone", "the window closed"])
def test_what_clears_up_after_it_is_not_cut_short_either(scene, second):
    scene.start(CLEARS)
    scene.window.ctrl_c()
    scene.until("told asked 7")
    getattr(scene.window, WAYS[second][0])()
    assert scene.window.wait(6) == 130
    assert scene.lines()[3:] == ["told asked 7", "all is removed", "clearing up: itself", "the command has SIGINT"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_ctrl_c_leaves_the_waiting_and_the_clearing_up_goes_on_and_ends(scene):
    """It writes a line after the command has gone, and then does its last step."""
    scene.start(CLEARS)
    scene.window.ctrl_c()
    scene.until("told asked 7")
    scene.window.ctrl_c()
    assert scene.window.wait(6) == 130
    assert scene.lines()[3:] == ["told asked 7", "clearing up: left", "the command has SIGINT"]
    scene.until("all is removed")
    said = scene.window.text()
    assert "goes on without us; what it writes is in " in said
    assert pathlib.Path(said.split("what it writes is in ")[1].split(" and ")[0]).read_text() == "gone\n"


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


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_program_that_ends_gives_its_code_and_both_outputs_whole(tmp_path):
    from lobstertools import running
    big = "i=0; while [ $i -lt 3000 ]; do echo out-$i-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx; echo err-$i >&2; i=$((i+1)); done; pwd; cat; echo $OTTER; exit 5"
    done = running.run(sh(big), data=b"given\n", cwd=str(tmp_path), env={"OTTER": "wet"})
    assert (done.code, done.how, done.more, done.files) == (5, "itself", False, ())
    assert done.out.count(b"\n") == 3003 and done.out.endswith(os.path.realpath(str(tmp_path)).encode() + b"\ngiven\nwet\n")
    assert done.err.count(b"\n") == 3000


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_program_that_is_not_there_is_an_error_as_ever(tmp_path):
    from lobstertools import running
    with pytest.raises(FileNotFoundError):
        running.run([str(tmp_path / "none")])


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("ask", [signal.SIGINT, signal.SIGTERM, None])
def test_after_its_limit_it_is_asked_with_the_signal_named(ask):
    from lobstertools import running
    script = "trap 'echo INT; exit 3' INT; trap 'echo TERM; exit 3' TERM; i=0; while [ $i -lt 60 ]; do sleep 0.01; i=$((i+1)); done; echo end; exit 4"
    done = running.run(sh(script), limit=0.2, ask=ask, time=3)
    assert (done.code, done.how, done.out) == ((4, "asked", b"end\n") if ask is None else (3, "asked", ask.name[3:].encode() + b"\n"))


STUBBORN = "trap 'echo heard' TERM; echo $$; i=0; while [ $i -lt 80 ]; do sleep 0.01; i=$((i+1)); done; echo the last step"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_that_passes_over_it_is_killed_with_what_is_in_its_group(raising):
    from lobstertools import running
    told = []
    stop_after(0.2, signal.SIGTERM)
    with pytest.raises(raising, match="SIGTERM"):
        running.run(sh("sleep 8 & " + STUBBORN), time=0.2, after=running.KILL, told=told.append)
    (ended,) = told
    assert (ended.how, ended.code, ended.more) == ("killed", -signal.SIGKILL, False) and b"heard" in ended.out
    with pytest.raises(OSError):
        os.killpg(ended.pid, 0)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_or_it_is_left_and_named_and_does_its_last_step(raising, capfd):
    from lobstertools import running
    told = []
    stop_after(0.2, signal.SIGHUP)
    with pytest.raises(raising, match="SIGHUP"):
        running.run(sh(STUBBORN), time=0.2, after=running.LEAVE, told=lambda ended: (told.append(ended), running.say(ended)))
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


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_that_ended_by_itself_as_the_stop_came_has_its_own_code_and_nothing_is_said(raising, capfd, monkeypatch):
    from lobstertools import running
    told, look = [], running.stopped
    monkeypatch.setattr(running, "stopped", lambda came: (time.sleep(0.3), look(came))[1] if came else False)     # it ends between the two
    stop_after(0.1, signal.SIGTERM)
    with pytest.raises(raising):
        running.run(sh("sleep 0.2; exit 6"), told=lambda ended: (told.append(ended), running.say(ended)))
    assert [(ended.how, ended.code) for ended in told] == [("itself", 6)] and capfd.readouterr().err == ""


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_what_it_had_started_and_that_still_runs_is_said(raising, capfd):
    from lobstertools import running
    stop_after(0.2, signal.SIGINT)
    with pytest.raises(raising, match="SIGINT"):
        running.run(sh("trap 'exit 3' TERM; sleep 1 & sleep 0.6; sleep 0.1"))
    said = capfd.readouterr().err
    assert said.startswith("sh has ended, but something it had started still runs in its group (")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_with_standard_error_gone_the_clearing_up_is_done_all_the_same(raising, monkeypatch, tmp_path):
    from lobstertools import running

    class Gone:
        def write(self, text):
            raise OSError(5, "Input/output error")
        flush = write

    monkeypatch.setattr(sys, "stderr", Gone())
    stop_after(0.2, signal.SIGHUP)
    with pytest.raises(raising):
        running.run(sh(STUBBORN), time=0.1, told=lambda ended: (running.say(ended), running.clear_up(sh("echo done > %s/done" % tmp_path))))
    assert (tmp_path / "done").read_text() == "done\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_clearing_up_has_a_limit_and_is_left_or_killed(capfd):
    from lobstertools import running
    left = running.clear_up(sh("sleep 0.6; echo done"), limit=0.1)
    killed = running.clear_up(sh("sleep 5"), limit=0.1, after=running.KILL)
    assert (left.how, killed.how, killed.code) == ("left", "killed", -signal.SIGKILL)
    said = capfd.readouterr().err.split("\n")
    assert said[0].startswith("sh (process %d) goes on without us; what it writes is in " % left.pid)
    assert said[1] == "sh (process %d) had not ended in its time and was killed, with what was in its group" % killed.pid
    for path in left.files:
        os.unlink(path)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_inside_somebodys_own_held_back_the_program_is_asked_and_the_stop_comes_after_the_outer_one(raising):
    from lobstertools import running, whole
    order = []
    stop_after(0.2, signal.SIGTERM)
    with pytest.raises(raising, match="SIGTERM"), whole.held_back():
        done = running.run(sh("trap 'exit 3' TERM; i=0; while [ $i -lt 90 ]; do sleep 0.01; i=$((i+1)); done"), told=lambda ended: order.append("told"))
        order += [done.how, done.code]
    assert order == ["told", "asked", 3]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_signal_that_is_ignored_on_purpose_is_no_stop_and_the_program_can_still_be_asked_with_it(raising):
    from lobstertools import running
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    stop_after(0.1, signal.SIGINT)
    done = running.run(sh("sleep 0.3; exit 2"))
    assert (done.how, done.code) == ("itself", 2)
    done = running.run([sys.executable, "-c", "import time; time.sleep(5)"], limit=0.4, ask=signal.SIGINT, time=3)
    assert done.how == "asked" and b"KeyboardInterrupt" in done.err
    assert signal.getsignal(signal.SIGINT) == signal.SIG_IGN


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_timer_of_the_callers_does_not_ask_it_to_end_and_is_handed_on(raising):
    from lobstertools import running
    rang = []
    before = signal.signal(signal.SIGALRM, lambda number, frame: rang.append(number))
    signal.setitimer(signal.ITIMER_REAL, 0.1)
    done = running.run(sh("sleep 0.3; exit 2"), told=pytest.fail)
    signal.signal(signal.SIGALRM, before)
    assert (done.how, done.code, rang) == ("itself", 2, [signal.SIGALRM])


@pytest.mark.xfail(strict=True, reason="waiting for the code")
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


@pytest.mark.xfail(strict=True, reason="waiting for the code")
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


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_older_whole_py_beside_it_is_found_as_it_is_loaded(tmp_path):
    package = tmp_path / "otter"
    package.mkdir()
    (package / "__init__.py").write_text("")
    text = pathlib.Path(ROOT, "lobstertools", "running.py").read_text()
    (package / "running.py").write_text(text)
    (package / "whole.py").write_text("import contextlib\n\n@contextlib.contextmanager\ndef held_back():\n    yield\n")
    done = subprocess.run([sys.executable, "-c", "import otter.running"], cwd=str(tmp_path), capture_output=True, text=True, check=False)
    assert done.returncode == 1 and "ImportError: the whole.py beside running.py is an older one: take both from lobster-tools" in done.stderr


@pytest.mark.xfail(strict=True, reason="waiting for the code")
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
        running.run(["/bin/sh", "-c", "trap 'sleep 0.2; echo cleared > %s/cleared; exit 3' TERM; i=0; while [ $i -lt 300 ]; do sleep 0.01; i=$((i+1)); done"], time=2)
        ''' % (ROOT, tmp_path))
    done = running.run([sys.executable, "-c", inner], limit=0.6, time=4)
    assert (done.how, done.code) == ("asked", 9) and (tmp_path / "cleared").read_text() == "cleared\n"
