"""session-check end: code committed before its tests (Request 60; PLAN.md "`session-check end`
lists code committed before its tests"; "Settled" 93).

The pure part: what `git log` printed, read into commits; what each path is (a test, code, or
neither); what a code commit did to its tests; and which code commits came after a commit of their
tests. It runs nothing: check.py asks git, through run_git, with the arguments made here.
"""
import calendar
import re
import time
from collections import namedtuple

Change = namedtuple("Change", "path mode removed added")     # one file of a commit
Commit = namedtuple("Commit", "hash parents subject changes")

LOG_FORMAT = "--format=%x01%H%x01%P%x01%s"
LOOK_BACK = "200"

ADDED = "tests added in the same commit"
CHANGED = "tests changed in the same commit"
NO_TESTS = "no test commit before it"

HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
TEST_BEGINS = re.compile(r"\s*(?:(?:async\s+)?def\s+test_|class\s+Test)")
MARK_BEGINS = ("@pytest.mark.", "pytestmark")
ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def after(date):
    """The second after DATE (a handover's `Date:`, 2026-12-10T18:35:05Z): git log --since keeps a
    commit made in the very second it is given. A date not in that form is given back as it is."""
    try:
        seconds = calendar.timegm(time.strptime(date, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return date
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds + 1))


def window_args(start):
    """`git log` for the run of commits, oldest first, with each file's mode and its lines."""
    return (["log"] + list(start) + ["--reverse", LOG_FORMAT, "--raw", "-p", "--no-renames",
                                     "--no-color", "--no-ext-diff", "-U0", "--"])


def earlier_args(base):
    """`git log` for the commits before the run, newest first, files only."""
    return ["log", LOG_FORMAT, "--raw", "--no-renames", "--no-color", "-n", LOOK_BACK, base, "--"]


def unquote(path):
    """A path as git wrote it: in double quotes, with C escapes and octal bytes, when it holds
    anything but plain printable ASCII."""
    if len(path) < 2 or not (path.startswith('"') and path.endswith('"')):
        return path
    out, text, i = bytearray(), path[1:-1], 0
    while i < len(text):
        char = text[i]
        if char != "\\" or i + 1 == len(text):
            out += char.encode("utf-8")
            i += 1
        elif text[i + 1] in ESCAPES:
            out.append(ESCAPES[text[i + 1]])
            i += 2
        else:
            out.append(int(text[i + 1:i + 4], 8) & 0xFF)
            i += 4
    return out.decode("utf-8", "replace")


def parse_log(data):
    """The commits in DATA, as git printed them with window_args or earlier_args. Each file is
    taken from its `--raw` line; the lines of its patch are counted from each hunk's header, so a
    line taken away that begins with dashes is never read as a header."""
    commits, files, minus, plus = [], -1, 0, 0
    for line in data.decode("utf-8", "replace").split("\n"):
        if minus or plus:
            change = commits[-1].changes[files]
            if line.startswith("-") and minus:
                change.removed.append(line[1:])
                minus -= 1
                continue
            if line.startswith("+") and plus:
                change.added.append(line[1:])
                plus -= 1
                continue
            minus = plus = 0                    # a hunk shorter than its header said
        if line.startswith("\x01"):
            sha, parents, subject = (line[1:].split("\x01", 2) + ["", ""])[:3]
            commits.append(Commit(sha, parents.split(), subject, []))
            files = -1
        elif not commits:
            continue
        elif line.startswith(":") and "\t" in line:
            meta, path = line.split("\t", 1)
            fields = meta[1:].split()
            mode = fields[1] if fields[1] != "000000" else fields[0]
            commits[-1].changes.append(Change(unquote(path), mode, [], []))
        elif line.startswith("diff --git "):
            files += 1
        elif line.startswith("@@ ") and 0 <= files < len(commits[-1].changes):
            hunk = HUNK.match(line)
            if hunk:
                minus = int(hunk.group(1)) if hunk.group(1) is not None else 1
                plus = int(hunk.group(2)) if hunk.group(2) is not None else 1
    return commits


def path_kind(path, mode):
    """test: under a folder tests or test, or a file test_*.py, *_test.py, conftest.py; code: any
    other .py file, or an executable at the top of the repository; neither: the rest."""
    parts = path.split("/")
    name = parts[-1]
    if (any(part in ("tests", "test") for part in parts[:-1]) or name == "conftest.py"
            or (name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")))):
        return "test"
    if name.endswith(".py") or (len(parts) == 1 and mode == "100755"):
        return "code"
    return "neither"


def depth(line):
    return (sum(line.count(c) for c in "([{") - sum(line.count(c) for c in ")]}"))


def marks_only(removed):
    """Whether the lines taken away are only pytest marks (with the lines that continue one),
    blank lines and `import pytest`."""
    open_ = 0
    for line in removed:
        text = line.strip()
        if open_ > 0:
            open_ = max(0, open_ + depth(text))
        elif text.startswith(MARK_BEGINS):
            open_ = max(0, depth(text))
        elif text and text != "import pytest":
            return False
    return True


def change_to_tests(changes):
    """What a commit did to its tests beyond taking marks off: ADDED, CHANGED, or None."""
    tests = [c for c in changes if path_kind(c.path, c.mode) == "test"]
    if any(TEST_BEGINS.match(line) for c in tests for line in c.added):
        return ADDED
    if any(line.strip() for c in tests for line in c.added):
        return CHANGED
    if not all(marks_only(c.removed) for c in tests):
        return CHANGED
    return None


def kinds(commit):
    return {path_kind(c.path, c.mode) for c in commit.changes}


def judge(commits, tests_before):
    """(commit, why or None) for each code commit in COMMITS, oldest first. TESTS_BEFORE: whether
    a test commit came after the last code commit before the run. Merges are passed over."""
    found, tests = [], tests_before
    for commit in commits:
        if len(commit.parents) > 1:
            continue
        here = kinds(commit)
        if "code" in here:
            found.append((commit, change_to_tests(commit.changes)
                          or (None if tests else NO_TESTS)))
            tests = False
        elif "test" in here:
            tests = True
    return found


def first_that_counts(commits):
    for commit in commits:
        if len(commit.parents) > 1:
            continue
        here = kinds(commit)
        if "code" in here:
            return "code"
        if "test" in here:
            return "test"
    return None


def needs_earlier(commits):
    """Whether the run (oldest first) has a code commit before any test commit."""
    return first_that_counts(commits) == "code"


def tests_came_last(commits):
    """Whether, in the history before the run (newest first), a test commit came after the last
    code commit."""
    return first_that_counts(commits) == "test"


def part(label, judged, since):
    """The lines to tell, one for each code commit out of order, and the one fact."""
    tell = ["git, %s: code committed before its tests (%s): %s %s"
            % (label, why, commit.hash[:7], commit.subject) for commit, why in judged if why]
    if not judged:
        return tell, "git, %s: no code commits %s" % (label, since)
    good = sum(1 for _, why in judged if not why)
    return tell, "git, %s: %d code commit%s in order %s" % (label, good,
                                                           "" if good == 1 else "s", since)
