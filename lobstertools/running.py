"""running: a program run, and at a stop given its time.
From lobster-tools (github.com/douglassquirrel/lobster-tools), lobstertools/running.py, 25 December 2026; it needs whole.py of that day beside
it, and nothing else but Python 3.9 or newer, so a project may take the two along, to a server too: keep these lines. Its tests' helper
is terminal.py.

    done = run(argv, limit=600, ask=signal.SIGTERM, time=70, after=LEAVE, told=what_then)       done.code, done.out, done.err, done.how
    clear_up(argv, limit=60)                in WHAT_THEN: what is to be cleared up after a stop, out of reach of the next one

When our command is stopped (Ctrl-C, SIGTERM, a closed window, SIGQUIT) while the program runs, the program is asked to end, ONCE, with the signal
ASK, and given TIME; any other stop meanwhile is only noted. Then it is killed or left, as AFTER says, TOLD hears which, and the stop goes
its way: to the handler that was there before, which raises, as a rule. Another signal with a handler (a timer's) is handed on then too.

Once is certain, since the program has a session of its own: no Ctrl-C, no closed window and no signal to our group reaches it, but what
is sent here alone. The price: it cannot ask anything at the terminal: a password, a passphrase, or ssh's question about a host it does
not know (give ssh -o BatchMode=yes, so that it fails in words); Ctrl-Z does not hold it; and when our command is killed outright (SIGKILL) it runs on.
A program that itself uses run() must be given more TIME than it gives, or it is killed while it still waits for its own.

What it writes goes to files, not to pipes of ours: one that is left goes on writing when our command has ended, and its files are named.
Of what the program had started only what is in its group is known, or killed: not what has a session of its own."""
import collections
import contextlib
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time as clock

from . import whole

STOPS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
KILL, LEAVE = "kill", "leave"           # what is done with a program whose time is over
ITSELF, ASKED, KILLED, LEFT, NOT_STARTED = "itself", "asked", "killed", "left", "not started"       # how it ended
SLOWEST = 0.05      # seconds between two looks at the program

Ended = collections.namedtuple("Ended", "name code out err how asked pid more files")
Ended.__doc__ = """How a program ended: its NAME, exit CODE (None when it was left; -9 when it was killed), what it wrote, OUT and ERR (bytes), HOW, whether it was
ASKED to end, its process number, whether MORE that it had started still runs in its group, and the two FILES that one that was left writes to."""

with whole.held_back() as _came:
    if _came is None:
        raise ImportError("the whole.py beside running.py is an older one: take both from lobster-tools")


def run(argv, limit=None, ask=signal.SIGTERM, time=70, after=KILL, told=None, data=None, cwd=None, env=None):
    """Run ARGV with DATA (bytes) as its input; how it Ended. After LIMIT seconds, or at a stop, it is sent ASK (None: nothing, for one that
    must not be cut, git say) and given TIME seconds more; then AFTER. At a stop TOLD(ended) is called before the stop goes its way: `say`,
    a line on standard error, unless given. What must be cleared up then is started there: no second stop comes between."""
    with _in_the_main_thread() as came:
        ended = _watched(argv, came, limit, ask, time, after, None, data, cwd, env)
        if stopped(came):
            (told or say)(ended)
    return ended


def clear_up(argv, limit=60, after=LEAVE, told=None, data=None, cwd=None, env=None):
    """Run ARGV, which clears up: no stop asks it to end. A Ctrl-C leaves the waiting, not the clearing up, which goes on; so does the end
    of LIMIT, or it is killed then, as AFTER says. TOLD(ended) hears of it in any case: `say` unless given."""
    with _in_the_main_thread() as came:
        ended = _watched(argv, came, limit, None, 0, after, signal.SIGINT, data, cwd, env)
        (told or say)(ended)
    return ended


