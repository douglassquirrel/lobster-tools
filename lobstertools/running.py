"""running: a program run, and at a stop given its time.
From lobster-tools (github.com/douglassquirrel/lobster-tools), lobstertools/running.py, 25 December 2026; it needs whole.py of that day beside
it, and nothing else but Python 3.9 or newer, so a project may take the two along, to a server too: keep these lines. Its tests' helper
is terminal.py.

    done = run(argv, limit=600, ask=signal.SIGTERM, time=70, after=LEAVE, told=what_then)       done.why, done.code, done.out, done.err, done.how
    clear_up(argv, limit=60)                in WHAT_THEN: what is to be cleared up after a stop, out of reach of the next one

When our command is stopped (Ctrl-C, SIGTERM, a closed window, SIGQUIT) while the program runs, or LIMIT is over, the program is asked to end,
ONCE, with the signal ASK, and given TIME; any other stop meanwhile is only noted. Then it is killed or left, as AFTER says, and TOLD hears which.
After a stop, that goes its way then: to the handler that was there before, which raises, as a rule. After a limit, run gives back how the program
ended: look at WHY before CODE, since a program that ends tidily when asked may end with 0. Another signal with a handler (a timer's) is handed on then too.

ONE THAT WAS LEFT, OR LEFT SOMETHING, MAY STILL BE WRITING (MORE is True for both): do not clear up under it, but name what is to be removed when
nothing of its group runs any more.
TOLD hears of a stop that comes while this run waits, and of no other: not of one between two runs, nor, inside somebody's own held_back, of one
from before. So what must be cleared up belongs in the caller's own `except` or `finally` as well.

Once is certain, since the program has a session of its own: no Ctrl-C, no closed window and no signal to our group reaches it, but what
is sent here alone. The price: it cannot ask anything at the terminal: a password, a passphrase, or ssh's question about a host it does
not know (give ssh -o BatchMode=yes, so that it fails in words); Ctrl-Z does not hold it; and when our command is killed outright (SIGKILL) it runs on.
A program that itself uses run() must be given more TIME than it gives, or it is killed while it still waits for its own.

What it writes goes to files, not to pipes of ours: one that is left goes on writing when our command has ended. They lie in the folder for temporary
files, for this account alone to read: set tempfile.tempdir or TMPDIR where that may not be. They are removed at the end, but for those of a program that was
left, which are named and are the caller's to remove, and all when our command is killed outright.
Of what the program had started only what is in its group is known, or killed: not what has a session of its own."""
import collections
import contextlib
import os
import select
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
STOP, LIMIT = "stop", "limit"           # why it was to end
SLOWEST = 0.05      # seconds between two looks at the program
AFTER_KILL = 5      # seconds: one that is stuck in the system, on a dead disk, does not end even then

Ended = collections.namedtuple("Ended", "name code out err how why asked pid more files trouble")
Ended.__doc__ = """How a program ended: its NAME, exit CODE (None when it was left; -9 when it was killed), what it wrote, OUT and ERR (bytes), HOW; WHY it was
to end before its time (None: it was not; STOP; LIMIT); whether it was ASKED to; its process number, whether MORE that it had started still runs in its
group, the FILES that one that was left writes to, and in words what TROUBLE there was in starting, asking, killing or reading it."""

with whole.held_back() as _came:
    if _came is None:
        raise ImportError("the whole.py beside running.py is an older one: take both from lobster-tools")


def run(argv, limit=None, ask=signal.SIGTERM, time=70, after=None, told=None, data=None, cwd=None, env=None):
    """Run ARGV with DATA (bytes) as its input; how it Ended. After LIMIT seconds, or at a stop, it is sent ASK (None: nothing, for one that
    must not be cut, git say) and given TIME seconds more; then AFTER: KILL unless given, or LEAVE for one that is not asked. TOLD(ended) is called at
    both, before the stop goes its way: `say`, a line on standard error, unless given. What must be cleared up then is started there: no second stop comes between."""
    if after is None:
        after = LEAVE if ask is None else KILL
    _check(limit, ask, time, after, told)
    with _in_the_main_thread() as came:
        ended = _watched(argv, came, limit, ask, time, after, None, data, cwd, env)
        if ended.why is None and stopped(came):
            ended = ended._replace(why=STOP)
        if ended.why:
            try:
                (told or say)(ended)
            except BaseException as error:
                if stopped(came):       # which goes its way now, and would cover the error
                    _write("%s: what was to be done after it failed (%s)" % (_who(ended), _named(error)))
                raise
    return ended


