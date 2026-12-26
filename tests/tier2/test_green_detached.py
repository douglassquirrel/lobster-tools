"""An intentional detached checkout can commit when its tests are green."""
import contextlib
import io
import os
import pathlib
import subprocess
import sys

import pytest
from green_helpers import MARK, Den

TESTS = "tests/test_x.py"
OFF = "import pytest\n\n\ndef test_new():\n    assert f() == 2\n"
WAITS = OFF.replace("def test_new", MARK + "def test_new")
CODE = "def f():\n    return 2\n"
ARGS = ("-m", "f gives two", "code.py", "--", TESTS)
REFUSED = ("commit-green: this project is on no branch now (a commit checked out, or a rebase under way), so the commit "
           "would be on none; nothing is committed\n")
MOVED = "commit-green: the project's branch, or its last commit, is another than when the tests began; nothing is committed\n"
BACK = "commit-green: as they were again: tests/test_x.py\n"
FULL = "0000000000000000000000000000000000000001"
KEEP = f"On no branch: {FULL} (to keep it: git update-ref refs/keep/NAME {FULL})\n"


@pytest.fixture
def den(tmp_path, monkeypatch):
    made = Den(tmp_path, monkeypatch)
    made.toy.branch = ""
    made.write(TESTS, WAITS)
    made.toy.head = made.toy.disk()
    made.write("code.py", CODE)
    return made


def refused(den, *args, code):
    before = den.toy.disk()
    result, out, err = den.run(*args)
    assert (result, out) == (code, ""), (out, err)
    assert den.toy.disk() == before
    assert not any(call[:2] == ["git", "commit"] for call in den.toy.calls)
    return err


def only_git_ran(den):
    assert all(call[0] == "git" for call in den.toy.calls)


def test_green_code_on_no_branch_commits_with_the_marks_off(den):
    den.write("README.md", "more\n")
    code, out, err = den.run("--detached", *ARGS)
    assert (code, err) == (0, "")
    assert den.toy.commits == [("f gives two", {"code.py": CODE.encode(), TESTS: OFF.encode()})]
    assert den.read(TESTS) == OFF
    assert out == ("Committed abc0001 on no branch: f gives two\n  code.py\n  tests/test_x.py\n"
                   "  ruff is clean; 1 test passed\nChanged and not in this commit: README.md\n" + KEEP)


def test_tests_alone_on_no_branch_commit_with_the_marks_on(den):
    den.toy.head[TESTS] = b"import pytest\n"
    den.write(TESTS, OFF)
    den.toy.failing = {"test_new"}
    code, out, err = den.run("--tests", "--detached", "-m", "f gives two", TESTS)
    assert (code, err) == (0, "")
    assert den.toy.commits == [("Tests: f gives two", {TESTS: WAITS.encode()})]
    assert den.read(TESTS) == WAITS
    assert out == ("Committed abc0001 on no branch: Tests: f gives two\n"
                   "  tests/test_x.py: test_new waits for the code: assert 1 == 2\n"
                   "Changed and not in this commit: code.py\n" + KEEP)


def test_red_tests_on_no_branch_leave_the_files_as_found(den):
    den.toy.failing = {"test_new"}
    err = refused(den, "--detached", *ARGS, code=1)
    assert err.startswith("commit-green: 1 of 1 tests failed; nothing is committed:\n")
    assert err.endswith(BACK)
    assert den.toy.commits == []


def test_detached_flag_on_a_branch_is_refused(den):
    den.toy.branch = "topic"
    assert refused(den, "--detached", *ARGS, code=4) == (
        "commit-green: --detached is for a commit checked out on no branch, and this project is on branch topic; nothing is committed\n"
    )
    only_git_ran(den)


def under_way(what):
    return "commit-green: %s is under way here; nothing is committed\n" % what


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize(("name", "directory", "absolute", "what"), [
    ("rebase-merge", True, True, "a rebase"), ("rebase-apply", True, False, "a rebase or git am"),
    ("MERGE_HEAD", False, True, "a merge"), ("CHERRY_PICK_HEAD", False, False, "a cherry-pick"),
    ("REVERT_HEAD", False, True, "a revert"), ("sequencer", True, False, "a cherry-pick or revert of several commits"),
    ("BISECT_LOG", False, False, "a bisect"),
])
def test_an_operation_in_this_worktree_is_refused(den, monkeypatch, name, directory, absolute, what):
    folder = den.top / ".git" / "worktrees" / "linked"
    folder.mkdir(parents=True)
    path = folder / name
    if directory:
        path.mkdir()
    else:
        path.touch()
    den.toy.git_paths[name] = str(path if absolute else path.relative_to(den.top))
    monkeypatch.chdir(den.top / "tests")
    assert refused(den, "--detached", "-m", "f", "../code.py", "--", "test_x.py", code=4) == under_way(what)
    assert ["git", "rev-parse", "--git-path", name] in den.toy.calls
    only_git_ran(den)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_operation_started_during_pytest_is_refused(den):
    den.toy.while_testing = (den.top / ".git" / "rebase-merge").mkdir
    assert refused(den, "--detached", *ARGS, code=4) == under_way("a rebase") + BACK


