"""whole: files put in place whole, and a stop held back over a few steps.
From lobster-tools (github.com/douglassquirrel/lobster-tools), lobstertools/whole.py, 25 December 2026; it needs nothing but
Python 3.9 or newer, so a project may take a copy along, to a server too: keep these lines. Its tests' helper is stopeach.py.

    write_whole(path, data)                                 the old file or the new, never a part
    put_if_free(ready, path)                                a finished file gets its name, unless somebody has it
    put_together([(ready, path), ...], (ready, main))       all of them or none, the main one never without the others
    with held_back(): ...                                   a stop that comes in here is acted on after it

A pair is (from, to), as in os.replace. All of a call's files are on one disk.

After an error everything is as it was before, and the error comes through. Where that cannot be, NotPut says what is left behind, in
`left`; its `done` is True when the new files ARE in place and only something old, or the disk's own word, is wanting.
A stop (Ctrl-C, SIGTERM, SIGHUP, SIGQUIT, and any signal the program has a handler for, a time limit by SIGALRM too) comes after the
work, which is then DONE; or it came just before it, or together with an error, and then it is NOT BEGUN, or undone. So a caller that gets
a KeyboardInterrupt looks before it says which. In another thread than the main one no stop is held back.
After a kill (SIGKILL): write_whole leaves the old file or the new, perhaps with a `.NAME.part-...` beside it; put_if_free no file, or the
whole one, but an empty one on a disk without hard links; put_together no main file without the others, and the old ones beside, as
`.NAME.old-...`. After a power cut the same, as far as the disk keeps the order in which it was told to write."""
import contextlib
import errno
import fcntl
import os
import signal
import stat
import threading
import unicodedata

SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
NO_LINKS = (errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS, errno.EMLINK)     # what a disk without hard links answers
UNKNOWN = (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOTTY)     # and one that does not know a call: any other answer is a fault
NO_FLUSH = (*UNKNOWN, errno.EACCES)                                         # and one that cannot flush a folder
FULL = getattr(fcntl, "F_FULLFSYNC", None)      # on a Mac fsync alone does not make the drive itself write


class NotPut(OSError):
    """An error after which not everything is as it was: `left`, the paths of what is left behind; `done`, whether the new files are in
    place all the same."""

    def __init__(self, what, error, left, done=False):
        name = getattr(error, "filename", None) if str(getattr(error, "filename", None)) not in what else None
        why = "%s%s" % (getattr(error, "strerror", None) or error or type(error).__name__, ": %s" % name if name else "")
        super().__init__(getattr(error, "errno", None), what + why + ("; left behind: %s" % ", ".join(left) if left else ""))
        self.left, self.done, self.made_of = left, done, (what, error, left, done)

    def __reduce__(self):       # so that it comes out of another process (multiprocessing) as it is
        return type(self), self.made_of

    def __str__(self):
        return self.strerror


# A stop held back

@contextlib.contextmanager
def held_back():
    """SIGINT, SIGTERM, SIGHUP and SIGQUIT, and every other signal that has a handler in Python, which might raise, are only noted in here;
    after it each that came is sent anew, in turn, to the handler that was there before, until one of them raises. Nothing is written
    meanwhile, and a stop that was ignored stays so. In another thread than the main one, where Python never acts on a stop, it does
    nothing. It gives the list of the signals that have come so far, for who waits inside it and looks at it."""
    if threading.current_thread() is not threading.main_thread():
        yield []
        return
    came = []

    def note(signum, frame):
        came.append(signum)

    mask = signal.pthread_sigmask(signal.SIG_BLOCK, [])
    before = {signum: signal.getsignal(signum) for signum in signal.valid_signals()}        # None: not Python's to put back
    ours = [signum for signum, handler in before.items() if callable(handler) or (signum in SIGNALS and handler == signal.SIG_DFL)]

    def put(handlers):
        """Every one of HANDLERS, whatever is raised meanwhile by a handler not yet replaced: that comes after. The signals wait at the
        system's door only for this moment, since a program started behind that door could not be stopped."""
        raised = []
        try:
            for _ in range(100):
                try:
                    signal.pthread_sigmask(signal.SIG_BLOCK, ours)
                    for signum in ours:
                        if signal.getsignal(signum) is not handlers[signum]:
                            signal.signal(signum, handlers[signum])
                    break
                except BaseException as error:      # noqa: BLE001  (kept, and raised below)
                    raised.append(error)
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        if raised:
            raise raised[0]

    try:
        put(dict.fromkeys(ours, note))
        yield came
    finally:
        try:
            put(before)
        finally:
            for signum in dict.fromkeys(came):
                signal.raise_signal(signum)


