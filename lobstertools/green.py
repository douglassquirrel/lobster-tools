"""commit-green: a commit that waits for its tests (PLAN.md "`commit-green`").

With --tests, the tests that fail are marked as waiting for the code, and the test files are committed alone. Without, the marks
come off, and the code is committed only when ruff and the tests named pass. Either way only the files named are committed,
as they were when the tests ran, and nothing is pushed; whenever nothing is committed, the files are put back as they were, and
what is said of them is said after that. Programs are started from `start` alone, which takes no other argument list than those
in `allowed`."""
import argparse
import ast
import collections
import contextlib
import fcntl
import io
import os
import platform
import shutil
import signal
import subprocess
import sys
from xml.etree import ElementTree

from lobstertools.cleancopy import LOCAL

PROG = "commit-green"
EXIT_OK, EXIT_NOT_GREEN, EXIT_USAGE, EXIT_MISSING, EXIT_GIT = 0, 1, 2, 3, 4
WAITING = "waiting for the code"
MARK = '@pytest.mark.xfail(strict=True, reason="%s")' % WAITING
IMPORT = "import pytest  # noqa: I001  (commit-green: for the marks)"
FORM = "commit-green -m TEXT FILE... -- TESTS..."
NOTHING = "; nothing is committed"
NO_TESTS = "name at least one file of tests (test_*.py) that is there"
CHANGED = "%s was changed while its tests ran" + NOTHING
# xunit1 gives each test its file and line; no limit on failures, whatever the project's own settings ask
PYTEST = ["-q", "-p", "no:cacheprovider", "-o", "junit_family=xunit1", "--maxfail=0"]
COMMIT = ["git", "commit", "--quiet", "--only", "-m"]
BOM = "\ufeff"
STATUS = ["git", "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all"]      # it takes no lock
IN_COMMIT = ["git", "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--root", "HEAD"]
LITERAL = ":(literal)"      # before a file's name for git: the name is no pattern. A setting for that would reach the hooks too
PASSED, FAILED, WAITS, EARLY, SKIPPED, UNLOADABLE = "passed", "failed", "waits", "early", "skipped", "unloadable"
EXPECTED = "expected to fail"       # by a mark that is not ours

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
                ["git", "symbolic-ref", "--quiet", "--short", "HEAD"], STATUS, IN_COMMIT):
        return True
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


def start(argv, folder, output=None):
    """(exit code, what it printed) of ARGV in FOLDER; with OUTPUT, an open file, that has what it prints. A Ctrl-C at the terminal
    does not reach git: one killed as it writes leaves its lock behind."""
    if not allowed(argv):
        raise ValueError("commit-green runs only its few argument lists, not %r" % (argv,))
    env = {name: value for name, value in os.environ.items() if name not in LOCAL}
    streams = {"stdout": output, "stderr": subprocess.STDOUT} if output else {"capture_output": True}
    try:
        done = subprocess.run(argv, cwd=folder, env=env, check=False,
                              stdin=subprocess.DEVNULL, start_new_session=argv[0] == "git", **streams)
    except OSError as error:
        raise Failure(EXIT_MISSING, "%s cannot be run: %s" % (argv[0], error.strerror)) from None
    said = b"" if output else done.stdout if done.returncode == 0 else done.stdout + done.stderr
    return done.returncode, os.fsdecode(said)


class Stopped(BaseException):
    """A stop: raised where the program is, so that the files are put back on the way out."""

    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


class Stops:
    """SIGINT, SIGTERM and SIGHUP while commit-green works: each raises Stopped or, while `kept_back`, is only noted, for `now` to
    act on. Nothing is written in the handler: with the terminal gone that would raise, in the middle of what is kept from a stop."""
    SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

    def __init__(self):
        self.kept, self.over, self.came = False, False, None
        self.before = {signum: signal.signal(signum, self.handle) for signum in self.SIGNALS}

    def handle(self, signum, frame):
        if self.over:           # it is ending already, and says what it did
            return
        if not self.kept:
            raise Stopped(signum)
        self.came = signum

    @contextlib.contextmanager
    def kept_back(self):
        self.kept, outer = True, self.kept
        try:
            yield
        finally:
            self.kept = outer

    def now(self):
        """Act on a stop that was noted, unless it is still to be kept back."""
        if self.came and not self.kept:
            raise Stopped(self.came)

    def end(self):
        for signum, handler in self.before.items():
            signal.signal(signum, handler)


