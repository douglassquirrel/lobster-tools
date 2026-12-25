"""whole: files written whole, and a stop held back over a few steps.
From lobster-tools (github.com/douglassquirrel/lobster-tools), lobstertools/whole.py, 25 December 2026; it needs nothing but
Python 3.9 or newer, so a project may take a copy along, to a server too: keep these lines. Its tests' helper is stopeach.py.

    write_whole(path, data)                             the old file or the new, never a part
    put_if_free(ready, path)                            a finished file gets its name, unless somebody has it
    put_together([(ready, path), ..., (ready, main)])   all of them or none, and the main one never without the others
    with held_back(): ...                               a stop that comes in here is acted on after it

Each of the first three holds a stop back by itself. After an error everything is as it was before; what could not be put back or
taken away is named, by NotPut. They remove only files that they have made, or set aside, themselves."""
import contextlib
import errno
import os
import signal
import stat
import threading

SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
NO_LINKS = (errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS, errno.EMLINK)     # what a disk without hard links answers


class NotPut(OSError):
    """An error after which something is left that should not be there: `left`, its paths. `errno` is that of the first error."""

    def __init__(self, what, error, left):
        super().__init__(error.errno, "%s%s; left behind: %s" % (what, error.strerror or error, ", ".join(left)))
        self.left = left

    def __str__(self):
        return self.strerror


# A stop held back

@contextlib.contextmanager
def held_back():
    """SIGINT, SIGTERM and SIGHUP are only noted in here; after it the first of them is sent anew, to the handler that was there before.
    Nothing is written meanwhile, and a stop that was ignored stays so. In another thread than the main one, where Python never acts on
    a stop, it does nothing."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    came = []

    def note(signum, frame):
        came.append(signum)

    before = {signum: signal.getsignal(signum) for signum in SIGNALS}
    ours = [signum for signum, handler in before.items() if handler not in (signal.SIG_IGN, None)]      # None: not Python's to put back

    def put(handlers):
        """All of HANDLERS or none, as far as a stop can tell: the signals wait at the system's door, and only for this moment, since a
        program started behind that door could not be stopped."""
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
        try:
            for signum in ours:
                signal.signal(signum, handlers[signum])
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)

    try:
        put(dict.fromkeys(ours, note))
        yield
    finally:
        put(before)
        if came:
            signal.raise_signal(came[0])


# Files

class Steps:
    """What has been done, to be undone in reverse after an error."""

    def __init__(self):
        self.undo = []

    def rename(self, one, other):
        os.replace(one, other)
        self.undo.append((os.replace, other, one))

    def made(self, path):
        self.undo.append((os.remove, path))

    def back(self, what, error):
        """Undo all; ERROR again, or NotPut when something could not be undone."""
        left = []
        for do, *paths in reversed(self.undo):
            try:
                do(*paths)
            except OSError:
                left.append(paths[0])
        raise NotPut(what, error, left) if left else error


def beside(path, word):
    """A name beside PATH that nobody else uses, hidden: .NAME.WORD-<16 figures>."""
    folder, name = os.path.split(path)
    return os.path.join(folder, ".%s.%s-%s" % (name, word, os.urandom(8).hex()))


def settle(folder):
    """Have the names in FOLDER written to the disk; where a disk cannot, they are written in its own time."""
    with contextlib.suppress(OSError):
        held = os.open(folder or ".", os.O_RDONLY)
        try:
            os.fsync(held)
        finally:
            os.close(held)


def write_whole(path, data):
    """PATH with DATA (bytes) in it: written beside it, to the disk, and renamed. It keeps its mode, and a link stays a link."""
    path = os.path.realpath(path)
    ready, steps = beside(path, "part"), Steps()
    with held_back():
        try:
            with open(ready, "xb") as handle:
                steps.made(ready)
                with contextlib.suppress(FileNotFoundError):        # before there is anything in it for others to read
                    os.chmod(ready, stat.S_IMODE(os.stat(path).st_mode))
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(ready, path)
        except OSError as error:
            steps.back("%s is not written: " % path, error)
        settle(os.path.dirname(path))


def put_if_free(ready, path):
    """Give the finished file READY the name PATH, on the same disk; FileExistsError when somebody has it, and both files stay."""
    steps = Steps()
    with held_back():
        try:
            try:
                os.link(ready, path)
                steps.made(path)
                os.remove(ready)
            except OSError as error:
                if steps.undo or error.errno not in NO_LINKS:
                    raise
                with open(path, "xb"):          # the name is ours, with nothing in it yet
                    steps.made(path)
                os.replace(ready, path)
        except OSError as error:
            steps.back("%s is not put: " % path, error)
        settle(os.path.dirname(path))


def put_together(files):
    """Give each finished file its name: FILES, [(ready, path)], the main one last, all on the same disk. The old main one is set aside
    before any other is touched and the new one is put last, so that even a kill leaves no main file without the others."""
    steps, aside = Steps(), []
    with held_back():
        try:
            for _, path in reversed(files):
                old = beside(path, "old")
                with contextlib.suppress(FileNotFoundError):
                    steps.rename(path, old)
                    aside.append(old)
            for ready, path in files:
                steps.rename(ready, path)
        except OSError as error:
            steps.back("the files are not put: ", error)
        left, wrong = [], None
        for old in aside:
            try:
                os.remove(old)
            except OSError as error:
                left.append(old)
                wrong = wrong or error
        for folder in {os.path.dirname(path) for _, path in files}:
            settle(folder)
        if left:
            raise NotPut("the files are put, but ", wrong, left)