# Files

class Steps:
    """What has been done to which file, to be undone in reverse after an error. LAST: the file that is put back only when all others
    are, and is otherwise left aside."""

    def __init__(self, last=None):
        self.undo, self.last, self.finished = [], last, {}

    def rename(self, one, other, name):
        os.replace(one, other)
        self.undo.append((name, os.replace, other, one))

    def made(self, path, finished=None):
        """PATH was made here. FINISHED: the other name of the same finished file; if that is gone, PATH is its last name, and stays."""
        self.undo.append((path, os.remove, path))
        self.finished[path] = finished

    def back(self, what, error):
        """Undo all and raise ERROR again, or NotPut when something could not be undone: then what hangs on it is left alone too."""
        left, stuck = [], set()
        for name, do, *paths in reversed(self.undo):
            other = self.finished.get(name)
            if name in stuck or (stuck and name == self.last) or (other is not None and not os.path.lexists(other)):
                left.append(paths[0])
                continue
            try:
                do(*paths)
            except BaseException:       # noqa: BLE001  (named; ERROR is the one to raise)
                left.append(paths[0])
                stuck.add(name)
        if left:
            raise NotPut(what, error, left) from error
        raise error


def beside(path, word):
    """A name beside PATH that nobody else uses, hidden: .NAME.WORD-<16 figures>."""
    folder, name = os.path.split(path)
    return os.path.join(folder, ".%s.%s-%s" % (name, word, os.urandom(8).hex()))


def flush(held):
    os.fsync(held)
    if FULL is not None:
        try:
            fcntl.fcntl(held, FULL)
        except OSError as error:
            if error.errno not in UNKNOWN:
                raise


def to_disk(path):
    held = os.open(path or ".", os.O_RDONLY)
    try:
        flush(held)
    finally:
        os.close(held)


def settle(folder):
    """Have the names in FOLDER written to the disk; one that cannot do that for a folder writes them in its own time."""
    try:
        to_disk(folder)
    except OSError as error:
        if error.errno not in NO_FLUSH:
            raise


def write_whole(path, data):
    """PATH with DATA (bytes) in it: written beside it, to the disk, and renamed. It keeps its mode and, where that is allowed, its owner; a
    symbolic link stays one, and its file is written; another name of the same file (a hard link) keeps the old text."""
    path = os.path.realpath(os.fspath(path))
    ready, steps = beside(path, "part"), Steps()
    with held_back():
        try:
            handle = open(ready, "xb")          # noqa: SIM115  (noted before anything else can fail)
            steps.made(ready)
            with handle:
                with contextlib.suppress(FileNotFoundError):        # before there is anything in it for others to read
                    was, now = os.stat(path), os.fstat(handle.fileno())
                    if (was.st_uid, was.st_gid) != (now.st_uid, now.st_gid):
                        with contextlib.suppress(PermissionError):
                            os.chown(ready, was.st_uid, was.st_gid)
                    os.chmod(ready, stat.S_IMODE(was.st_mode))
                handle.write(data)
                handle.flush()
                flush(handle.fileno())
            os.replace(ready, path)
        except OSError as error:
            steps.back("%s is not written: " % path, OSError(error.errno, error.strerror or str(error), path) if error.errno else error)
        except BaseException as error:      # noqa: BLE001  (back raises it again)
            steps.back("%s is not written: " % path, error)
        try:
            settle(os.path.dirname(path))
        except OSError as error:
            raise NotPut("%s is written, but " % path, error, [], done=True) from error