def say(ended):
    """A line on standard error where there is something to say of ENDED; nobody may be there to read it."""
    name = "%s (process %s)" % (ended.name, ended.pid)
    if ended.how == LEFT:
        line = "%s %sgoes on without us; what it writes is %s" % (
            name, "was asked to end and " if ended.asked else "", "in %s and %s" % ended.files if ended.files else "kept nowhere")
    elif ended.how == KILLED:
        line = "%s had not ended in its time and was killed, with what was in its group" % name
    elif ended.how == NOT_STARTED:
        line = "%s was not started" % ended.name
    elif ended.more:
        line = "%s has ended, but something it had started still runs in its group (%s)" % (ended.name, ended.pid)
    else:
        return
    with contextlib.suppress(OSError, ValueError, AttributeError):       # the window is closed, or there never was one
        sys.stderr.write(line + "\n")
        sys.stderr.flush()


def stopped(came):
    """Whether one of the signals that CAME is a stop."""
    return any(number in STOPS for number in came)


@contextlib.contextmanager
def _in_the_main_thread():
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("running.run works in the main thread alone: a stop never reaches another, so the program would not hear of it")
    with whole.held_back() as came:
        yield came


@contextlib.contextmanager
def _hearable(number):
    """A program inherits a signal that is ignored here (nohup, a job begun with &), and would never hear it."""
    if number is None or signal.getsignal(number) != signal.SIG_IGN:
        yield
        return
    signal.signal(number, lambda *_: None)
    try:
        yield
    finally:
        signal.signal(number, signal.SIG_IGN)


def _watched(argv, came, limit, ask, time, after, leaves, data, cwd, env):
    name = os.path.basename(os.fspath(argv[0]))
    with tempfile.NamedTemporaryFile(prefix="running-", suffix=".out") as out, \
            tempfile.NamedTemporaryFile(prefix="running-", suffix=".err") as err, tempfile.TemporaryFile() as given:
        given.write(data or b"")
        given.seek(0)
        if stopped(came) and leaves is None:        # it came before the program was there
            return Ended(name, None, b"", b"", NOT_STARTED, False, None, False, ())
        with _hearable(ask):
            child = subprocess.Popen(argv, stdin=given, stdout=out, stderr=err, start_new_session=True, cwd=cwd, env=env)
        how, asked = _waited_for(child, came, limit, ask, time, after, leaves)
        more = how == LEFT or _group_goes_on(child.pid)
        texts = []
        for written in (out, err):
            with open(written.name, "rb") as handle:
                texts.append(handle.read())
        return Ended(name, child.returncode, *texts, how, asked, child.pid, more, _kept(out, err) if how == LEFT else ())


def _waited_for(child, came, limit, ask, time, after, leaves):
    """(how CHILD ended, whether it was asked to); LEAVES: the signal at which the waiting is left."""
    end, asked, over, pause = None if limit is None else clock.monotonic() + limit, False, False, 0.002
    while child.poll() is None:
        if leaves in came:
            return LEFT, asked
        late = end is not None and clock.monotonic() >= end
        if over and late:
            if after == LEAVE:
                return LEFT, asked
            os.killpg(child.pid, signal.SIGKILL)        # it has not been waited for, so the number is still its own
            child.wait()
            return KILLED, asked
        if not over and (late or (leaves is None and stopped(came))) and child.poll() is None:
            over, end = True, clock.monotonic() + time
            if ask is not None:
                child.send_signal(ask)          # the program alone: what it had started is its own to tell
                asked = True
            continue
        clock.sleep(pause)
        pause = min(pause * 2, SLOWEST)
    return ASKED if over else ITSELF, asked


def _group_goes_on(group):
    """Whether something still runs in the GROUP of a program that has just ended. What is ending with it is given a moment; while
    something is there the number is nobody else's."""
    for _ in range(10):
        try:
            os.killpg(group, 0)
        except OSError:         # none is there; or, on a Mac (EPERM), only such as have ended
            return False
        clock.sleep(0.02)
    return True


def _kept(*written):
    """A second name for each file, since the first goes with our command."""
    names = []
    for each in written:
        try:
            os.link(each.name, each.name + ".left")
        except OSError:         # a disk without hard links
            return ()
        names.append(each.name + ".left")
    return tuple(names)
