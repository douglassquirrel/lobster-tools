"""commit-green: what a fresh reading of 37f7c76 found (gardener, 25 December 2026; the numbers are the reading's)."""
import fcntl
import os
import signal

import pytest
from green_helpers import MARK, Den

TESTS = "tests/test_x.py"
OLD = "import pytest\n\n\ndef test_old():\n    pass\n"
NEW = OLD + "\n\ndef test_new():\n    assert f() == 2\n"
TWO = OLD + "\n\n" + MARK + "def test_a():\n    pass\n\n\nclass TestB:\n    " + MARK + "    def test_b(self):\n        pass\n"
IMPORT = "import pytest  # noqa: I001  (commit-green: for the marks)\n"


@pytest.fixture
def den(tmp_path, monkeypatch):
    made = Den(tmp_path, monkeypatch)
    made.toy.head = made.toy.disk()
    made.write("code.py", "def f():\n    return 2\n")
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)       # a SIGHUP that is not caught would end the whole suite
    yield made
    signal.signal(signal.SIGHUP, before)


def committed(den, text):
    """The test file, as TEXT, is in the last commit."""
    den.write(TESTS, text)
    den.toy.head[TESTS] = text.encode()


def refused(den, *argv, code=1):
    before = den.snapshot()
    got, out, err = den.run(*argv)
    assert (got, den.toy.commits) == (code, []), (out, err)
    assert den.snapshot() == before
    return err


# 1. Only the marks of the test named come off