def put_if_free(ready, path):
    """Give the finished file READY the name PATH; FileExistsError when somebody has it, and both files stay."""
    ready, path = os.fspath(ready), os.fspath(path)
    steps = Steps()
    with held_back():
        try:
            to_disk(ready)
            try:
                os.link(ready, path)
                steps.made(path, finished=ready)
                settle(os.path.dirname(path))
                with contextlib.suppress(FileNotFoundError):        # somebody has tidied it away: PATH has the file
                    os.remove(ready)
            except OSError as error:
                if steps.undo or error.errno not in NO_LINKS:
                    raise
                empty = open(path, "xb")        # noqa: SIM115  (the name is ours, with nothing in it yet; noted at once)
                steps.made(path)
                empty.close()
                os.replace(ready, path)
        except BaseException as error:      # noqa: BLE001  (back raises it again)
            steps.back("%s is not put: " % path, error)
        try:
            settle(os.path.dirname(path))
        except OSError as error:
            raise NotPut("%s is put, but " % path, error, [], done=True) from error


def check(pairs):
    """Refuse, before anything is moved, what would lose a file: a place given twice, its name compared as a Mac's disk compares names; a
    READY that is a target as well, under another name of the file; a READY that is no file; a folder in a new file's way."""
    places, files = set(), {True: set(), False: set()}
    for ready, path in pairs:
        if not stat.S_ISREG(os.lstat(ready).st_mode):
            raise ValueError("%s is no file" % ready)
        if os.path.isdir(path) and not os.path.islink(path):
            raise IsADirectoryError(errno.EISDIR, "%s is a folder" % path, path)
        for one, is_ready in ((ready, True), (path, False)):
            folder, name = os.path.split(one)
            held = os.stat(folder or ".")
            place = (held.st_dev, held.st_ino, unicodedata.normalize("NFC", name).casefold())
            twice = place in places
            places.add(place)
            with contextlib.suppress(FileNotFoundError):
                there = os.lstat(one)
                twice = twice or (there.st_dev, there.st_ino) in files[not is_ready]
                files[is_ready].add((there.st_dev, there.st_ino))
            if twice:
                raise ValueError("%s comes twice" % one)


def put_together(others, main):
    """Give finished files their names: OTHERS, [(from, to), ...], and MAIN, (from, to), the one that is not to be there without them.
    A file that has one of the names, also one that came meanwhile, is REPLACED, AND REMOVED once all the new ones are in place: a caller that
    must not lose it looks first, and two callers at once need a lock. A file of an older set that has no new one stays where it is. The old
    main one is set aside before any other is touched, and the new one is put last."""
    others = [(os.fspath(ready), os.fspath(path)) for ready, path in others]
    main = (os.fspath(main[0]), os.fspath(main[1]))
    folders = sorted({os.path.dirname(path) for _, path in [*others, main]})
    steps, aside = Steps(last=main[1]), []

    def set_aside(path):
        old = beside(path, "old")
        with contextlib.suppress(FileNotFoundError):
            steps.rename(path, old, path)
            aside.append(old)

    def settle_all():
        for folder in folders:
            settle(folder)

    with held_back():
        check([*others, main])
        for ready, _ in [*others, main]:
            to_disk(ready)
        try:
            set_aside(main[1])
            settle_all()
            for _, path in others:
                set_aside(path)
            for ready, path in others:
                steps.rename(ready, path, path)
            settle_all()
            steps.rename(*main, main[1])
            settle_all()
        except BaseException as error:      # noqa: BLE001  (back raises it again)
            steps.back("the files are not put: ", error)
        left, wrong = [], None
        for old in aside:
            try:
                os.remove(old)
            except BaseException as error:      # noqa: BLE001  (named below)
                left.append(old)
                wrong = wrong or error
        try:
            settle_all()
        except OSError as error:
            wrong = wrong or error
        if wrong:
            raise NotPut("the files are put, but ", wrong, left, done=True) from wrong
