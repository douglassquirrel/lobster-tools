"""commit-green: what the second fresh reading, of 59202eb, found (gardener, 25 December 2026; the numbers are the reading's)."""
import contextlib
import io
import os
import signal

import pytest
from green_helpers import MARK, Den

TESTS = "tests/test_x.py"
OLD = "import pytest\n\n\ndef test_old():\n    pass\n"
WAITS = OLD + "\n\n" + MARK + "def test_a():\n    pass\n"
NEW = OLD + "\n\ndef test_new():\n    assert f() == 2\n"
DONE = "Committed abc0001 on main: f\n"


@pytest.fixture
def den(tmp_path, monkeypatch):
    made = Den(tmp_path, monkeypatch)
    made.write(TESTS, WAITS)
    made.toy.head = made.toy.disk()
    made.write("code.py", "def f():\n    return 2\n")
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    yield made
    signal.signal(signal.SIGHUP, before)


def code_form(den, *before):
    return den.run(*before, "-m", "f", "code.py", "--", TESTS)


class Gone(io.StringIO):
    """A standard error whose terminal has gone."""

    def write(self, text):
        raise OSError(5, "Input/output error")


# 1. A stop kept back writes nothing, and one that comes while it ends does nothing

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_closed_terminal_while_git_commits_lets_git_finish(den):
    den.toy.while_committing = lambda: os.kill(os.getpid(), signal.SIGHUP)
    with contextlib.redirect_stderr(Gone()), contextlib.redirect_stdout(io.StringIO()):
        code = den.main(["-m", "f", "code.py", "--", TESTS])
    assert code == 129 and len(den.toy.commits) == 1
    assert MARK not in den.read(TESTS)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_closed_terminal_while_the_tests_run_puts_the_file_back(den):
    den.toy.while_testing = lambda: os.kill(os.getpid(), signal.SIGHUP)
    with contextlib.redirect_stderr(Gone()), contextlib.redirect_stdout(io.StringIO()):
        code = den.main(["-m", "f", "code.py", "--", TESTS])
    assert (code, den.toy.commits, den.read(TESTS)) == (129, [], WAITS)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_second_stop_while_it_says_what_it_did_changes_nothing(den):
    class Stopping(io.StringIO):
        def write(self, text):
            os.kill(os.getpid(), signal.SIGTERM)
            return super().write(text)

    den.toy.failing, err = {"test_a"}, Stopping()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = den.main(["-m", "f", "code.py", "--", TESTS])
    assert code == 1 and err.getvalue().endswith("commit-green: as they were again: tests/test_x.py\n")


# 2. A dry run says what it could not put back

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_dry_run_that_could_not_put_a_file_back_says_so_and_does_not_end_well(den, monkeypatch):
    replace, done = os.replace, []

    def once(one, other):
        done.append(other)
        if len(done) > 1:
            raise OSError(28, "No space left on device")
        replace(one, other)

    monkeypatch.setattr("os.replace", once)
    code, out, err = code_form(den, "--dry-run")
    assert code == 1 and out.startswith("Would commit f\n")
    assert "commit-green: tests/test_x.py could not be put back (No space left on device): as it was, it is in " in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_stop_while_a_dry_run_puts_its_files_back_is_acted_on(den, monkeypatch):
    replace, done = os.replace, []

    def stopping(one, other):
        done.append(other)
        if len(done) == 2:
            os.kill(os.getpid(), signal.SIGTERM)
        replace(one, other)

    monkeypatch.setattr("os.replace", stopping)
    code, _, err = code_form(den, "--dry-run")
    assert (code, den.read(TESTS)) == (143, WAITS)
    assert err == "commit-green: stopped; nothing is committed\ncommit-green: as they were again: tests/test_x.py\n"


# 3. What was committed is looked at

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_edit_that_got_into_the_commit_untested_is_said(den):
    den.toy.hook = lambda: den.write("code.py", "an edit\n")
    code, out, err = code_form(den)
    assert code == 1 and out.startswith(DONE)
    assert err == "commit-green: the commit is made, but not as it was tested: code.py differs in it\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_hook_that_changes_the_commit_alone_or_adds_to_it_is_said(den):
    def hook():
        den.toy.head["code.py"] = b"formatted\n"
        den.toy.commits[-1][1]["NOTES.md"] = b"more\n"

    den.toy.after = hook
    code, out, err = code_form(den)
    assert code == 1 and out.startswith(DONE)
    assert err == "commit-green: the commit is made, but not as it was tested: code.py differs in it; NOTES.md is in it too\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_edit_after_the_commit_is_nothing_to_speak_of(den):
    den.toy.after = lambda: den.write("code.py", "the next thing\n")
    code, out, err = code_form(den)
    assert (code, err) == (0, "") and out.startswith(DONE)
    assert ["git", "rev-parse", "--verify", "--quiet", "HEAD"] in den.toy.calls


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_git_that_fails_once_the_commit_is_made_does_not_undo_the_word_of_it(den):
    den.toy.ends_badly = "fatal: repository has been updated, but unable to write new index file\n"
    code, out, err = code_form(den)
    assert code == 1 and out.startswith(DONE) and MARK not in den.read(TESTS)
    assert err == ("commit-green: the commit is made, but git ended with 128: fatal: repository has been updated, but unable to write "
                   "new index file\n")


