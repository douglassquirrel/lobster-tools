"""stopeach: for tests. Run a function again and again, and stop it at each of its calls to the system in turn.
From lobster-tools (github.com/douglassquirrel/lobster-tools), lobstertools/stopeach.py, 25 December 2026; it needs nothing but
Python 3.9 or newer, so a project may take a copy along: keep these lines.

    def look(ended):                        # what must hold however the run ended
        assert path.read_text() in ("old", "new")
    after_each(run, look, signal.SIGTERM, scene=make_the_files)
    after_each(run, look, OSError(errno.ENOSPC, "No space left on device"), scene=make_the_files)

The calls are found by running, with sys.setprofile, and are not listed by who writes the test: files, folders, programs started, locks,
sockets, signal handlers. A signal comes just after a call has ended, and raises, as in a program whose handler for it does: SIGINT a
KeyboardInterrupt, as Ctrl-C does. A program without one dies of SIGTERM at once, and no `finally` of its runs. An error stands in place of
the call, which is not made; but `close`, and the end of a `with`, are made and then fail, since a real one has let go of the file all the
same, and calls about signals are left alone, which no disk makes fail. RUN must make the same calls each time.
Look at the places returned, whether what matters is among them. Not seen: what a program that was started does, another thread, a class
called itself (io.FileIO(...)), ctypes, and what C code does for itself: print to a file, `for line in handle`, a function of the system's
handed on (functools.partial(os.replace, a, b), map(os.remove, paths)), sqlite3, ssl.
A lock that only the end of the program lets go of is still held in the next run: the test's own process goes on."""
import signal
import sys

MODULES = ("posix", "_posixsubprocess", "fcntl", "_signal", "_socket")
RECKON = frozenset(("fspath", "fsencode", "getpid", "getppid", "getuid", "getcwd", "urandom", "cpu_count", "WIFSTOPPED", "WIFSIGNALED",
                    "WIFEXITED", "WEXITSTATUS", "WTERMSIG", "WSTOPSIG", "waitstatus_to_exitcode", "getsignal"))
FILES = ("FileIO", "BufferedReader", "BufferedWriter", "BufferedRandom", "TextIOWrapper", "socket", "mmap")
LETS_GO = ("close", "__exit__")


class Stopped(BaseException):
    """What the signal raises in the function."""


class Interrupted(Stopped, KeyboardInterrupt):
    """The same for SIGINT, so that the function's `except KeyboardInterrupt` is tried too."""


def place_of(call):
    """The name of CALL, a built-in function, as "posix.rename"; None when it does not reach the system."""
    name, module, owner = call.__name__, call.__module__, type(getattr(call, "__self__", None)).__name__
    if name in RECKON:
        return None
    if module in MODULES or (module in ("io", "_io") and name == "open"):
        return "%s.%s" % (module, name)
    return "%s.%s" % (owner, name) if owner in FILES else None


def of_an_earlier_run(frame):
    """Whether the call made in FRAME is subprocess looking after a program that an earlier, stopped run has left."""
    outer = frame.f_back
    return (frame.f_code.co_name == "_internal_poll" and frame.f_globals.get("__name__") == "subprocess"
            and outer is not None and outer.f_code.co_name in ("_cleanup", "__del__"))


def one_run(run, stop, number):
    """Run RUN, with STOP at its call to the system with NUMBER (0: none): (the calls made, how it ended, whether STOP was given)."""
    calls, running, given = [], [], []       # RUNNING: the numbers of the calls that have not ended yet, one inside another

    def handler(signum, frame):
        raise (Interrupted if signum == signal.SIGINT else Stopped)(signum)

    def told(frame, event, call):
        if not event.startswith("c_"):
            return
        place = place_of(call)
        if place is None or (place.startswith("_signal.") and isinstance(stop, BaseException)) or of_an_earlier_run(frame):
            return
        in_place = isinstance(stop, BaseException) and call.__name__ not in LETS_GO
        if event == "c_call":
            calls.append(place)
            if len(calls) == number and in_place:
                given.append(True)
                raise stop
            running.append(len(calls))
        elif running and running.pop() == number:
            given.append(True)
            if isinstance(stop, BaseException):
                raise stop
            signal.raise_signal(stop)

    before = None if isinstance(stop, BaseException) else signal.signal(stop, handler)
    profiler = sys.getprofile()
    ended = None
    try:
        sys.setprofile(told)
        try:
            run()
        finally:
            sys.setprofile(profiler)
    except BaseException as error:
        if number == 0 or (isinstance(error, KeyboardInterrupt) and error is not stop and not isinstance(error, Stopped)):
            raise       # a real Ctrl-C, of who runs the tests
        ended = error
    finally:
        if before is not None:
            signal.signal(stop, before)
    return calls, ended, bool(given)


def let_go(error):
    """What ERROR and those before it hold of the run they came from: its frames, and with them its open files and locks."""
    while error is not None:
        before = error.__cause__ or error.__context__
        error.__traceback__ = error.__cause__ = error.__context__ = None
        error = before


def looked(look, ended, where):
    """LOOK(ENDED); what it raises, a pytest.fail too, comes as an AssertionError that says WHERE."""
    try:
        look(ended)
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as error:
        raise AssertionError("%s: %s" % (where, error if isinstance(error, AssertionError) else "%s: %s" % (
            type(error).__name__, error))) from error


def after_each(run, look, stop, scene=lambda: None, most=1000):
    """Run RUN with no stop, and then with STOP, a signal's number or an error, at its first call to the system, its second, and so on
    until it ends without one. SCENE is called before each run, to make what RUN works on; LOOK(ended) after each: ENDED is what the run
    raised, or None. The places stopped at, in order. What LOOK raises comes as an AssertionError that says at which; so does a run that
    was not stopped and yet made other calls than the first, or failed: the end would only seem to be reached; and one in which no call was
    seen at all."""
    scene()
    first, ended, _ = one_run(run, stop, 0)
    looked(look, ended, "the first run, which nothing stopped")
    if not first:
        raise AssertionError("nothing was stopped: no call to the system was seen in the run")
    places = []
    while True:
        number = len(places) + 1
        if number > most:
            raise AssertionError("more than %d calls to the system: is there an end to it?" % most)
        scene()
        calls, ended, given = one_run(run, stop, number)
        if len(calls) < number:
            if ended is not None:
                raise AssertionError("the run after the stop at %s, call %d, was not stopped and failed: %s: %s" % (
                    places[-1] if places else "nothing", len(places), type(ended).__name__, ended))
            if calls != first or calls != places:
                raise AssertionError("the runs do not make the same calls, so not each was stopped at: %s, then %s, stopped at %s"
                                     % (first, calls, places))
            return places
        if not given:
            raise AssertionError("call %d, %s, was reached and the stop never given" % (number, calls[number - 1]))
        places.append(calls[number - 1])
        looked(look, ended, "stopped at %s, call %d of the run (%s)" % (
            places[-1], number, "it ended" if ended is None else "%s: %s" % (type(ended).__name__, ended)))
        let_go(ended)
        let_go(stop if isinstance(stop, BaseException) else None)
