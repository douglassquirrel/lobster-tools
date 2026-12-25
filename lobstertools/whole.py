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
After a stop (Ctrl-C, SIGTERM, SIGHUP, SIGQUIT) the work IS DONE, and the stop comes then: a caller that gets a KeyboardInterrupt must
not say that nothing was written. With an error and a stop at once, the stop is what the caller sees. In another thread than the main one
no stop is held back.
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
NO_FLUSH = (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EACCES)                  # and one that cannot flush a folder
FULL = getattr(fcntl, "F_FULLFSYNC", None)      # on a Mac fsync alone does not make the drive itself write


class NotPut(OSError):
    """An error after which not everything is as it was: `left`, the paths of what is left behind; `done`, whether the new files are in
    place all the same."""

    def __init__(self, what, error, left, done=False):
        name = getattr(error, "filename", None) if str(getattr(error, "filename", None)) not in what else None
        why = "%s%s" % (getattr(error, "strerror", None) or error or type(error).__name__, ": %s" % name if name else "")
        super().__init__(getattr(error, "errno", None), what + why + ("; left behind: %s" % ", ".join(left) if left else ""))
        self.left, self.done = left, done

    def __str__(self):
        return self.strerror


# A stop held back

@contextlib.contextmanager
def held_back():
    """SIGINT, SIGTERM, SIGHUP and SIGQUIT are only noted in here; after it each that came is sent anew, in turn, to the handler that was
    there before, until one of them raises. Nothing is written meanwhile, and a stop that was ignored stays so. In another thread than
    the main one, where Python never acts on a stop, it does nothing."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    came = []

    def note(signum, frame):
        came.append(signum)

    mask = signal.pthread_sigmask(signal.SIG_BLOCK, [])
    before = {signum: signal.getsignal(signum) for signum in SIGNALS}
    ours = [signum for signum, handler in before.items() if handler not in (signal.SIG_IGN, None)]      # None: not Python's to put back

    def put(handlers):
        """Every one of HANDLERS, whatever is raised meanwhile by a handler not yet replaced: that comes after. The signals wait at the
        system's door only for this moment, since a program started behind that door could not be stopped."""
        raised = []
        try:
            for _ in range(100):
                try:
                    signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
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
        yield
    finally:
        put(before)
        for signum in dict.fromkeys(came):
            signal.raise_signal(signum)


# Files

class Steps:
    """What has been done to which file, to be undone in reverse after an error. LAST: the file that is put back only when all others
    are, and is otherwise left aside."""

    def __init__(self, last=None):
        self.undo, self.last = [], last

    def rename(self, one, other, name):
        os.replace(one, other)
        self.undo.append((name, os.replace, other, one))

    def made(self, path):
        self.undo.append((path, os.remove, path))

    def back(self, what, error):
        """Undo all and raise ERROR again, or NotPut when something could not be undone: then what hangs on it is left alone too."""
        left, stuck = [], set()
        for name, do, *paths in reversed(self.undo):
            if name in stuck or (stuck and name == self.last):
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
        with contextlib.suppress(OSError):      # a disk that does not know it
            fcntl.fcntl(held, FULL)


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
    link stays a link, and its file is written."""
    path = os.path.realpath(os.fspath(path))
    ready, steps = beside(path, "part"), Steps()
    with held_back():
        try:
            with open(ready, "xb") as handle:
                steps.made(ready)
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
                steps.made(path)
                settle(os.path.dirname(path))
                os.remove(ready)
            except OSError as error:
                if steps.undo or error.errno not in NO_LINKS:
                    raise
                with open(path, "xb"):          # the name is ours, with nothing in it yet
                    steps.made(path)
                os.replace(ready, path)
        except BaseException as error:      # noqa: BLE001  (back raises it again)
            steps.back("%s is not put: " % path, error)
        try:
            settle(os.path.dirname(path))
        except OSError as error:
            raise NotPut("%s is put, but " % path, error, [], done=True) from error


def check(pairs):
    """Refuse, before anything is moved, what would lose a file: a path given twice, by the file itself or by its name as a Mac's disk
    compares names; a READY that is no file; a folder in a new file's way."""
    seen = set()
    for ready, path in pairs:
        if not stat.S_ISREG(os.lstat(ready).st_mode):
            raise ValueError("%s is no file" % ready)
        if os.path.isdir(path) and not os.path.islink(path):
            raise IsADirectoryError(errno.EISDIR, "%s is a folder" % path, path)
        for one in (ready, path):
            folder, name = os.path.split(one)
            marks = {os.path.join(os.path.realpath(folder), unicodedata.normalize("NFC", name).casefold())}
            with contextlib.suppress(FileNotFoundError):
                there = os.lstat(one)
                marks.add((there.st_dev, there.st_ino))
            if marks & seen:
                raise ValueError("%s comes twice" % one)
            seen |= marks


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