def clear_up(argv, limit=60, after=LEAVE, told=None, data=None, cwd=None, env=None):
    """Run ARGV, which clears up: no stop asks it to end. A Ctrl-C leaves the waiting, not the clearing up, which goes on; so does the end
    of LIMIT, or it is killed then, as AFTER says. One from before it began (somebody impatient with the program) is only noted. TOLD(ended) hears of it
    in any case, also when it could not be started, which raises nothing: `say_cleared` unless given."""
    _check(limit, None, 0, after, told)
    with _in_the_main_thread() as came:
        ended = _watched(argv, came, limit, None, 0, after, signal.SIGINT, data, cwd, env)
        (told or say_cleared)(ended)
    return ended


def say(ended):
    """A line on standard error where there is something to say of ENDED; nobody may be there to read it."""
    _write(_in_words(ended))


def say_cleared(ended):
    """The same of what was to clear up: also when it ended with another code than 0."""
    line = _in_words(ended)
    if ended.how != LEFT and ended.code != 0:
        line = "%s: what it was to clear up may still be there" % (line or "%s ended with %s" % (_who(ended), ended.code))
        last = ended.err.decode("utf-8", "replace").strip().split("\n")[-1]
        if last:
            line += "; its last line: " + "".join(letter if letter.isprintable() else "?" for letter in last[:300])
    _write(line)


def stopped(came):
    """Whether one of the signals that CAME is a stop."""
    return any(number in STOPS for number in came)


# What is said

def _who(ended):
    return ended.name if ended.pid is None else "%s (process %s)" % (ended.name, ended.pid)


def _named(error):
    return "%s: %s" % (type(error).__name__, error)


def _in_words(ended):
    """What there is to say of ENDED, or nothing."""
    if ended.how == LEFT:
        where = {0: "kept nowhere", 1: "in %s, and the rest nowhere", 2: "in %s and %s"}[len(ended.files)] % ended.files
        line = "%s %sgoes on without us; what it writes is %s" % (_who(ended), "was asked to end and " if ended.asked else "", where)
    elif ended.how == KILLED:
        line = "%s had not ended in its time and was killed, with what was in its group" % _who(ended)
    elif ended.how == NOT_STARTED:
        line = "%s was not started" % _who(ended)
    elif ended.why == LIMIT:
        line = "%s was over its limit%s; it ended with %s%s" % (_who(ended), " and was asked to end" if ended.asked else "", ended.code,
                                                                ", but something it had started still runs in its group" if ended.more else "")
    elif ended.more:
        line = "%s has ended, but something it had started still runs in its group (%s)" % (ended.name, ended.pid)
    elif ended.trouble:
        line = "%s ended with %s" % (_who(ended), ended.code)
    else:
        return ""
    return line + (" (%s)" % ended.trouble if ended.trouble else "")


def _write(line, at_once=False):
    """LINE on standard error, if any. AT_ONCE: not if the terminal is held (Ctrl-S) and would hold us up. Past Python's buffer: what a closed
    window has not taken would stay there, and make the command's exit code 120."""
    if not line:
        return
    with contextlib.suppress(OSError, ValueError, AttributeError):       # the window is closed, or there never was one
        try:
            number = sys.stderr.fileno()
        except (OSError, ValueError, AttributeError):       # no file, but somebody's own
            sys.stderr.write(line + "\n")
            return
        if not at_once or select.select([], [number], [], 0)[1]:
            sys.stderr.flush()
            os.write(number, (line + "\n").encode("utf-8", "backslashreplace"))


# What is done

def _check(limit, ask, time, after, told):
    """What is wrong in what was given is found now, not at the stop."""
    def seconds(value):
        return isinstance(value, (int, float)) and value >= 0

    for name, value, right, words in (
            ("limit", limit, limit is None or seconds(limit), "a number of seconds or None"),
            ("ask", ask, ask is None or ask in signal.valid_signals(), "a signal or None"),
            ("time", time, seconds(time), "a number of seconds"),
            ("after", after, after in (KILL, LEAVE), "running.KILL or running.LEAVE"),
            ("told", told, told is None or callable(told), "a function or None")):
        if not right:
            raise ValueError("%s is %s, not %r" % (name, words, value))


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


@contextlib.contextmanager
def _files(data, needed):
    """What the program reads (None: nothing), and the two files it writes to. Not NEEDED: where none can be made, on a full disk, what it
    writes is lost, since what clears up must run all the same."""
    made, given = [], None
    try:
        if data:
            given = tempfile.TemporaryFile()        # noqa: SIM115  (all are closed below)
            made.append(given)
            given.write(data)
            given.seek(0)
        for suffix in (".out", ".err"):
            try:
                made.append(tempfile.NamedTemporaryFile(prefix="running-", suffix=suffix))      # noqa: SIM115
            except OSError:
                if needed:
                    raise
                made.append(open(os.devnull, "wb"))     # noqa: SIM115
        yield given, made[-2], made[-1]
    finally:
        for each in made:
            with contextlib.suppress(FileNotFoundError):        # somebody has tidied the folder
                each.close()


