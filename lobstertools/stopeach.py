"""stopeach: for tests. Run a function again and again, and stop it at each of its calls to the system in turn.
From lobster-tools (github.com/douglassquirrel/lobster-tools), lobstertools/stopeach.py, 25 December 2026; it needs nothing but
Python 3.9 or newer, so a project may take a copy along: keep these lines.

    def look(ended):                        # what must hold however the run ended
        assert path.read_text() in ("old", "new")
    after_each(run, look, signal.SIGTERM, scene=make_the_files)
    after_each(run, look, OSError(errno.ENOSPC, "No space left on device"), scene=make_the_files)

The calls are found by running, with sys.setprofile, and are not listed by who writes the test: files, folders, programs started, locks,
signal handlers, in whatever module they are made. A signal comes just after a call has ended; an error stands in place of the call, which
is not made (but for calls about signals, which no disk makes fail). Not seen: a call that a program started makes, one made in another thread, and one that C code makes for itself."""
import signal
import sys

MODULES = ("posix", "_posixsubprocess", "fcntl", "_signal", "_socket")
RECKON = frozenset(("fspath", "fsencode", "getpid", "getppid", "getuid", "getcwd", "urandom", "cpu_count", "WIFSTOPPED", "WIFSIGNALED",
                    "WIFEXITED", "WEXITSTATUS", "WTERMSIG", "WSTOPSIG", "waitstatus_to_exitcode", "getsignal"))
FILES = ("FileIO", "BufferedReader", "BufferedWriter", "BufferedRandom", "TextIOWrapper")


class Stopped(BaseException):
    """What the signal raises in the function."""


def place_of(call):
    """The name of CALL, a built-in function, as "posix.rename"; None when it does not reach the system."""
    name, module, owner = call.__name__, call.__module__, type(getattr(call, "__self__", None)).__name__
    if name in RECKON:
        return None
    if module in MODULES or (module in ("io", "_io") and name == "open"):
        return "%s.%s" % (module, name)
    return "%s.%s" % (owner, name) if owner in FILES else None


def one_run(run, stop, number):
    """Run RUN, with STOP at its call to the system with NUMBER (0: none): (the calls made, how it ended)."""
    calls = []

    def handler(signum, frame):
        raise Stopped(signum)

    def told(frame, event, call):
        if not event.startswith("c_"):
            return
        place = place_of(call)
        if place is None or (place.startswith("_signal.") and isinstance(stop, BaseException)):
            return
        if event == "c_call":
            calls.append(place)
            if len(calls) == number and isinstance(stop, BaseException):
                raise stop
        elif len(calls) == number and not isinstance(stop, BaseException):
            calls.append(None)          # so that it is sent once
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
        if number == 0 or isinstance(error, KeyboardInterrupt):
            raise
        ended = error
    finally:
        if before is not None:
            signal.signal(stop, before)
    return [call for call in calls if call], ended


def after_each(run, look, stop, scene=lambda: None, most=1000):
    """Run RUN with no stop, and then with STOP, a signal's number or an error, at its first call to the system, its second, and so on
    until it ends without one. SCENE is called before each run, to make what RUN works on; LOOK(ended) after each: ENDED is what the run
    raised, or None. The places stopped at, in order. An AssertionError of LOOK's says at which."""
    scene()
    calls, ended = one_run(run, stop, 0)
    look(ended)
    places = []
    while True:
        number = len(places) + 1
        if number > most:
            raise AssertionError("more than %d calls to the system: is there an end to it?" % most)
        scene()
        calls, ended = one_run(run, stop, number)
        if len(calls) < number:
            return places
        places.append(calls[number - 1])
        try:
            look(ended)
        except AssertionError as error:
            raise AssertionError("stopped at %s, call %d of the run (%s): %s" % (
                places[-1], number, "it ended" if ended is None else "%s: %s" % (type(ended).__name__, ended), error)) from error
