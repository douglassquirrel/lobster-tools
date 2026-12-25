"""commit-green: a commit that waits for its tests (PLAN.md "`commit-green`").

With --tests, the tests that fail are marked as waiting for the code, and the test files are committed alone. Without, the marks
come off, and the code is committed only when ruff and the tests named pass. Either way only the files named are committed,
as they were when the tests ran, and nothing is pushed; whenever nothing is committed, the marks are put back as they were.
Programs are started from `start` alone, which takes no other argument list than those in `allowed`."""
import argparse
import ast
import collections
import contextlib
import os
import signal
import subprocess
import sys
from xml.etree import ElementTree

PROG = "commit-green"
EXIT_OK, EXIT_NOT_GREEN, EXIT_USAGE, EXIT_MISSING, EXIT_GIT = 0, 1, 2, 3, 4
MARK = '@pytest.mark.xfail(strict=True, reason="waiting for the code")'
IMPORT = "import pytest  # noqa: I001  (commit-green: for the marks)"
FORM = "commit-green -m TEXT FILE... -- TESTS..."
NOTHING = "; nothing is committed"
PYTEST = ["-q", "-p", "no:cacheprovider", "-o", "junit_family=xunit1"]      # xunit1 gives each test its file and line
COMMIT = ["git", "commit", "--quiet", "--only", "-m"]
MISLEADING = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX")
PASSED, FAILED, WAITS, EARLY, SKIPPED, UNLOADABLE = "passed", "failed", "waits", "early", "skipped", "unloadable"

Case = collections.namedtuple("Case", "file function line outcome said")