# 4. A test file before the -- is not committed unrun

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_file_named_as_code_is_refused(den):
    den.write("tests/test_y.py", "def test_red():\n    pass\n")
    code, _, err = den.run("-m", "f", "code.py", "tests/test_y.py", "--", TESTS)
    assert (code, den.toy.commits) == (2, [])
    assert err == "commit-green: tests/test_y.py is a file of tests: name it after the --, so that it is run\n"


def test_a_test_file_named_on_both_sides_or_removed_is_no_matter(den):
    den.write("tests/test_y.py", OLD)
    den.toy.head["tests/test_y.py"] = OLD.encode()
    (den.top / "tests" / "test_y.py").rename(den.top.parent / "gone")
    code, _, err = den.run("-m", "f", "code.py", TESTS, "tests/test_y.py", "--", TESTS + "::test_a")
    assert code == 0, err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_what_was_run_of_a_file_is_said_when_it_was_not_all(den):
    code, out, _ = den.run("-m", "f", "code.py", "--", TESTS + "::test_a", TESTS + "::test_old")
    assert code == 0 and "  of tests/test_x.py only test_a, test_old was run\n" in out


# 5. An edit made before the marking is not written over

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_edit_saved_while_the_failures_are_looked_at_is_not_written_over(den, monkeypatch):
    den.write(TESTS, NEW)
    den.toy.failing = {"test_new"}
    git = den.toy.git

    def saving(args, cwd):
        if "cat-file" in args:
            den.write(TESTS, "# an edit\n")
        return git(args, cwd)

    monkeypatch.setattr(den.toy, "git", saving)
    code, _, err = den.run("--tests", "-m", "f", TESTS)
    assert (code, den.toy.commits, den.read(TESTS)) == (1, [], "# an edit\n")
    assert err.startswith("commit-green: tests/test_x.py was changed while its tests ran; nothing is committed\n")


# 6. The tests and the hooks have git as it is

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_file_names_are_given_as_they_are_without_a_setting_for_the_programs(den, monkeypatch):
    seen, run = [], den.toy.run
    monkeypatch.setattr(den.toy, "run", lambda argv, env, **more: seen.append(env) or run(argv, **more))
    den.write("new.py", "x = 1\n")
    assert den.run("-m", "f", "code.py", "new.py", "--", TESTS)[0] == 0
    assert seen and not any("GIT_LITERAL_PATHSPECS" in env for env in seen)
    assert ["git", "add", "--intent-to-add", "--", ":(literal)new.py"] in den.toy.calls
    assert ["git", "commit", "--quiet", "--only", "-m", "f", "--", ":(literal)code.py", ":(literal)new.py",
            ":(literal)" + TESTS] in den.toy.calls


# 7. A stop never kills git

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_stop_during_git_status_waits_for_it_and_status_takes_no_lock(den, monkeypatch):
    git, ended = den.toy.git, []

    def slow(args, cwd):
        if "status" in args and not ended:
            os.kill(os.getpid(), signal.SIGTERM)
            ended.append(args)
        return git(args, cwd)

    monkeypatch.setattr(den.toy, "git", slow)
    code, _, err = code_form(den)
    assert (code, den.toy.commits, den.read(TESTS)) == (143, [], WAITS)
    assert ended == [["--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all"]]
    assert err == "commit-green: stopped; nothing is committed\ncommit-green: as they were again: tests/test_x.py\n"


# 8. Only our own mark waits for the code

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_another_expected_failure_is_not_taken_for_a_test_that_waits(den):
    den.write(TESTS, OLD + "\n\n" + MARK.replace("waiting for the code", "a fault of macOS") + "def test_mac():\n    pass\n")
    den.toy.failing = {"test_mac"}
    code, _, err = den.run("--tests", "-m", "f", TESTS)
    assert (code, den.toy.commits) == (1, [])
    assert err == "commit-green: every test passes already, so none waits for code; nothing is committed\n"