def _watched(argv, came, limit, ask, time, after, leaves, data, cwd, env):
    """How ARGV Ended. LEAVES: the signal at which the waiting is left, for what clears up; None for a program that a stop asks to end.
    An error is raised only while nobody waits for word of the program: at a stop it would be covered."""
    ended = Ended(os.path.basename(os.fspath(argv[0])), None, b"", b"", NOT_STARTED, None, False, None, False, (), "")
    child = None
    try:
        with _files(data, needed=leaves is None) as (given, out, err):
            if stopped(came) and leaves is None:        # it came before the program was there
                return ended
            with _hearable(ask):
                child = subprocess.Popen(argv, stdin=given or subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True, cwd=cwd, env=env)
            ended = ended._replace(pid=child.pid, how=LEFT, more=True)      # until it is seen to end
            ended = _waited_for(child, ended, came, limit, ask, time, after, leaves)
            if ended.how == LEFT:
                ended = ended._replace(files=_kept(out, err))
            else:
                ended = ended._replace(code=child.returncode, more=_group_goes_on(child.pid))
            return ended._replace(out=_text(out), err=_text(err))
    except Exception as error:
        if leaves is None and not stopped(came):
            raise
        return ended._replace(trouble=_both(ended.trouble, _named(error)))


def _waited_for(child, ended, came, limit, ask, time, after, leaves):
    """ENDED, with how CHILD ended, why it was to, and whether it was asked."""
    end, over, pause = None if limit is None else clock.monotonic() + limit, False, 0.002
    while child.poll() is None:
        if leaves in came:
            return ended._replace(why=STOP)
        late = end is not None and clock.monotonic() >= end
        if over and late:
            return ended if after == LEAVE else _kill(child, ended)
        if not over and (late or (leaves is None and stopped(came))) and child.poll() is None:
            over, end = True, clock.monotonic() + time
            ended = _ask(child, ended._replace(why=LIMIT if late else STOP), ask, time)
            continue
        clock.sleep(pause)
        pause = min(pause * 2, SLOWEST)
    return ended._replace(how=ASKED if ended.asked else ITSELF)


def _ask(child, ended, ask, time):
    """ENDED, CHILD having been sent ASK: the program alone, since what it had started is its own to tell. First that, then a word to who waits."""
    if ask is not None:
        try:
            child.send_signal(ask)
            ended = ended._replace(asked=True)
        except OSError as error:        # it runs as somebody else (sudo)
            ended = ended._replace(trouble="it could not be asked to end: %s" % error.strerror)
    if ended.why == STOP and time >= 1:
        _write("waiting up to %g s for %s to end" % (time, _who(ended)), at_once=True)
    return ended


def _kill(child, ended):
    """ENDED, CHILD having been killed with its group; it has not been waited for, so the number is still its own."""
    wait, trouble = AFTER_KILL, "it was killed, and has not ended"
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except OSError as error:        # it runs as somebody else; or, on a Mac, it has ended just now
        wait, trouble = 0.2, "it could not be killed: %s" % error.strerror
    end = clock.monotonic() + wait
    while child.poll() is None:
        if clock.monotonic() >= end:
            return ended._replace(trouble=_both(ended.trouble, trouble))
        clock.sleep(0.005)
    if child.returncode == -signal.SIGKILL:
        return ended._replace(how=KILLED)
    return ended._replace(how=ASKED if ended.asked else ITSELF)


def _group_goes_on(group):
    """Whether something still runs in the GROUP of a program that has just ended. What is ending with it is given a moment; while
    something is there the number is nobody else's."""
    for _ in range(10):
        try:
            os.killpg(group, 0)
        except PermissionError:
            if sys.platform == "darwin":        # only such as have ended are there; elsewhere: somebody else's
                return False
        except OSError:         # none is there
            return False
        clock.sleep(0.02)
    return True


def _text(written):
    """All that is in the file by now; the program's own place in it is not moved."""
    size, parts, place = os.fstat(written.fileno()).st_size, [], 0
    while place < size:
        part = os.pread(written.fileno(), min(size - place, 1 << 24), place)
        if not part:        # it was cut shorter meanwhile
            break
        parts.append(part)
        place += len(part)
    return b"".join(parts)


def _kept(*written):
    """A second name for each file, since the first goes with our command; those that could be given."""
    names = []
    for each in written:
        with contextlib.suppress(OSError):         # a disk without hard links
            if each.name != os.devnull:
                os.link(each.name, each.name + ".left")
                names.append(each.name + ".left")
    return tuple(names)


def _both(one, other):
    return "; ".join(words for words in (one, other) if words)