# A test file's text

def tree_of(path, text):
    """TEXT, of the test file PATH, as `ast` reads it."""
    try:
        return ast.parse(text.removeprefix(BOM))
    except (SyntaxError, ValueError) as error:          # ValueError: bytes that are no UTF-8
        raise Failure(EXIT_NOT_GREEN, "%s cannot be read by the Python that runs commit-green (%s), so no mark can be put in or "
                                      "taken off: %s%s" % (path, platform.python_version(), error, NOTHING)) from None


def functions(node, prefix=""):
    """(name as pytest has it after the file, node) of each function and class in NODE."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            yield prefix + child.name, child
            if isinstance(child, ast.ClassDef):
                yield from functions(child, prefix + child.name + "::")
        elif isinstance(child, (ast.stmt, ast.ExceptHandler)):
            yield from functions(child, prefix)


def first_line(node):
    """The line NODE begins on, its decorators with it, counted from 0."""
    return min([decorator.lineno for decorator in node.decorator_list] + [node.lineno]) - 1


def written(text, node):
    """The lines of TEXT that NODE is, with its decorators."""
    return "\n".join(text.split("\n")[first_line(node):node.end_lineno])


def uses_pytest(tree):
    return any(isinstance(node, ast.Name) and node.id == "pytest" for node in ast.walk(tree))


def marked(path, text, lines):
    """TEXT with the mark above each of LINES (counted from 0), and pytest brought in when its name is not there."""
    body = tree_of(path, text).body
    start_, split = (BOM, text[len(BOM):].split("\n")) if text.startswith(BOM) else ("", text.split("\n"))
    for number in sorted(lines, reverse=True):
        line = split[number]
        indent, end = line[:len(line) - len(line.lstrip())], "\r" if line.endswith("\r") else ""
        split.insert(number, indent + MARK + end)
    if not any(isinstance(node, ast.Import) and any(a.name == "pytest" and not a.asname for a in node.names) for node in body):
        first = 0
        for node in body:       # after the docstring and what must come first of all
            words = isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and node is body[0]
            if not words and not (isinstance(node, ast.ImportFrom) and node.module == "__future__"):
                break
            first = node.end_lineno
        split.insert(first, IMPORT + ("\r" if split[0].endswith("\r") else ""))
    return start_ + "\n".join(split)


def unmarked(path, text, only=("",)):
    """TEXT without our marks on what ONLY names ("": all of it), and, once nothing uses pytest, without the line that brought it
    in for them."""
    if MARK not in text and IMPORT not in text:
        return text
    above = {decorator.lineno for name, node in functions(tree_of(path, text)) for decorator in node.decorator_list
             if any(one in ("", name) or name.startswith(one + "::") for one in only)}
    left = [line for number, line in enumerate(text.split("\n"), 1) if not (number in above and line.strip() == MARK)]
    if not uses_pytest(tree_of(path, "\n".join(left))):
        left = [line for line in left if line.lstrip(BOM).rstrip("\r") != IMPORT]
    return "\n".join(left)


def cases_of(report):
    """The cases in pytest's junit file."""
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
    texts and the lock that lets one commit-green work at a time."""

    def __init__(self, stops):
        self.stops, self.here, self.top, self.made, self.lock = stops, os.getcwd(), None, False, None
        self.notes, self.left = [], False       # what to say of the files put back, and whether one could not be
        code, out = self.git("rev-parse", "--show-toplevel")
        if code:
            raise Failure(EXIT_MISSING, "%s is in no git repository" % self.here)
        self.top = os.path.realpath(out.rstrip("\n"))
        for name in ("pytest", "ruff"):
            if not os.path.exists(self.program(name)):
                raise Failure(EXIT_MISSING, "there is no .venv/bin/%s in %s" % (name, self.top))
        code, out = self.git("symbolic-ref", "--quiet", "--short", "HEAD")
        if code:
            raise Failure(EXIT_GIT, "this project is on no branch now (a commit checked out, or a rebase under way), so the commit "
                                    "would be on none" + NOTHING)
        self.branch = out.strip()
        self.kept = os.path.join(self.top, self.git("rev-parse", "--git-path", PROG)[1].rstrip("\n"))
        self.output = os.path.join(self.kept, "pytest.txt")

    def git(self, *args):
        """(exit code, what it printed) of git ARGS. A stop waits until git has ended."""
        with self.stops.kept_back():
            got = start(["git", *args], self.top or self.here)
        self.stops.now()
        return got

    def alone(self):
        """Take the project's lock, held until `close`."""
        os.makedirs(self.kept, exist_ok=True)
        self.lock = os.open(os.path.join(self.kept, "lock"), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failure(EXIT_NOT_GREEN, "another commit-green is at work in this project" + NOTHING) from None

    def close(self):
        if self.lock is not None:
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

    def test(self, tests):
        """(exit code, cases) of pytest on TESTS; what it prints is kept in the repository's own folder."""
        report = os.path.join(self.kept, "report.xml")
        with open(report, "wb"):        # so that an older run's is never read for this one's
            pass
        try:
            covers = b"--cov" in (self.read("pyproject.toml") or b"") + (self.read("pytest.ini") or b"") + (
                self.read("setup.cfg") or b"") + (self.read("tox.ini") or b"")
            with open(self.output, "wb") as output:
                code, _ = start([self.program("pytest")] + PYTEST + ["--junitxml=" + report] +
                                (["--no-cov"] if covers else []) + tests, self.top, output)
            return code, cases_of(report)
        except ElementTree.ParseError:
            raise Failure(EXIT_NOT_GREEN, "pytest ended with %d and no report; see %s%s" % (code, self.output, NOTHING)) from None

    def all_ran(self, ended, cases, well):
        """Refuse a run without a test, or one that did not end with one of the codes WELL."""
        if not cases or ended not in well:
            raise Failure(EXIT_NOT_GREEN, "%s (pytest ended with %d; see %s)%s" % (
                "the tests did not all run" if cases else "no test ran", ended, self.output, NOTHING))

    def head(self):
        return self.git("rev-parse", "--verify", "--quiet", "HEAD")[1].strip()

    def commit(self, message, files, changed):
        """Commit FILES, by git's word CHANGED; what is to be said against the commit, "" as a rule. Whether it is made is told by
        HEAD, not by git's exit code: git can fail after it."""
        before, new = self.head(), [LITERAL + path for path in files.paths if changed.get(path) == "??"]
        if new:
            code, said = self.git("add", "--intent-to-add", "--", *new)
            if code:
                raise Failure(EXIT_GIT, "git did not commit: %s%s" % (said.strip(), NOTHING))
        files.check()
        code, said = self.git(*COMMIT[1:], message, "--", *(LITERAL + path for path in files.paths))
        self.made = self.head() != before
        if not self.made:
            known = "; git now knows %s as new (git add --intent-to-add)" % ", ".join(name[len(LITERAL):] for name in new) if new else ""
            raise Failure(EXIT_GIT, "git did not commit: %s%s%s" % (said.strip(), NOTHING, known))
        if code:
            return "git ended with %d: %s" % (code, said.strip())
        wrong = self.untested(files)
        return "not as it was tested: " + "; ".join(wrong) if wrong else ""

    def untested(self, files):
        """How the commit just made differs from what was tested: an edit saved at the last moment, or a hook's doing."""
        still, found = self.changed(), []
        for path in files.paths:
            text = self.committed(path)
            if (None if text is None else os.fsencode(text)) != files.now[path] and (
                    path in still or self.read(path) != files.now[path]):       # else git keeps it in a form of its own (line ends)
                found.append("%s differs in it" % path)
        more = sorted({path for path in self.git(*IN_COMMIT[1:])[1].split("\0") if path} - set(files.paths))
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

    def kept(self, path):
        """Where PATH's first text is kept, in case it cannot be put back."""
        return os.path.join(self.project.kept, "first", path)

    def write(self, path, text):
        data = text.encode("utf-8", "surrogateescape")
        if data == self.now[path]:
            return
        if self.project.read(path) != self.now[path]:       # looked at just before, since what is written over is gone
            raise Failure(EXIT_NOT_GREEN, CHANGED % path)
        try:
            if not self.ours[path]:
                os.makedirs(os.path.dirname(self.kept(path)), exist_ok=True)
                with open(self.kept(path), "wb") as handle:
                    handle.write(self.first[path])
            self.ours[path].add(data)
            self.put(path, data)
        except OSError as error:
            raise Failure(EXIT_NOT_GREEN, "%s cannot be written: %s%s" % (path, error.strerror or error, NOTHING)) from None
        self.now[path] = data

    def beside(self, path):
        folder, name = os.path.split(self.project.full(path))
        return os.path.join(folder, ".%s.%s" % (name, PROG))

    def put(self, path, data):
        """PATH with DATA in it, whole: written beside it and renamed into place."""
        with open(self.beside(path), "wb") as handle:
            handle.write(data)
        shutil.copymode(self.project.full(path), self.beside(path))
        os.replace(self.beside(path), self.project.full(path))

    def check(self):
        """Refuse when a file is not what the tests ran on."""
        for path in self.paths:
            if self.project.read(path) != self.now[path]:
                raise Failure(EXIT_NOT_GREEN, CHANGED % path)

    def put_back(self):
        """Each file as it was first, but for one that somebody has changed since. What to say of them, and whether one is not."""
        back, left, over = [], [], []
        for path in (path for path in self.paths if self.ours[path]):
            try:
                there = self.project.read(path)
                if there in self.ours[path]:
                    self.put(path, self.first[path])
                    back.append(path)
                elif there != self.first[path]:
                    left.append("%s was changed meanwhile and is left as it is now, so look at its marks: as it was, it is in %s"
                                % (path, self.kept(path)))
            except OSError as error:
                left.append("%s could not be put back (%s): as it was, it is in %s" % (path, error.strerror or error, self.kept(path)))
            if os.path.lexists(self.beside(path)):
                over.append("left over, and of no more use: %s" % self.beside(path))
        return (["as they were again: %s" % ", ".join(back)] if back else []) + left + over, bool(left)


@contextlib.contextmanager
def held(project, paths):
    """The files of a commit; put back as they were unless it is made."""
    project.alone()
    files = Files(project, paths)
    try:
        yield files
    finally:
        if not project.made:
            with project.stops.kept_back():
                project.notes, project.left = files.put_back()


# The two forms

def is_test(path):
    return os.path.basename(path).startswith("test_") and path.endswith(".py")


def commit_tests(project, args):
    paths = unique(project.path(name) for name in args.files)
    for path in paths:
        if not is_test(path) and os.path.basename(path) != "conftest.py" and "tests" not in path.split(os.sep)[:-1]:
            raise Failure(EXIT_USAGE, "%s is not among the tests: --tests commits tests alone; the code goes with %s"
                          % (path, FORM))
    message = args.message if args.message.startswith("Tests:") else "Tests: " + args.message
    with held(project, paths) as files:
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
            raise Failure(EXIT_NOT_GREEN, "%s cannot be loaded: %s (all of it in %s): what the code does not have yet is "
                                          "imported inside the test%s" % (case.file, case.said, project.output, NOTHING))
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


def tests_in(path, text):
    """{name: its lines, word for word} of each function and class in TEXT, of the test file PATH."""
    return {name: written(text, node) for name, node in functions(tree_of(path, text))}


def commit_code(project, args):
    named = []
    for given in args.tests:
        name, _, only = given.partition("::")
        if only.endswith("]"):
            raise Failure(EXIT_USAGE, "%s is one case of a test, and its mark is on them all: name it without the [...]" % given)
        named.append((project.path(name), only))
        if not is_test(named[-1][0]):
            raise Failure(EXIT_USAGE, "%s is not a file of tests (test_*.py)" % named[-1][0])
    code = [project.path(name) for name in args.files]
    for path in code:
        if is_test(path) and path not in [one for one, _ in named] and os.path.lexists(project.full(path)):
            raise Failure(EXIT_USAGE, "%s is a file of tests: name it after the --, so that it is run" % path)
    paths = unique(code + [path for path, _ in named])
    with held(project, paths) as files:
        named = [(path, only) for path, only in unique(named) if files.first[path] is not None]
        if not named:
            raise Failure(EXIT_USAGE, NO_TESTS)
        for path in unique(path for path, _ in named):
            files.write(path, unmarked(path, files.text(path), [only for one, only in named if one == path]))
        unchanged(project, paths)
        ended, said = start([project.program("ruff"), "check", "."], project.top)
        if ended:
            raise Failure(EXIT_NOT_GREEN, "ruff is not clean%s:\n%s"
                          % (NOTHING, "\n".join("  " + line for line in said.strip().split("\n")[:40])))
        ended, cases = project.test([path + ("::" + only if only else "") for path, only in named])
        green(project, named, ended, cases)
        return finish(project, files, args, args.message, paths + ["ruff is clean; " + counted(cases)] + in_part(named))


def green(project, named, ended, cases):
    """Refuse unless every test ran and none failed, none waits for code still, and each item NAMED has one that passed."""
    bad = [case for case in cases if case.outcome in (FAILED, EARLY, UNLOADABLE)]
    if bad:
        raise Failure(EXIT_NOT_GREEN, "%d of %d tests failed%s:\n%s\nAll of it: %s"
                      % (len(bad), len(cases), NOTHING, listed(bad), project.output))
    project.all_ran(ended, cases, well=(0,))
    for case in cases:
        if case.outcome == WAITS:
            raise Failure(EXIT_NOT_GREEN, "%s: %s still waits for the code: its mark is not as commit-green writes it, so take it off by "
                                          "hand%s" % (case.file, case.function, NOTHING))
    for path, only in named:
        if not any(case.outcome == PASSED and is_of(path, only, case) for case in cases):
            raise Failure(EXIT_NOT_GREEN, "no test of %s passed: skipped, left out by the project's settings, or not there (see %s)%s"
                          % (path + ("::" + only if only else ""), project.output, NOTHING))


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
    if not set(paths) & set(project.changed()):
        raise Failure(EXIT_USAGE, "none of the files named has changed since the last commit")


def finish(project, files, args, message, lines):
    """Commit the files, still as they were tested, and say what was done and what was left out."""
    files.check()
    changed = project.changed()
    unchanged(project, files.paths)
    subject, against = message.split("\n")[0], ""
    if args.dry_run:
        print("Would commit %s" % subject)
    else:
        with project.stops.kept_back():
            against = project.commit(message, files, changed)
            print("Committed %s on %s: %s" % (project.git("rev-parse", "--short", "HEAD")[1].strip(), project.branch, subject))
    for line in lines:
        print("  " + line)
    others = sorted(set(changed) - set(files.paths))
    if others:
        print("Changed and not in this commit: %s" % ", ".join(others))
    if against:
        raise Failure(EXIT_NOT_GREEN, "the commit is made, but " + against)
    return EXIT_OK


def listed(cases):
    return "\n".join("  %s: %s: %s" % (case.file, case.function, case.said) for case in cases)


def unique(items):
    return list(dict.fromkeys(items))


# The command line

def parse(argv):
    parser = argparse.ArgumentParser(
        prog=PROG, allow_abbrev=False, usage="%(prog)s [-h] [--dry-run] -m TEXT FILE... -- TESTS...\n"
        "       %(prog)s [-h] [--dry-run] --tests -m TEXT FILE...",
        description="Commit FILEs and TESTS only if ruff is clean and the TESTS pass, their marks of waiting for the code taken "
                    "off first. With --tests: mark the tests that fail as waiting for the code, and commit the test files "
                    "alone. It commits only the files named, and never pushes. It cannot say whether the tests named are "
                    "the right ones: the whole suite still has to run.")
    parser.add_argument("--tests", action="store_true", dest="only_tests",
                        help="commit test files alone, those tests that fail marked as waiting for the code")
    parser.add_argument("-m", dest="message", metavar="TEXT", required=True, help="the commit's message")
    parser.add_argument("--dry-run", action="store_true", help="do all but the commit, and put the files back as they were")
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


def say(text):
    try:
        sys.stderr.write("%s: %s\n" % (PROG, text))
        sys.stderr.flush()
    except (OSError, ValueError):       # nobody is there to read it: what is done goes on, and its exit code stands
        sys.stderr = io.StringIO()


def main(argv=None):
    stops, project = Stops(), None
    try:
        try:
            args = parse(list(sys.argv[1:] if argv is None else argv))
            project = Project(stops)
            code, why = (commit_tests if args.only_tests else commit_code)(project, args), None
            stops.now()
        except SystemExit:
            raise
        except BaseException as error:      # noqa: BLE001  (so that the files are spoken of, and a commit not made twice)
            stops.over = True
            code, why = verdict(error, project)
        stops.over = True
        for text in ([why] if why else []) + (project.notes if project else []):
            say(text)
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
    if isinstance(error, (KeyboardInterrupt, Stopped)):
        return 128 + getattr(error, "signum", signal.SIGINT), "stopped" + so_far
    if isinstance(error, OSError):
        return EXIT_NOT_GREEN, "%s: %s%s" % (error.filename or "the project", error.strerror or error, so_far)
    return EXIT_NOT_GREEN, "a fault of its own: %s: %s%s" % (type(error).__name__, error, so_far)