class Failure(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


# The programs

def allowed(argv):
    """Whether ARGV is one of the argument lists commit-green runs."""
    if argv in (["git", "rev-parse", "--show-toplevel"], ["git", "rev-parse", "--short", "HEAD"],
                ["git", "rev-parse", "--git-path", PROG], ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"]):
        return True
    if argv[:4] == ["git", "add", "--intent-to-add", "--"]:
        return len(argv) > 4
    if argv[:5] == COMMIT:
        return len(argv) > 7 and argv[6] == "--"
    if argv and argv[0].endswith("/.venv/bin/ruff"):
        return argv[1:] == ["check", "."]
    return bool(argv) and argv[0].endswith("/.venv/bin/pytest") and argv[1:6] == PYTEST and len(argv) > 7 and (
        argv[6].startswith("--junitxml=/") and not [word for word in argv[7:] if word[:1] == "-" and word != "--no-cov"])


def start(argv, folder, output=None):
    """(exit code, what it printed) of ARGV in FOLDER; with OUTPUT, an open file, that has what it prints."""
    if not allowed(argv):
        raise ValueError("commit-green runs only its few argument lists, not %r" % (argv,))
    env = {name: value for name, value in os.environ.items() if name not in MISLEADING}
    streams = {"stdout": output, "stderr": subprocess.STDOUT} if output else {"capture_output": True}
    try:
        done = subprocess.run(argv, cwd=folder, env=env, check=False, stdin=subprocess.DEVNULL, **streams)
    except OSError as error:
        raise Failure(EXIT_MISSING, "%s cannot be run: %s" % (argv[0], error.strerror)) from None
    said = b"" if output else done.stdout if done.returncode == 0 else done.stderr or done.stdout
    return done.returncode, os.fsdecode(said)


# A test file's text

def marked(text, lines):
    """TEXT with the mark above each of LINES (counted from 0), and pytest brought in when its name is not there."""
    split = text.split("\n")
    for number in sorted(lines, reverse=True):
        line = split[number]
        indent, end = line[:len(line) - len(line.lstrip())], "\r" if line.endswith("\r") else ""
        split.insert(number, indent + MARK + end)
    body = ast.parse(text).body
    if not any(isinstance(node, ast.Import) and any(a.name == "pytest" and not a.asname for a in node.names) for node in body):
        first = 0
        for node in body:       # after the docstring and what must come first of all
            words = isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and node is body[0]
            if not words and not (isinstance(node, ast.ImportFrom) and node.module == "__future__"):
                break
            first = node.end_lineno
        split.insert(first, IMPORT + ("\r" if split[0].endswith("\r") else ""))
    return "\n".join(split)


def unmarked(text):
    """TEXT without our marks, and without the line that brought pytest in for them."""
    try:
        above = {d.lineno for node in ast.walk(ast.parse(text)) for d in getattr(node, "decorator_list", [])}
    except SyntaxError:
        return text             # ruff says what is wrong with it
    return "\n".join(line for number, line in enumerate(text.split("\n"), 1)
                     if line.rstrip("\r") != IMPORT and not (number in above and line.strip() == MARK))


def cases_of(report):
    """The cases in pytest's junit file."""
    found = []
    for case in ElementTree.parse(report).getroot().iter("testcase"):
        line, inside = case.get("line"), {child.tag: child for child in case}
        bad = inside.get("failure", inside.get("error"))
        said = (bad.get("message") or "").strip().split("\n")[0] if bad is not None else ""
        if bad is not None:
            outcome = (UNLOADABLE if said == "collection failure" else EARLY if said.startswith("[XPASS(strict)]") else FAILED)
        elif "skipped" in inside:
            outcome = WAITS if inside["skipped"].get("type") == "pytest.xfail" else SKIPPED
        else:
            outcome = PASSED
        found.append(Case(case.get("file"), case.get("name").split("[")[0], int(line) if line else None, outcome, said))
    return found


# The project

class Project:
    def __init__(self):
        self.here = os.getcwd()
        code, out = start(["git", "rev-parse", "--show-toplevel"], self.here)
        if code:
            raise Failure(EXIT_MISSING, "%s is in no git repository" % self.here)
        self.top = os.path.realpath(out.rstrip("\n"))
        for name in ("pytest", "ruff"):
            if not os.path.exists(self.program(name)):
                raise Failure(EXIT_MISSING, "there is no .venv/bin/%s in %s" % (name, self.top))
        self.kept = os.path.join(self.top, start(["git", "rev-parse", "--git-path", PROG], self.top)[1].rstrip("\n"))
        self.output = os.path.join(self.kept, "pytest.txt")

    def program(self, name):
        return os.path.join(self.top, ".venv", "bin", name)

    def changed(self):
        """{path: git's two letters} of every file that differs from the last commit."""
        code, out = start(["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"], self.top)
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
        if not os.path.lexists(full) and path not in self.changed():
            raise Failure(EXIT_USAGE, "there is no %s, and git knows of none" % name)
        return path

    def read(self, path):
        try:
            with open(os.path.join(self.top, path), "rb") as handle:
                return handle.read()
        except FileNotFoundError:
            return None

    def test(self, tests):
        """(exit code, cases) of pytest on TESTS; what it prints is kept in the repository's own folder."""
        os.makedirs(self.kept, exist_ok=True)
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

    def commit(self, message, paths):
        new = [path for path, letters in self.changed().items() if letters == "??" and path in paths]
        for argv in ([["git", "add", "--intent-to-add", "--"] + new] if new else []) + [COMMIT + [message, "--"] + paths]:
            code, said = start(argv, self.top)
            if code:
                raise Failure(EXIT_GIT, "git did not commit: %s" % said.strip())
        return start(["git", "rev-parse", "--short", "HEAD"], self.top)[1].strip()


class Files:
    """The files to be committed: what they held when they were first read, and what they are to hold at the commit."""

    def __init__(self, project, paths):
        self.project, self.paths = project, paths
        self.first = {path: project.read(path) for path in paths}
        self.now = dict(self.first)

    def text(self, path):
        return self.now[path].decode("utf-8", "surrogateescape")

    def write(self, path, text):
        data = text.encode("utf-8", "surrogateescape")
        if data != self.now[path]:
            with open(os.path.join(self.project.top, path), "wb") as handle:
                handle.write(data)
            self.now[path] = data

    def check(self):
        """Refuse when a file is not what the tests ran on."""
        for path in self.paths:
            if self.project.read(path) != self.now[path]:
                raise Failure(EXIT_NOT_GREEN, "%s was changed while its tests ran%s" % (path, NOTHING))

    def put_back(self):
        """Each file as it was first, but for one that somebody has changed since."""
        for path in self.paths:
            if self.now[path] != self.first[path] and self.project.read(path) == self.now[path]:
                self.write(path, self.first[path].decode("utf-8", "surrogateescape"))


@contextlib.contextmanager
def held(project, paths):
    """The files of a commit; put back as they were unless `done` is set."""
    files = Files(project, paths)
    files.done = False
    try:
        yield files
    finally:
        if not files.done:
            files.put_back()


# The two forms

def is_test(path):
    return os.path.basename(path).startswith("test_") and path.endswith(".py")


def commit_tests(project, args):
    paths = unique(project.path(name) for name in args.files)
    for path in paths:
        if not is_test(path) and os.path.basename(path) != "conftest.py" and "tests" not in path.split(os.sep)[:-1]:
            raise Failure(EXIT_USAGE, "%s is not among the tests: --tests commits tests alone; the code goes with %s"
                          % (path, FORM))
    tests = [path for path in paths if is_test(path)]
    if not tests:
        raise Failure(EXIT_USAGE, "name at least one file of tests (test_*.py)")
    message = args.message if args.message.startswith("Tests:") else "Tests: " + args.message
    with held(project, paths) as files:
        _, cases = project.test(tests)
        files.check()
        failing, waiting = to_mark(project, cases)
        for path in failing:
            files.write(path, marked(files.text(path), failing[path]))
        if failing:
            _, cases = project.test(tests)
            still = [case for case in cases if case.outcome not in (PASSED, WAITS, SKIPPED)]
            if still:
                raise Failure(EXIT_NOT_GREEN, "with the marks on, these do not wait as they should%s, and the files are as "
                                              "they were:\n%s" % (NOTHING, listed(still)))
        return finish(project, files, args, message,
                      ["%s: %s waits for the code" % names for names in sorted(waiting)])


def to_mark(project, cases):
    """({file: lines to put a mark above}, {(file, function) that will wait}) by the first run, or a refusal."""
    for case in cases:
        if case.outcome == UNLOADABLE:
            raise Failure(EXIT_NOT_GREEN, "%s cannot be loaded: %s (all of it in %s): what the code does not have yet is "
                                          "imported inside the test%s" % (case.file, case.said, project.output, NOTHING))
        if case.outcome == EARLY:
            raise Failure(EXIT_NOT_GREEN, "%s: %s is marked as waiting, and passes already: take its mark off%s"
                          % (case.file, case.function, NOTHING))
    outcomes = collections.defaultdict(set)
    for case in cases:
        outcomes[case.file, case.function, case.line].add(case.outcome)
    failing, waiting = collections.defaultdict(set), set()
    for (path, function, line), seen in outcomes.items():
        if FAILED in seen and PASSED in seen:
            raise Failure(EXIT_NOT_GREEN, "%s: some cases of %s pass and some fail, and a mark takes them all: split it%s"
                          % (path, function, NOTHING))
        if FAILED in seen:
            failing[path].add(line)
        if seen & {FAILED, WAITS}:
            waiting.add((path, function))
    if not waiting:
        raise Failure(EXIT_NOT_GREEN, "every test passes already, so none waits for code" + NOTHING)
    return failing, waiting


def commit_code(project, args):
    named = [(project.path(name.partition("::")[0]), name.partition("::")[2]) for name in args.tests]
    for path, _ in named:
        if not is_test(path):
            raise Failure(EXIT_USAGE, "%s is not a file of tests (test_*.py)" % path)
    code = unique(project.path(name) for name in args.files)
    paths = unique(code + [path for path, _ in named])
    with held(project, paths) as files:
        for path in unique(path for path, _ in named):
            files.write(path, unmarked(files.text(path)))
        unchanged(project, paths)
        ended, said = start([project.program("ruff"), "check", "."], project.top)
        if ended:
            raise Failure(EXIT_NOT_GREEN, "ruff is not clean%s, and the marks are back:\n%s"
                          % (NOTHING, "\n".join("  " + line for line in said.strip().split("\n")[:40])))
        ended, cases = project.test(unique(path + ("::" + only if only else "") for path, only in named))
        bad = [case for case in cases if case.outcome in (FAILED, EARLY, UNLOADABLE)]
        passed = sum(case.outcome == PASSED for case in cases)
        if bad:
            raise Failure(EXIT_NOT_GREEN, "%d of %d tests failed%s, and the marks are back:\n%s\nAll of it: %s"
                          % (len(bad), len(cases), NOTHING, listed(bad), project.output))
        if ended or not passed:
            raise Failure(EXIT_NOT_GREEN, "%s (pytest ended with %d; see %s)%s, and the marks are back" % (
                "no test failed" if passed else "no test ran", ended, project.output, NOTHING))
        return finish(project, files, args, args.message,
                      paths + ["ruff is clean; %d test%s passed" % (passed, "" if passed == 1 else "s")])


def unchanged(project, paths):
    if not set(paths) & set(project.changed()):
        raise Failure(EXIT_USAGE, "none of the files named has changed since the last commit")


def finish(project, files, args, message, lines):
    """Commit the files, still as they were tested, and say what was done and what was left out."""
    files.check()
    changed = project.changed()
    unchanged(project, files.paths)
    subject = message.split("\n")[0]
    if args.dry_run:
        print("Would commit %s" % subject)
    else:
        made = project.commit(message, files.paths)
        files.done = True
        print("Committed %s %s" % (made, subject))
    for line in lines:
        print("  " + line)
    others = sorted(set(changed) - set(files.paths))
    if others:
        print("Changed and not in this commit: %s" % ", ".join(others))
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


class Stopped(BaseException):
    """SIGTERM: raised where the program is, so that the files are put back on the way out."""


def stopped(signum, frame):
    raise Stopped


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    before = signal.signal(signal.SIGTERM, stopped)
    try:
        args = parse(argv)
        return (commit_tests if args.only_tests else commit_code)(Project(), args)
    except Failure as failure:
        sys.stderr.write("%s: %s\n" % (PROG, failure))
        return failure.code
    except (KeyboardInterrupt, Stopped) as stop:
        sys.stderr.write("%s: stopped%s\n" % (PROG, NOTHING))
        return 128 + (signal.SIGTERM if isinstance(stop, Stopped) else signal.SIGINT)
    except OSError as error:
        sys.stderr.write("%s: %s: %s%s\n" % (PROG, error.filename or "the project", error.strerror or error, NOTHING))
        return EXIT_NOT_GREEN
    finally:
        signal.signal(signal.SIGTERM, before)
