"""commit-green: a commit that waits for its tests (PLAN.md "`commit-green`").

With --tests, the tests that fail are marked as waiting for the code, and the test files are committed alone. Without, the marks
come off, and the code is committed only when ruff and the tests named pass. Either way only the files named are committed,
as they were when the tests ran, and nothing is pushed; whenever nothing is committed, the files are put back as they were, and
what is said of them is said after that. With --detached, either form can commit on no branch when no git operation is under
way. Programs are started from `start` alone, which takes no other argument list than those in `allowed`."""
import argparse
import collections
import contextlib
import fcntl
import io
import itertools
import os
import select
import signal
import subprocess
import sys
import threading
import time
from xml.etree import ElementTree

from lobstertools import whole
from lobstertools.cleancopy import LOCAL
from lobstertools.marks import (
    WAITING,
    Unreadable,
    first_line,
    functions,
    marked,
    ours,
    tests_in,
    tree_of,
    unmarked,
    written,
)
from lobstertools.order import is_test
from lobstertools.secrets import UNDER_SECRETS, in_foreground

PROG = "commit-green"
EXIT_OK, EXIT_NOT_GREEN, EXIT_USAGE, EXIT_MISSING, EXIT_GIT = 0, 1, 2, 3, 4
FORM = "commit-green -m TEXT FILE... -- TESTS..."
NOTHING = "; nothing is committed"
NOT_KEPT = "what pytest printed is not kept under secrets run: pytest itself, typed under the same secrets run, shows it"
NO_TESTS = "name at least one file of tests (test_*.py, *_test.py) that is there"
CHANGED = "%s was changed while its tests ran" + NOTHING
NO_BRANCH = ("this project is on no branch now (a commit checked out, or a rebase under way), so the commit would be on none"
             + NOTHING)
# where git keeps each thing it can have under way, and what --detached calls it when it refuses
OPERATIONS = {"rebase-merge": "a rebase", "rebase-apply": "a rebase or git am", "MERGE_HEAD": "a merge",
              "CHERRY_PICK_HEAD": "a cherry-pick", "REVERT_HEAD": "a revert",
              "sequencer": "a cherry-pick or revert of several commits", "BISECT_LOG": "a bisect"}
# xunit1 gives each test its file and line; no limit on failures, whatever the project's own settings ask
PYTEST = ["-q", "-p", "no:cacheprovider", "-o", "junit_family=xunit1", "--maxfail=0"]
COMMIT = ["git", "commit", "--quiet", "--only", "-m"]
STATUS = ["git", "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all"]      # it takes no lock
IN_COMMIT = ["git", "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--root", "HEAD"]
LITERAL = ":(literal)"      # before a file's name for git: the name is no pattern. A setting for that would reach the hooks too
PASSED, FAILED, WAITS, EARLY, SKIPPED, UNLOADABLE = "passed", "failed", "waits", "early", "skipped", "unloadable"
EXPECTED = "expected to fail"       # by a mark that is not ours
ENDS_WITHIN, EVERY = 10, 0.5        # seconds: for a pytest that was asked to end; between two looks whether it has

Case = collections.namedtuple("Case", "file owner function line outcome said")