@pytest.mark.parametrize("change", ["branch", "commit"])
def test_leaving_the_detached_commit_during_pytest_is_refused(den, change):
    def move():
        if change == "branch":
            den.toy.branch = "topic"
        else:
            den.toy.commits.append(("theirs", {}))

    den.toy.while_testing = move
    assert refused(den, "--detached", *ARGS, code=1) == MOVED + BACK


def test_a_missing_test_file_is_refused(den):
    assert refused(den, "--detached", *ARGS[:-1], "tests/test_missing.py", code=2) == (
        "commit-green: there is no tests/test_missing.py, and git knows of none\n"
    )
    only_git_ran(den)


def test_a_dry_run_puts_back_the_files_and_says_it_would_be_on_no_branch(den):
    before = den.toy.disk()
    code, out, err = den.run("--detached", "--dry-run", *ARGS)
    assert (code, err) == (0, BACK)
    assert den.toy.commits == [] and den.toy.disk() == before
    assert out == ("Would commit f gives two\n  code.py\n  tests/test_x.py\n"
                   "  ruff is clean; 1 test passed\nIt would be on no branch.\n")


def test_a_commit_that_differs_from_the_tested_files_still_ends_with_the_full_id(den):
    den.toy.hook = lambda: den.write("code.py", "def f():\n    return 3\n")
    code, out, err = den.run("--detached", *ARGS)
    assert (code, err) == (1, "commit-green: the commit is made, but not as it was tested: code.py differs in it\n")
    assert out == ("Committed abc0001 on no branch: f gives two\n  code.py\n  tests/test_x.py\n"
                   "  ruff is clean; 1 test passed\n" + KEEP)


def test_detach_is_not_an_abbreviation(den):
    assert "unrecognized arguments: --detach" in refused(den, "--detach", *ARGS, code=2)
    assert den.toy.calls == []


# The last line is printed after everything else: a reader that has gone by then is no traceback

class GoneAtTheLast(io.StringIO):
    """A standard output that takes all but the line about no branch, as a pipe cut just before it."""

    def write(self, text):
        if text.startswith(("On no branch:", "It would be on no branch.")):
            raise OSError(32, "Broken pipe")
        return super().write(text)


class Gone(io.StringIO):
    def write(self, text):
        raise OSError(5, "Input/output error")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize(("flags", "commits", "said"), [
    ((), 1, "commit-green: " + KEEP), (("--dry-run",), 0, BACK + "commit-green: It would be on no branch.\n")])
def test_a_reader_gone_before_the_last_line_is_told_on_stderr_and_the_exit_code_stands(den, flags, commits, said):
    err = io.StringIO()
    with contextlib.redirect_stdout(GoneAtTheLast()), contextlib.redirect_stderr(err):
        code = den.main(["--detached", *flags, *ARGS])
    assert (code, len(den.toy.commits), err.getvalue()) == (0, commits, said)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_terminal_gone_as_the_commit_is_said_ends_with_the_commit_made(den):
    said = io.StringIO()
    with contextlib.redirect_stdout(Gone()), contextlib.redirect_stderr(said):
        code = den.main(["--detached", *ARGS])
    assert (code, len(den.toy.commits)) == (1, 1)
    assert said.getvalue() == "commit-green: the project: Input/output error, after the commit was made\ncommit-green: " + KEEP


# A real process: what Python writes out as it ends, and ends with 120 over, is not seen by a test of main()

CHILD = """import sys, types
from lobstertools import green
print("Committed abc0001 on no branch: f")
green.told(types.SimpleNamespace(committed_id="%s", would_commit=False))
sys.exit(1)
""" % FULL


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("gone", ["a pipe whose reader has ended", "closed"])
def test_in_a_real_process_the_id_is_said_on_stderr_and_the_exit_code_stands(gone):
    env = dict(os.environ, PYTHONPATH=str(pathlib.Path(__file__).resolve().parents[2]), PYTHONDONTWRITEBYTECODE="1")
    argv, out = [sys.executable, "-c", CHILD], subprocess.DEVNULL
    if gone == "closed":
        argv = ["/bin/sh", "-c", 'exec "$0" -c "$1" >&-', sys.executable, CHILD]
    else:
        reads, out = os.pipe()
        os.close(reads)
    try:
        done = subprocess.run(argv, env=env, stdout=out, stderr=subprocess.PIPE, text=True, check=False)
    finally:
        if out != subprocess.DEVNULL:
            os.close(out)
    assert (done.returncode, done.stderr) == (1, "commit-green: " + KEEP)