@pytest.mark.parametrize(("only", "stays"), [("test_a", "test_b"), ("TestB::test_b", "test_a"), ("TestB", "test_a")])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_naming_one_test_takes_off_its_mark_alone(den, only, stays):
    committed(den, TWO)
    den.toy.failing = {stays}
    code, out, err = den.run("-m", "one", "code.py", "--", "%s::%s" % (TESTS, only))
    assert code == 0, err
    text = den.read(TESTS)
    assert text.count(MARK) == 1
    assert text.split(MARK)[1].lstrip().startswith("def %s(" % stays)
    assert "1 test passed" in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_case_of_a_test_cannot_be_named(den):
    committed(den, TWO)
    assert refused(den, "-m", "one", "code.py", "--", TESTS + "::test_a[1]", code=2) == (
        "commit-green: tests/test_x.py::test_a[1] is one case of a test, and its mark is on them all: name it without the [...]\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_line_that_brought_pytest_stays_while_something_uses_it(den):
    committed(den, IMPORT + TWO[len("import pytest\n"):])
    den.toy.failing = {"test_b"}
    assert den.run("-m", "one", "code.py", "--", TESTS + "::test_a")[0] == 0
    assert den.read(TESTS).startswith(IMPORT)
    used = IMPORT + "\n\n" + MARK + "def test_a():\n    with pytest.raises(ValueError):\n        f()\n"
    committed(den, used)
    den.write("code.py", "again\n")
    assert den.run("-m", "one", "code.py", "--", TESTS)[0] == 0
    assert den.read(TESTS) == used.replace(MARK, "")


# 2. A test file is never left cut short

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_full_disk_leaves_the_test_file_whole(den, monkeypatch):
    committed(den, TWO)
    real = open

    def full(path, how="r", *more, **options):
        if how == "wb" and "test_x.py" in str(path) and ".git" not in str(path):
            real(path, how).close()                 # it is made, and emptied, before anything is written
            raise OSError(28, "No space left on device", str(path))
        return real(path, how, *more, **options)

    monkeypatch.setattr("builtins.open", full)
    code, _, err = den.run("-m", "f", "code.py", "--", TESTS)
    monkeypatch.undo()
    assert code == 1 and den.read(TESTS) == TWO
    assert err.startswith("commit-green: tests/test_x.py cannot be written: No space left on device; nothing is committed\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_first_text_is_kept_and_named_when_a_file_cannot_be_put_back(den, monkeypatch):
    committed(den, TWO)
    den.toy.failing = {"test_a"}
    real = os.replace
    done = []

    def once(one, other):
        done.append(other)
        if len(done) > 1:
            raise OSError(28, "No space left on device")
        real(one, other)

    monkeypatch.setattr("os.replace", once)
    code, _, err = den.run("-m", "f", "code.py", "--", TESTS)
    kept = den.top / ".git" / "commit-green" / "first" / "tests" / "test_x.py"
    assert code == 1 and kept.read_text() == TWO
    assert err.endswith("commit-green: tests/test_x.py could not be put back (No space left on device): as it was, it is in %s\n" % kept)


def test_a_file_keeps_its_rights_and_nothing_is_left_beside_it(den):
    committed(den, TWO)
    (den.top / TESTS).chmod(0o640)
    assert den.run("-m", "f", "code.py", "--", TESTS)[0] == 0
    assert (den.top / TESTS).stat().st_mode & 0o777 == 0o640
    assert os.listdir(den.top / "tests") == ["test_x.py"]


# 3. Why a test fails is said, and what was green in the last commit is not marked

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_reason_of_each_failure_is_said_and_one_in_the_set_up_apart(den):
    den.write(TESTS, NEW + "\n\ndef test_wet():\n    pass\n\n\n" + MARK + "def test_before():\n    pass\n")
    den.toy.failing, den.toy.in_setup = {"test_new", "test_before"}, {"test_wet"}
    code, out, err = den.run("--tests", "-m", "f", TESTS)
    assert code == 0, err
    assert out.splitlines()[1:4] == [
        "  tests/test_x.py: test_before waits for the code, marked before",
        "  tests/test_x.py: test_new waits for the code: assert 1 == 2",
        '  tests/test_x.py: test_wet waits for the code, failing before it begins: failed on setup with "NameError: x"']


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_that_is_as_in_the_last_commit_and_fails_is_not_marked(den):
    den.write(TESTS, NEW)
    den.toy.failing = {"test_old", "test_new"}
    assert refused(den, "--tests", "-m", "f", TESTS) == (
        "commit-green: tests/test_x.py: test_old is as it was in the last commit, without a mark, and fails now: assert 1 == 2. Something "
        "broke it; mend that, or take it back, before the new tests are committed; nothing is committed\n")


def test_an_old_test_that_was_rewritten_may_wait(den):
    den.write(TESTS, OLD.replace("pass", "assert f() == 2"))
    den.toy.failing = {"test_old"}
    assert den.run("--tests", "-m", "f", TESTS)[0] == 0
    assert MARK in den.read(TESTS)


# 4. pytest's exit code counts with --tests too

@pytest.mark.parametrize(("text", "ends"), [("def tets_new():\n    pass\n", 5), (NEW, 3)])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_first_run_that_ran_nothing_or_broke_off_is_refused(den, text, ends):
    den.write(TESTS, text)
    den.toy.failing, den.toy.ends = {"test_new"}, [ends]
    what = "no test ran" if ends == 5 else "the tests did not all run"
    assert refused(den, "--tests", "-m", "f", TESTS) == "commit-green: %s (pytest ended with %d; see %s); nothing is committed\n" % (
        what, ends, den.top / ".git" / "commit-green" / "pytest.txt")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_last_run_that_did_not_reach_every_waiting_test_is_refused(den):
    den.write(TESTS, NEW)
    den.toy.failing = {"test_new"}
    den.toy.while_testing = lambda: setattr(den.toy, "reached", 1)
    err = refused(den, "--tests", "-m", "f", TESTS)
    assert "tests/test_x.py: test_new did not run again, marked; nothing is committed\n" in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_last_run_that_ended_badly_is_refused(den):
    den.write(TESTS, NEW)
    den.toy.failing, den.toy.ends = {"test_new"}, [None, 3]
    assert "the tests did not all run (pytest ended with 3; see " in refused(den, "--tests", "-m", "f", TESTS)


# 5. A stop while git commits waits for git

@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_stop_while_git_commits_is_acted_on_after_and_the_commit_is_told(den, signum):
    committed(den, TWO)
    den.toy.while_committing = lambda: os.kill(os.getpid(), signum)
    code, out, err = den.run("-m", "f", "code.py", "--", TESTS)
    assert code == 128 + signum and len(den.toy.commits) == 1
    assert out.startswith("Committed abc0001 on main: f\n")
    assert err == ("commit-green: a stop came while git commits: git is let finish first\n"
                   "commit-green: stopped, after the commit was made\n")
    assert MARK not in den.read(TESTS)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_closed_terminal_puts_the_marks_back(den):
    committed(den, TWO)
    den.toy.while_testing = lambda: os.kill(os.getpid(), signal.SIGHUP)
    code, _, err = den.run("-m", "f", "code.py", "--", TESTS)
    assert (code, den.toy.commits, den.read(TESTS)) == (129, [], TWO)
    assert err == ("commit-green: stopped; nothing is committed\ncommit-green: as they were again: tests/test_x.py\n")


# 6. Each test named has passed

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_named_none_of_whose_tests_passed_is_refused(den):
    committed(den, TWO)
    den.write("tests/test_y.py", "def test_mac():\n    pass\n")
    den.toy.skipped = {"test_mac"}
    assert refused(den, "-m", "f", "code.py", "--", TESTS, "tests/test_y.py").startswith(
        "commit-green: no test of tests/test_y.py passed: skipped, left out by the project's settings, or not there (see ")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_that_still_waits_is_refused(den):
    committed(den, TWO.replace("def test_old", MARK.replace(")\n", ")  # soon\n") + "def test_old"))
    den.toy.failing = {"test_old"}
    err = refused(den, "-m", "f", "code.py", "--", TESTS)
    assert err.startswith("commit-green: tests/test_x.py: test_old still waits for the code: its mark is not as commit-green writes it, so "
                          "take it off by hand; nothing is committed\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_what_was_skipped_is_counted(den):
    committed(den, TWO)
    den.toy.skipped = {"test_old"}
    code, out, _ = den.run("-m", "f", "code.py", "--", TESTS)
    assert code == 0 and "  ruff is clean; 2 tests passed, 1 skipped\n" in out


# 7. No traceback

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_file_that_was_removed_can_be_named(den):
    den.write("tests/test_y.py", OLD)
    den.toy.head = dict(den.toy.disk())
    (den.top / TESTS).rename(den.top.parent / "gone")
    code, _, err = den.run("-m", "f", "code.py", "--", TESTS, "tests/test_y.py")
    assert code == 0, err
    assert den.toy.commits[0][1][TESTS] is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_removed_test_file_alone_is_refused(den):
    (den.top / TESTS).rename(den.top.parent / "gone")
    for argv in (["-m", "f", "code.py", "--", TESTS], ["--tests", "-m", "f", TESTS]):
        assert refused(den, *argv, code=2) == "commit-green: name at least one file of tests (test_*.py) that is there\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_failing_test_that_is_written_in_another_file_is_refused(den, monkeypatch):
    den.write(TESTS, NEW)
    den.toy.failing = {"test_new"}
    outcomes = den.toy.outcomes
    monkeypatch.setattr(den.toy, "outcomes", lambda owner, path, text, function, line: [
        (o, n, "tests/shared.py", at, k, s) for o, n, _, at, k, s in outcomes(owner, path, text, function, line)])
    assert refused(den, "--tests", "-m", "f", TESTS) == (
        "commit-green: test_new fails, and is written in tests/shared.py, where commit-green cannot mark it: mark it by hand; nothing "
        "is committed\n")


@pytest.mark.parametrize("text", ["\ufeff" + TWO])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_byte_order_mark_is_no_matter(den, text):
    committed(den, text)
    assert den.run("-m", "f", "code.py", "--", TESTS)[0] == 0
    assert den.read(TESTS) == text.replace("    " + MARK, "").replace(MARK, "")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_this_python_cannot_read_is_refused_in_words(den):
    committed(den, TWO + "\n\nmatch = x y\n")
    assert refused(den, "-m", "f", "code.py", "--", TESTS).startswith(
        "commit-green: tests/test_x.py cannot be read by the Python that runs commit-green (3.")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_fault_of_its_own_is_said_and_the_files_put_back(den, monkeypatch):
    committed(den, TWO)
    monkeypatch.setattr(den.toy, "ruff", lambda *_: 1 / 0)
    assert refused(den, "-m", "f", "code.py", "--", TESTS) == (
        "commit-green: a fault of its own: ZeroDivisionError: division by zero; nothing is committed\n"
        "commit-green: as they were again: tests/test_x.py\n")


# 8. What is said of the marks is so

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_changed_while_its_tests_failed_is_said_to_be_left_as_it_is(den):
    committed(den, TWO)
    den.toy.failing = {"test_a"}
    den.toy.while_testing = lambda: den.write(TESTS, "# an edit\n")
    code, _, err = den.run("-m", "f", "code.py", "--", TESTS)
    assert (code, den.toy.commits, den.read(TESTS)) == (1, [], "# an edit\n")
    assert err.endswith("commit-green: tests/test_x.py was changed meanwhile and is left as it is now, so look at its marks: as it was, it "
                        "is in %s\n" % (den.top / ".git" / "commit-green" / "first" / "tests" / "test_x.py"))


# To improve, and small

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_second_run_in_the_same_project_is_refused(den):
    committed(den, TWO)
    (den.top / ".git" / "commit-green").mkdir()
    with open(den.top / ".git" / "commit-green" / "lock", "wb") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        assert refused(den, "-m", "f", "code.py", "--", TESTS) == (
            "commit-green: another commit-green is at work in this project; nothing is committed\n")
    assert den.run("-m", "f", "code.py", "--", TESTS)[0] == 0


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_all_that_ruff_says_is_shown(den):
    committed(den, TWO)
    den.toy.lint, den.toy.lint_warns = "F401 unused import\n", "warning: an old setting\n"
    err = refused(den, "-m", "f", "code.py", "--", TESTS)
    assert "  F401 unused import\n" in err and "  warning: an old setting\n" in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_on_no_branch_nothing_is_committed(den):
    committed(den, TWO)
    den.toy.branch = ""
    assert refused(den, "-m", "f", "code.py", "--", TESTS, code=4) == (
        "commit-green: this project is on no branch now (a commit checked out, or a rebase under way), so the commit would be on none; "
        "nothing is committed\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_file_that_is_a_link_is_refused(den):
    (den.top / TESTS).rename(den.top / "real.py")
    (den.top / TESTS).symlink_to(den.top / "real.py")
    assert refused(den, "--tests", "-m", "f", TESTS, code=2) == "commit-green: tests/test_x.py is a link: name the file itself\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_names_go_to_git_as_they_are_and_the_callers_repository_does_not(den, monkeypatch):
    monkeypatch.setenv("GIT_COMMON_DIR", "/elsewhere")
    seen, run = [], den.toy.run
    monkeypatch.setattr(den.toy, "run", lambda argv, env, **more: seen.append(env) or run(argv, **more))
    committed(den, TWO)
    assert den.run("-m", "f", "code.py", "--", TESTS)[0] == 0
    assert {env.get("GIT_LITERAL_PATHSPECS") for env in seen} == {"1"} and not [env for env in seen if "GIT_COMMON_DIR" in env]