class Failure(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


# The programs

def allowed(argv):
    """Whether ARGV is one of the argument lists commit-green runs."""
    if argv in (["git", "rev-parse", "--show-toplevel"], ["git", "rev-parse", "--short", "HEAD"],
                ["git", "rev-parse", "--verify", "--quiet", "HEAD"], ["git", "rev-parse", "--git-path", PROG],
                ["git", "symbolic-ref", "--quiet", "--short", "HEAD"], ["git", "cat-file", "-p", "HEAD"], STATUS, IN_COMMIT):
        return True
    if argv[:3] == ["git", "rev-parse", "--git-path"]:
        return len(argv) == 4 and argv[3] in OPERATIONS
    if argv[:3] == ["git", "cat-file", "-p"]:
        return len(argv) == 4 and argv[3].startswith("HEAD:")
    if argv[:4] == ["git", "add", "--intent-to-add", "--"]:
        return len(argv) > 4 and all(name.startswith(LITERAL) for name in argv[4:])
    if argv[:5] == COMMIT:
        return len(argv) > 7 and argv[6] == "--" and all(name.startswith(LITERAL) for name in argv[7:])
    if argv and argv[0].endswith("/.venv/bin/ruff"):
        return argv[1:] == ["check", "."]
    given, rest = argv[1:1 + len(PYTEST)], argv[1 + len(PYTEST):]
    return bool(argv) and argv[0].endswith("/.venv/bin/pytest") and given == PYTEST and len(rest) > 1 and (
        rest[0].startswith("--junitxml=/") and not [word for word in rest[1:] if word[:1] == "-" and word != "--no-cov"])


def start(argv, folder, output=None, hand_on=()):
    """(exit code, what it printed) of ARGV in FOLDER; with OUTPUT, an open file, that has what it prints; HAND_ON are descriptors
    it is given. A Ctrl-C at the terminal does not reach git: one killed as it writes leaves its lock behind. Another program is
    asked to end at a stop."""
    if not allowed(argv):
        raise ValueError("commit-green runs only its few argument lists, not %r" % (argv,))
    env = {name: value for name, value in os.environ.items() if name not in LOCAL}

    def waited_for_git(child, came):
        """What git wrote. Once git itself has ended its pipes are left, whatever it started that keeps them open; a second stop,
        counted in CAME, asks it to end, and whether it did its work is then for the caller to look up. No limit of time: a hook of
        the repository may rightly run for long."""
        asked, out, wrong = None, b"", b""
        while True:
            over = child.poll() is not None
            try:
                out, wrong = child.communicate(timeout=EVERY)
                break
            except subprocess.TimeoutExpired as late:
                out, wrong = late.output or b"", late.stderr or b""
            if over:        # all that git wrote is read by now
                child.stdout.close()
                child.stderr.close()
                break
            if len(came) > 1 and asked is None:
                asked = time.monotonic()
                child.terminate()
            elif asked is not None and time.monotonic() - asked > ENDS_WITHIN:
                child.kill()
        if asked is not None:
            wrong += b"git was ended at a second stop; whether it did its work is to be looked up\n"
        return out, wrong

    child = None
    try:
        # no stop between a program's start and the name it has here; while git runs, stops are only noted
        with whole.held_back() as came:
            child = subprocess.Popen(argv, cwd=folder, env=env, stdin=subprocess.DEVNULL, start_new_session=argv[0] == "git",
                                     stdout=output or subprocess.PIPE, stderr=subprocess.STDOUT if output else subprocess.PIPE,
                                     pass_fds=hand_on)
            if argv[0] == "git":
                out, wrong = waited_for_git(child, came)
        if argv[0] != "git":
            out, wrong = child.communicate()
    except OSError as error:
        raise Failure(EXIT_MISSING, "%s cannot be run: %s" % (argv[0], error.strerror)) from None
    except (KeyboardInterrupt, Stopped) as stop:
        if child is not None:
            stop.cut_short = not ended(child, stop) and argv[0].endswith("pytest")
        raise
    return child.returncode, os.fsdecode(b"" if output else out if child.returncode == 0 else out + wrong)


def ended(child, stop):
    """Have CHILD end at STOP; whether it did so by itself, and not by a signal. It is sent SIGINT whichever stop came, since pytest takes
    its fixtures down for that one alone; the terminal's own Ctrl-C has reached it already. At another stop nobody waits any longer."""
    if getattr(stop, "signum", signal.SIGINT) != signal.SIGINT or not in_foreground():
        child.send_signal(signal.SIGINT)
    for _ in range(int(ENDS_WITHIN / EVERY)):
        try:
            child.communicate(timeout=EVERY)
            return child.returncode >= 0
        except Exception:       # noqa: BLE001  (not yet)
            if isinstance(stop, Stopped) and stop.stops.came:
                break
    child.kill()
    child.communicate()
    return False


class Stopped(BaseException):
    """The first stop: raised where the program is, by STOPS. CUT_SHORT: whether a signal ended a pytest."""
    cut_short = False

    def __init__(self, signum, stops):
        super().__init__(signum)
        self.signum, self.stops = signum, stops


class Stops:
    """SIGINT, SIGTERM and SIGHUP while commit-green works. The first raises Stopped, after the steps where whole.held_back holds it; any
    after it is only noted, in CAME, so that nothing breaks into the putting back. So it is too for the first, once all is done."""
    SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

    def __init__(self):
        self.raises, self.came, self.before = True, None, {}

    def begin(self):
        for signum in self.SIGNALS:
            self.before[signum] = signal.getsignal(signum)      # noted first: a stop may come as the handler is put in place
            signal.signal(signum, self.handle)

    def handle(self, signum, frame):
        if self.raises:
            self.raises = False
            raise Stopped(signum, self)
        self.came = self.came or signum

    def end(self):
        for signum, handler in self.before.items():
            signal.signal(signum, handler)


# What pytest tells

@contextlib.contextmanager
def report_pipe():
    """A pipe for pytest's report, read as it is written, so that none of it is on disk and nothing is left behind (a named
    pipe would hang whoever searched the project). Yields the descriptor to hand to pytest, which writes to /dev/fd/N, and
    what gives all of the report once pytest has ended."""
    reading, writing = os.pipe()
    mine, parts, over = [writing], [], threading.Event()

    def read():
        while True:
            if select.select([reading], [], [], 0.1)[0]:
                data = os.read(reading, 65536)
                if not data:
                    return
                parts.append(data)
            elif over.is_set():         # something a test left running still holds the pipe: the report is whole by now
                return

    reader = threading.Thread(target=read, daemon=True)

    def given():
        while mine:
            os.close(mine.pop())
        over.set()
        if reader.ident is not None:        # it was started
            reader.join()
        return b"".join(parts)

    try:
        with whole.held_back():             # no stop while the thread is half started
            reader.start()
        yield writing, given
    finally:
        given()
        os.close(reading)


def cases_of(report):
    """The cases in pytest's junit file, or in a file object of its text."""
    found = []
    for case in ElementTree.parse(report).getroot().iter("testcase"):
        line, inside = case.get("line"), {child.tag: child for child in case}
        bad, skipped = inside.get("failure", inside.get("error")), inside.get("skipped")
        told = bad if bad is not None else skipped
        said = (told.get("message") or "").strip().split("\n")[0] if told is not None else ""
        if bad is not None:
            outcome = (UNLOADABLE if said == "collection failure" else EARLY if said.startswith("[XPASS(strict)]") else FAILED)
        elif skipped is not None:
            outcome = SKIPPED if skipped.get("type") != "pytest.xfail" else WAITS if said == WAITING else EXPECTED
        else:
            outcome = PASSED
        found.append(Case(case.get("file") or "?", case.get("classname") or "", (case.get("name") or "?").split("[")[0],
                          int(line) if line else None, outcome, said))
    return found


def is_of(path, only, case):
    """Whether CASE is of the test file PATH and, unless ONLY is "", of the test or class it names there."""
    wanted = ".".join(path[:-len(".py")].split(os.sep) + (only.split("::") if only else []))
    return (case.owner + "." + case.function + ".").startswith(wanted + ".")


# The project

class Project:
    """The project commit-green was started in. Its own folder in the repository, `kept`, has pytest's output, the files' first
    texts, the names of those that are changed now, and the lock that lets one commit-green work at a time."""

    def __init__(self, detached=False):
        self.here, self.top, self.made, self.lock = os.getcwd(), None, False, None
        self.detached, self.committed_id, self.would_commit = detached, None, False
        self.files, self.noted = None, False    # the files of the commit, once they are taken; whether some are noted as changed now
        self.against = ""                       # what is to be said against the commit made
        self.notes, self.left = [], False       # what to say of the files put back, and whether one could not be
        code, out = self.git("rev-parse", "--show-toplevel")
        if code:
            raise Failure(EXIT_MISSING, "%s is in no git repository" % self.here)
        self.top = os.path.realpath(out.rstrip("\n"))
        if detached:
            self.branch, self.began_at = self.place()
            if self.branch:
                raise Failure(EXIT_GIT, "--detached is for a commit checked out on no branch, and this project is on branch %s%s"
                              % (self.branch, NOTHING))
            self.no_operation()
        for name in ("pytest", "ruff"):
            if not os.path.exists(self.program(name)):
                raise Failure(EXIT_MISSING, "there is no .venv/bin/%s in %s" % (name, self.top))
        if not detached:
            self.branch, self.began_at = self.place()
            if not self.branch:
                raise Failure(EXIT_GIT, NO_BRANCH)
        self.kept = os.path.join(self.top, self.git("rev-parse", "--git-path", PROG)[1].rstrip("\n"))
        self.output = os.path.join(self.kept, "pytest.txt")

    def git(self, *args):
        """(exit code, what it printed) of git ARGS. A stop waits until git has ended."""
        with whole.held_back():
            return start(["git", *args], self.top or self.here)

    def asked(self, *args):
        """What git ARGS printed; a Failure when it could not say."""
        code, out = self.git(*args)
        if code:
            raise Failure(EXIT_GIT, "git %s ended with %d: %s" % (args[0], code, out.strip()))
        return out

    def alone(self):
        """Take the project's lock, held until `close`."""
        os.makedirs(self.kept, exist_ok=True)
        self.lock = os.open(os.path.join(self.kept, "lock"), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failure(EXIT_NOT_GREEN, "another commit-green is at work in this project" + NOTHING) from None

    def first(self, path, folder="first"):
        """Where PATH's first text is kept, in case it cannot be put back."""
        return os.path.join(self.kept, folder, path)

    def working_on(self, paths):
        """Note that PATHS are changed now; it stays there when this run is killed."""
        whole.write_whole(os.path.join(self.kept, "at-work"), os.fsencode("\0".join(paths)))
        self.noted = bool(paths)

    def earlier(self, paths):
        """Say which files an earlier run did not put back, and keep their first texts from being written over by this one's. Refuse, this
        once, when one of them is among PATHS: its marks are to be looked at before it is committed."""
        noted = os.fsdecode(self.read(os.path.join(self.kept, "at-work")) or b"")
        left = [path for path in noted.split("\0") if path and self.read(path) not in (self.read(self.first(path)), self.committed_bytes(path))]
        apart = next(name for name in map("first-%d".__mod__, itertools.count(1)) if not os.path.lexists(self.first(name, "")))
        if left and os.path.lexists(self.first("")):
            os.rename(self.first(""), self.first(apart, ""))
        for path in left:
            there = self.first(path, apart)
            say("%s was not put back by an earlier run, so look at its marks: %s" % (
                path, "as it was, it is in " + there if os.path.lexists(there) else
                "its first text is not in %s: look in %s-*" % ((os.path.join(self.kept, "first"),) * 2)))
        if noted:
            self.working_on([])
        again = [path for path in left if path in paths]
        if again:
            raise Failure(EXIT_NOT_GREEN, "look at %s first, then run this again%s" % (", ".join(again), NOTHING))

    def take(self, paths):
        """The files of a commit; `settle` puts them back unless it is made."""
        self.alone()
        self.earlier(paths)
        self.files = Files(self, paths)
        return self.files

    def settle(self):
        """Put the files back as they were, unless the commit was made. No stop breaks in here: `Stops` raises no more."""
        if self.files and not self.made:
            self.notes, left = self.files.put_back()
            self.left = bool(left)
        else:
            left = []
        if self.noted:
            with contextlib.suppress(OSError):      # then the next run finds them named, and sees that they are as they should be
                self.working_on(left)

    def close(self):
        if self.lock is not None:
            with contextlib.suppress(OSError):      # it is let go of all the same, and what was done has been said
                os.close(self.lock)

    def program(self, name):
        return os.path.join(self.top, ".venv", "bin", name)

    def full(self, path):
        return os.path.join(self.top, path)

    def changed(self):
        """{path: git's two letters} of every file that differs from the last commit."""
        code, out = self.git(*STATUS[1:])
        if code:
            raise Failure(EXIT_GIT, "git cannot say what has changed: %s" % out.strip())
        found, entries = {}, iter(out.split("\0"))
        for entry in entries:
            if entry:
                found[entry[3:]] = entry[:2]
                if set(entry[:2]) & {"R", "C"}:
                    found[next(entries)] = entry[:2]
        return found

    def path(self, name):
        """NAME, a file named from the working folder, as a path in the project."""
        full = os.path.join(self.here, name)
        full = os.path.join(os.path.realpath(os.path.dirname(full)), os.path.basename(full))
        path = os.path.relpath(full, self.top)
        if path.split(os.sep)[0] == "..":
            raise Failure(EXIT_USAGE, "%s is outside the project" % name)
        if os.path.isdir(full):
            raise Failure(EXIT_USAGE, "%s is a folder: name its files" % name)
        if is_test(path) and os.path.islink(full):
            raise Failure(EXIT_USAGE, "%s is a link: name the file itself" % name)
        if not os.path.lexists(full) and path not in self.changed():
            raise Failure(EXIT_USAGE, "there is no %s, and git knows of none" % name)
        return path

    def read(self, path):
        try:
            with open(self.full(path), "rb") as handle:
                return handle.read()
        except FileNotFoundError:
            return None

    def committed(self, path):
        """PATH's text in the last commit; None when it has none."""
        code, out = self.git("cat-file", "-p", "HEAD:" + path)
        return None if code else out

    def committed_bytes(self, path):
        text = self.committed(path)
        return None if text is None else os.fsencode(text)

    def told(self, before):
        """Where what pytest printed is to be read: BEFORE and the file; under secrets run, where there is none, how to see it."""
        return NOT_KEPT if os.environ.get(UNDER_SECRETS) else before + self.output

    def test(self, tests):
        """(exit code, cases) of pytest on TESTS; what it prints is kept in the repository's own folder, but not under secrets run."""
        quiet = os.environ.get(UNDER_SECRETS)       # masking stands outside this program: what is written here would be unmasked
        report = os.path.join(self.kept, "report.xml")
        if quiet:
            say("under secrets run: what pytest prints is not kept, so that no value is written to disk")
            whole.write_whole(self.output, b"under secrets run: what pytest printed was not kept\n")
        if not quiet or os.path.exists(report):
            with open(report, "wb"):        # an older run's is never read for this one's, nor keeps what it held
                pass
        try:
            covers = b"--cov" in (self.read("pyproject.toml") or b"") + (self.read("pytest.ini") or b"") + (
                self.read("setup.cfg") or b"") + (self.read("tox.ini") or b"")
            def argv(into):
                return [self.program("pytest")] + PYTEST + ["--junitxml=" + into] + (["--no-cov"] if covers else []) + tests

            if quiet:
                with report_pipe() as (writing, given), open(os.devnull, "wb") as nowhere:
                    code, _ = start(argv("/dev/fd/%d" % writing), self.top, nowhere, (writing,))
                    return code, cases_of(io.BytesIO(given()))
            with open(self.output, "wb") as output:
                code, _ = start(argv(report), self.top, output)
            return code, cases_of(report)
        except ElementTree.ParseError:
            raise Failure(EXIT_NOT_GREEN, "pytest ended with %d and no report; %s%s" % (code, self.told("see "), NOTHING)) from None

    def all_ran(self, ended, cases, well):
        """Refuse a run without a test, or one that did not end with one of the codes WELL."""
        if not cases or ended not in well:
            raise Failure(EXIT_NOT_GREEN, "%s (pytest ended with %d; %s)%s" % (
                "the tests did not all run" if cases else "no test ran", ended, self.told("see "), NOTHING))

    def head(self):
        return self.git("rev-parse", "--verify", "--quiet", "HEAD")[1].strip()

    def place(self):
        """(the branch the project is on, "" for none; its last commit)."""
        code, out = self.git("symbolic-ref", "--quiet", "--short", "HEAD")
        return "" if code else out.strip(), self.head()

    def no_operation(self):
        """Refuse if git has an operation under way in this worktree."""
        for name, what in OPERATIONS.items():
            path = self.asked("rev-parse", "--git-path", name).rstrip("\n")
            if os.path.lexists(self.full(path)):
                raise Failure(EXIT_GIT, "%s is under way here%s" % (what, NOTHING))

    def stayed(self):
        """Refuse when the project is not where it was when this run began: the tests ran on other files than the commit would hold."""
        if self.detached:
            self.no_operation()
        if self.place() != (self.branch, self.began_at):
            raise Failure(EXIT_NOT_GREEN, "the project's branch, or its last commit, is another than when the tests began" + NOTHING)

    def commit(self, message, files, changed):
        """Commit FILES, by git's word CHANGED: the commit's short name, and what is to be said against it, "" as a rule. Whether it is
        made is not told by git's exit code alone: git can fail after it."""
        new = [LITERAL + path for path in files.paths if changed.get(path) == "??"]
        known = "; git now knows %s as new (git add --intent-to-add)" % ", ".join(name[len(LITERAL):] for name in new) if new else ""
        if new:
            code, said = self.git("add", "--intent-to-add", "--", *new)
            if code:
                raise Failure(EXIT_GIT, "git did not commit: %s%s" % (said.strip(), NOTHING))
        files.check(known)
        code, said = self.git(*COMMIT[1:], message, "--", *(LITERAL + path for path in files.paths))
        ending = "git ended with %d: %s" % (code, said.strip())
        if code and self.head() == self.began_at:
            raise Failure(EXIT_GIT, "git did not commit: %s%s%s" % (said.strip(), NOTHING, known))
        if code and not self.is_ours(files):
            raise Failure(EXIT_GIT, ending + "; whether it made the commit is not known: look at git log")
        self.made = True
        name, wrong = "it", [ending] if code else []
        try:
            if self.detached:
                self.committed_id = self.asked("rev-parse", "--verify", "--quiet", "HEAD").strip()
            name = self.asked("rev-parse", "--short", "HEAD").strip()
            differs = self.untested(files)
        except Failure as error:
            return name, "; ".join([*wrong, "it could not be looked at: %s" % error])
        return name, "; ".join(wrong + (["not as it was tested: " + "; ".join(differs)] if differs else []))

    def is_ours(self, files):
        """Whether HEAD, which has moved while git ended badly, is surely our commit, by its parent and by what is in FILES: somebody else's
        can have come just before it."""
        code, out = self.git("cat-file", "-p", "HEAD")
        parents = [line[len("parent "):] for line in out.partition("\n\n")[0].split("\n") if line.startswith("parent ")]
        return code == 0 and parents == ([self.began_at] if self.began_at else []) and all(
            self.committed_bytes(path) == files.now[path] for path in files.paths)

    def untested(self, files):
        """How the commit just made differs from what was tested: an edit saved at the last moment, or a hook's doing."""
        still, found = self.changed(), []
        for path in files.paths:
            if self.committed_bytes(path) != files.now[path] and (
                    path in still or self.read(path) != files.now[path]):       # else git keeps it in a form of its own (line ends)
                found.append("%s differs in it" % path)
        more = sorted({path for path in self.asked(*IN_COMMIT[1:]).split("\0") if path} - set(files.paths))
        return found + (["%s is in it too" % ", ".join(more)] if more else [])


class Files:
    """The files to be committed: what they held when they were first read, and what they are to hold at the commit."""

    def __init__(self, project, paths):
        self.project, self.paths = project, paths
        self.first = {path: project.read(path) for path in paths}
        self.now = dict(self.first)
        self.ours = {path: set() for path in paths}     # the texts written here, so that somebody else's is told from them

    def text(self, path):
        return self.now[path].decode("utf-8", "surrogateescape")


    def write(self, path, text):
        data = text.encode("utf-8", "surrogateescape")
        if data == self.now[path]:
            return
        try:
            if not self.ours[path]:
                kept = self.project.first(path)
                os.makedirs(os.path.dirname(kept), exist_ok=True)
                whole.write_whole(kept, self.first[path])
                self.project.working_on([*self.changed(), path])
            if self.project.read(path) != self.now[path]:       # looked at just before, since what is written over is gone
                raise Failure(EXIT_NOT_GREEN, CHANGED % path)
            self.ours[path].add(data)
            whole.write_whole(self.project.full(path), data)
        except OSError as error:
            raise Failure(EXIT_NOT_GREEN, "%s cannot be written: %s%s" % (path, error.strerror or error, NOTHING)) from None
        self.now[path] = data

    def changed(self):
        """The files that have been written here."""
        return [path for path in self.paths if self.ours[path]]

    def check(self, more=""):
        """Refuse when a file is not what the tests ran on; MORE is to be said then too."""
        for path in self.paths:
            if self.project.read(path) != self.now[path]:
                raise Failure(EXIT_NOT_GREEN, CHANGED % path + more)

    def put_back(self):
        """Each file as it was first, but for one that somebody has changed since. What to say of them, and those that are not."""
        back, left = [], {}
        for path in self.changed():
            kept = self.project.first(path)
            try:
                there = self.project.read(path)
                if there in self.ours[path]:
                    whole.write_whole(self.project.full(path), self.first[path])
                    back.append(path)
                elif there != self.first[path]:
                    left[path] = ("%s was changed meanwhile and is left as it is now, so look at its marks: as it was, it is in %s"
                                  % (path, kept))
            except OSError as error:
                if getattr(error, "done", False):       # it is there; the disk alone has not confirmed it
                    back.append(path)
                else:
                    left[path] = "%s could not be put back (%s): as it was, it is in %s" % (path, error.strerror or error, kept)
        return (["as they were again: %s" % ", ".join(back)] if back else []) + list(left.values()), list(left)


# The two forms

def commit_tests(project, args):
    paths = unique(project.path(name) for name in args.files)
    for path in paths:
        if not is_test(path) and os.path.basename(path) != "conftest.py" and "tests" not in path.split(os.sep)[:-1]:
            raise Failure(EXIT_USAGE, "%s is not among the tests: --tests commits tests alone; the code goes with %s"
                          % (path, FORM))
    message = args.message if args.message.startswith("Tests:") else "Tests: " + args.message
    files = project.take(paths)
    tests = [path for path in paths if is_test(path) and files.first[path] is not None]
    if not tests:
        raise Failure(EXIT_USAGE, NO_TESTS)
    ended, cases = project.test(tests)
    files.check()
    failing, waiting = to_mark(project, files, tests, ended, cases)
    for path in failing:
        files.write(path, marked(path, files.text(path), failing[path]))
    if failing:
        ended, cases = project.test(tests)
        still = [case for case in cases if case.outcome not in (PASSED, WAITS, SKIPPED, EXPECTED)]
        if still:
            raise Failure(EXIT_NOT_GREEN, "with the marks on, these do not wait as they should%s:\n%s" % (NOTHING, listed(still)))
    project.all_ran(ended, cases, well=(0,))
    seen = {(case.file, case.function) for case in cases if case.outcome == WAITS}
    for path, name in sorted(waiting):
        if (path, name.split("::")[-1]) not in seen:
            raise Failure(EXIT_NOT_GREEN, "%s: %s did not run again, marked%s" % (path, name, NOTHING))
    return finish(project, files, args, message, ["%s: %s waits for the code%s" % (path, name, waiting[path, name])
                                                  for path, name in sorted(waiting)])


def to_mark(project, files, tests, ended, cases):
    """({file: lines to put a mark above}, {(file, test) that will wait: why, to be said}) by the first run, or a refusal."""
    for case in cases:
        if case.outcome == UNLOADABLE:
            raise Failure(EXIT_NOT_GREEN, "%s cannot be loaded: %s (%s): what the code does not have yet is "
                                          "imported inside the test%s" % (case.file, case.said, project.told("all of it in "), NOTHING))
        if case.outcome == EARLY:
            raise Failure(EXIT_NOT_GREEN, "%s: %s is marked as waiting, and passes already: take its mark off%s"
                          % (case.file, case.function, NOTHING))
    project.all_ran(ended, cases, well=(0, 1))
    seen = collections.defaultdict(dict)
    for case in cases:
        seen[case.file, case.function, case.line].setdefault(case.outcome, case.said)
    places = {path: {first_line(node): (name, node) for name, node in functions(tree_of(path, files.text(path)))}
              for path in {file for (file, _, _), outcomes in seen.items() if {FAILED, WAITS} & set(outcomes)} & set(tests)}
    failing, waiting = collections.defaultdict(set), {}
    before = {path: tests_in(path, project.committed(path) or "") for path in places}
    for (path, function, line), outcomes in seen.items():
        name, node = places.get(path, {}).get(line, (function, None))
        if FAILED in outcomes:
            if PASSED in outcomes:
                raise Failure(EXIT_NOT_GREEN, "%s: some cases of %s pass and some fail, and a mark takes them all: split it%s"
                              % (path, function, NOTHING))
            if node is None:
                raise Failure(EXIT_NOT_GREEN, "%s fails, and is written in %s, where commit-green cannot mark it: mark it by hand%s"
                              % (function, path, NOTHING))
            said = outcomes[FAILED]
            if before[path].get(name) == written(files.text(path), node):
                raise Failure(EXIT_NOT_GREEN, "%s: %s is as it was in the last commit, without a mark, and fails now: %s. Something broke "
                              "it; mend that, or take it back, before the new tests are committed%s" % (path, name, said, NOTHING))
            failing[path].add(line)
            waiting[path, name] = (", failing before it begins: " if said.startswith("failed on setup") else ": ") + said
        elif WAITS in outcomes:
            waiting[path, name] = ", marked before"
    if not waiting:
        raise Failure(EXIT_NOT_GREEN, "every test passes already, so none waits for code" + NOTHING)
    return failing, waiting


def commit_code(project, args):
    named = []
    for given in args.tests:
        name, _, only = given.partition("::")
        if only.endswith("]"):
            raise Failure(EXIT_USAGE, "%s is one case of a test, and its mark is on them all: name it without the [...]" % given)
        named.append((project.path(name), only))
        if not is_test(named[-1][0]):
            raise Failure(EXIT_USAGE, "%s is not a file of tests (test_*.py, *_test.py)" % named[-1][0])
    code = [project.path(name) for name in args.files]
    for path in code:
        if is_test(path) and path not in [one for one, _ in named] and os.path.lexists(project.full(path)):
            raise Failure(EXIT_USAGE, "%s is a file of tests: name it after the --, so that it is run" % path)
    paths = unique(code + [path for path, _ in named])
    files = project.take(paths)
    named = [(path, only) for path, only in unique(named) if files.first[path] is not None]
    if not named:
        raise Failure(EXIT_USAGE, NO_TESTS)
    freed = []
    for path in unique(path for path, _ in named):
        of_it = [only for one, only in named if one == path]
        freed += [(path, name) for name in ours(path, files.text(path), of_it).values()]
        files.write(path, unmarked(path, files.text(path), of_it))
    changed = unchanged(project, paths)
    ended, said = start([project.program("ruff"), "check", "."], project.top)
    if ended:
        raise Failure(EXIT_NOT_GREEN, "ruff is not clean%s:\n%s"
                      % (NOTHING, "\n".join("  " + line for line in said.strip().split("\n")[:40])))
    ended, cases = project.test([path + ("::" + only if only else "") for path, only in named])
    lines = {path: {name: first_line(node) for name, node in functions(tree_of(path, files.text(path)))} for path, _ in freed}
    green(project, named, [(path, name, lines[path][name]) for path, name in freed], ended, cases)
    return finish(project, files, args, args.message, [path for path in paths if path in changed]
                  + ["ruff is clean; " + counted(cases)] + in_part(named))


def green(project, named, freed, ended, cases):
    """Refuse unless every test ran and none failed, none waits for code still, and each item NAMED and each test FREED of its mark has
    one that passed; a FREED one is known by its line too, since a test inherited in its file runs under another name."""
    bad = [case for case in cases if case.outcome in (FAILED, EARLY, UNLOADABLE)]
    if bad:
        raise Failure(EXIT_NOT_GREEN, "%d of %d tests failed%s:\n%s\n%s"
                      % (len(bad), len(cases), NOTHING, listed(bad), project.told("All of it: ")))
    project.all_ran(ended, cases, well=(0,))
    for case in cases:
        if case.outcome == WAITS:
            raise Failure(EXIT_NOT_GREEN, "%s: %s still waits for the code: its mark is not as commit-green writes it, so take it off by "
                                          "hand%s" % (case.file, case.function, NOTHING))
    for path, only in named:
        if not any(case.outcome == PASSED and is_of(path, only, case) for case in cases):
            raise Failure(EXIT_NOT_GREEN, "no test of %s passed: skipped, left out by the project's settings, or not there (%s)%s"
                          % (path + ("::" + only if only else ""), project.told("see "), NOTHING))
    for path, name, line in freed:
        if not any(case.outcome == PASSED and (is_of(path, name, case) or (case.file, case.line) == (path, line)) for case in cases):
            raise Failure(EXIT_NOT_GREEN, "%s: %s, whose mark came off, did not pass: skipped, or left out by the project's settings (%s)%s"
                          % (path, name, project.told("see "), NOTHING))


def counted(cases):
    count = collections.Counter(case.outcome for case in cases)
    return "%d test%s passed" % (count[PASSED], "" if count[PASSED] == 1 else "s") + "".join(
        ", %d %s" % (count[outcome], words) for outcome, words in ((SKIPPED, "skipped"), (EXPECTED, EXPECTED)) if count[outcome])


def in_part(named):
    """A line for each test file of which only some tests were NAMED, and run."""
    whole = {path for path, only in named if not only}
    return ["of %s only %s was run" % (path, ", ".join(only for one, only in named if one == path))
            for path in unique(path for path, _ in named) if path not in whole]


def unchanged(project, paths):
    """Refuse when none of PATHS has changed; what has, as `changed` gives it."""
    changed = project.changed()
    if not set(paths) & set(changed):
        raise Failure(EXIT_USAGE, "none of the files named has changed since the last commit")
    return changed


def finish(project, files, args, message, lines):
    """Commit the files, still as they were tested, and say what was done and what was left out."""
    files.check()
    project.stayed()
    changed = unchanged(project, files.paths)
    subject = message.split("\n")[0]
    if args.dry_run:
        print("Would commit %s" % subject)
        project.would_commit = True
    else:
        with whole.held_back():
            name, project.against = project.commit(message, files, changed)
            print("Committed %s on %s: %s" % (name, project.branch or "no branch", subject))
    for line in lines:
        print("  " + line)
    others = sorted(set(changed) - set(files.paths))
    if others:
        print("Changed and not in this commit: %s" % ", ".join(others))
    if project.against:
        raise Failure(EXIT_NOT_GREEN, "the commit is made, but " + project.against)
    return EXIT_OK


def listed(cases):
    return "\n".join("  %s: %s: %s" % (case.file, case.function, case.said) for case in cases)


def unique(items):
    return list(dict.fromkeys(items))


# The command line

def parse(argv):
    parser = argparse.ArgumentParser(
        prog=PROG, allow_abbrev=False, usage="%(prog)s [-h] [--dry-run] [--detached] -m TEXT FILE... -- TESTS...\n"
        "       %(prog)s [-h] [--dry-run] [--detached] --tests -m TEXT FILE...",
        description="Commit FILEs and TESTS only if ruff is clean and the TESTS pass, their marks of waiting for the code taken "
                    "off first. With --tests: mark the tests that fail as waiting for the code, and commit the test files "
                    "alone. It commits only the files named, and never pushes. It cannot say whether the tests named are "
                    "the right ones: the whole suite still has to run.")
    parser.add_argument("--tests", action="store_true", dest="only_tests",
                        help="commit test files alone, those tests that fail marked as waiting for the code")
    parser.add_argument("-m", dest="message", metavar="TEXT", required=True, help="the commit's message")
    parser.add_argument("--dry-run", action="store_true", help="do all but the commit, and put the files back as they were")
    parser.add_argument("--detached", action="store_true", help="commit on no branch, when no git operation is under way")
    parser.add_argument("files", nargs="*", metavar="FILE", help="a file to commit")
    split = argv.index("--") if "--" in argv else None
    args = parser.parse_args(argv if split is None else argv[:split])
    args.tests = None if split is None else argv[split + 1:]
    if not args.message.strip():
        raise Failure(EXIT_USAGE, "the message is empty")
    if args.only_tests and args.tests is not None:
        raise Failure(EXIT_USAGE, "--tests takes its files without a --")
    if not args.only_tests and not args.tests:
        raise Failure(EXIT_USAGE, "name the tests after --: " + FORM)
    return args


def told(project):
    """The last line of a run with --detached. It is the one place the commit's id is given, so where standard output has gone it
    is said on standard error."""
    if project.committed_id:
        line = "On no branch: %s (to keep it: git update-ref refs/keep/NAME %s)" % (project.committed_id, project.committed_id)
    elif project.would_commit:
        line = "It would be on no branch."
    else:
        return
    if sys.stdout is not None:      # None: it was closed before Python began, and print would say nothing of that
        try:
            print(line, flush=True)
            return
        except (OSError, ValueError):
            sys.stdout = io.StringIO()      # else what is left in it is written again as Python ends, which then ends with 120
    say(line)


def say(text):
    try:
        sys.stderr.write("%s: %s\n" % (PROG, text))
        sys.stderr.flush()
    except (OSError, ValueError):       # nobody is there to read it: what is done goes on, and its exit code stands
        sys.stderr = io.StringIO()


def main(argv=None):
    stops, project, code, why = Stops(), None, EXIT_OK, None
    try:
        try:
            try:
                stops.begin()
                args = parse(list(sys.argv[1:] if argv is None else argv))
                project = Project(args.detached)
                (commit_tests if args.only_tests else commit_code)(project, args)
            finally:
                stops.raises = False        # a stop that comes just before this is the first, so it is the only one to come out
        except SystemExit:
            raise
        except BaseException as error:      # noqa: BLE001  (so that the files are spoken of, and a commit not made twice)
            code, why = verdict(error, project)
        if project:
            project.settle()
        if stops.came and not why and not project.made:         # it came while the files were put back
            code, why = 128 + stops.came, "stopped" + NOTHING
        for text in ([why] if why else []) + (project.notes if project else []):
            say(text)
        if project and project.detached:
            told(project)
        return code or (EXIT_NOT_GREEN if project.left else EXIT_OK)
    finally:
        stops.end()
        if project:
            project.close()


def verdict(error, project):
    """(exit code, what to say) of what ended the work."""
    so_far = ", after the commit was made" if project and project.made else NOTHING
    if isinstance(error, Failure):
        return error.code, str(error)
    if isinstance(error, Unreadable):
        return EXIT_NOT_GREEN, str(error) + so_far
    if isinstance(error, (KeyboardInterrupt, Stopped)):
        if project and project.made:
            why = so_far + (", but " + project.against if project.against else "")
        else:       # what was wrong already as it came is not lost
            why = "; %s" % error.__context__ if isinstance(error.__context__, (Failure, Unreadable)) else so_far
        return 128 + getattr(error, "signum", signal.SIGINT), "stopped" + why + (
            "; pytest was ended by a signal, its fixtures not taken down: what its tests had started may still run"
            if getattr(error, "cut_short", False) else "")
    if isinstance(error, OSError):
        return EXIT_NOT_GREEN, "%s: %s%s" % (error.filename or "the project", error.strerror or error, so_far)
    return EXIT_NOT_GREEN, "a fault of its own: %s: %s%s" % (type(error).__name__, error, so_far)
