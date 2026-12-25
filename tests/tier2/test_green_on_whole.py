"""commit-green on whole.py: a stop passed on to the tests, marks whose test did not pass, what a kill leaves, a commit that cannot be
looked at (what was left for later by the readings of 25 December 2026)."""
import os
import signal
import sys

import pytest
from green_helpers import MARK, Den

TESTS = "tests/test_x.py"
WAITS = "import pytest\n\n\n" + MARK + "def test_a():\n    pass\n\n\nclass TestB:\n    " + MARK + "    def test_b(self):\n        pass\n"
FREED = WAITS.replace("    " + MARK, "").replace(MARK, "")
DONE = "Committed abc0001 on main: f\n"
STOPPED = "commit-green: stopped; nothing is committed\ncommit-green: as they were again: tests/test_x.py\n"
BACK = "commit-green: as they were again: tests/test_x.py\n"


@pytest.fixture
def den(tmp_path, monkeypatch):
    made = Den(tmp_path, monkeypatch)
    made.write(TESTS, WAITS)
    made.toy.head = made.toy.disk()
    made.write("code.py", "def f():\n    return 2\n")
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    yield made
    signal.signal(signal.SIGHUP, before)


@pytest.fixture
def at_terminal(monkeypatch):
    from lobstertools import green
    monkeypatch.setattr(green, "in_foreground", lambda: True, raising=False)


@pytest.fixture
def no_terminal(monkeypatch):
    from lobstertools import green
    monkeypatch.setattr(green, "in_foreground", lambda: False, raising=False)


def code_form(den, *before):
    return den.run(*before, "-m", "f", "code.py", "--", TESTS)


def stop(signum):
    return lambda: os.kill(os.getpid(), signum)


# A stop while the tests run

@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_stop_is_passed_on_to_pytest_as_the_one_that_takes_its_fixtures_down(den, no_terminal, signum):
    den.toy.while_testing = stop(signum)
    code, _, err = code_form(den)
    assert (code, err, den.read(TESTS)) == (128 + signum, STOPPED, WAITS)
    assert den.toy.sent == [("pytest", signal.SIGINT)]


def test_a_ctrl_c_at_the_terminal_has_reached_pytest_already(den, at_terminal):
    den.toy.while_testing = stop(signal.SIGINT)
    code, _, err = code_form(den)
    assert (code, err, den.toy.sent) == (130, STOPPED, [])


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_pytest_that_does_not_end_is_killed_and_that_is_said(den, no_terminal):
    den.toy.while_testing, den.toy.stubborn = stop(signal.SIGTERM), True
    code, _, err = code_form(den)
    assert (code, den.read(TESTS), den.toy.sent) == (143, WAITS, [("pytest", signal.SIGINT), ("pytest", "kill")])
    assert err == ("commit-green: stopped; nothing is committed; pytest did not end when it was asked to, and was killed: what its tests had started "
                   "may still run\n" + BACK)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_second_stop_does_not_wait_for_pytest(den, no_terminal, monkeypatch):
    from green_helpers import Child
    monkeypatch.setattr(Child, "send_signal", lambda self, signum: os.kill(os.getpid(), signal.SIGTERM))
    den.toy.while_testing, den.toy.stubborn = stop(signal.SIGHUP), True
    code, _, err = code_form(den)
    assert code == 129 and den.toy.sent == [("pytest", "kill")] and "and was killed" in err and den.read(TESTS) == WAITS


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_what_was_wrong_is_said_with_a_stop_too(den):
    """The stop comes as git refuses: why it refused is not lost."""
    den.toy.git_refuses = "a hook said no"
    git = den.toy.git
    den.toy.git = lambda args, cwd: (stop(signal.SIGTERM)() if "commit" in args else None, git(args, cwd))[1]
    code, _, err = code_form(den)
    assert (code, err) == (143, "commit-green: stopped; git did not commit: a hook said no; nothing is committed\n" + BACK)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_commit_that_is_not_as_it_was_tested_is_said_with_a_stop_too(den):
    den.toy.hook = lambda: den.write("code.py", "an edit\n")
    den.toy.while_committing = stop(signal.SIGTERM)
    code, out, err = code_form(den)
    assert code == 143 and out.startswith(DONE)
    assert err == "commit-green: stopped, after the commit was made, but not as it was tested: code.py differs in it\n"


# A mark that came off

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_whose_mark_came_off_and_that_was_skipped_is_refused(den):
    den.toy.skipped = {"test_b"}
    code, _, err = code_form(den)
    assert (code, den.toy.commits, den.read(TESTS)) == (1, [], WAITS)
    assert err.startswith("commit-green: tests/test_x.py: TestB::test_b, whose mark came off, did not pass: skipped, or left out by the "
                          "project's settings (see ")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_whose_mark_came_off_and_that_was_left_out_is_refused(den):
    den.toy.reached = 1
    assert code_form(den)[2].startswith("commit-green: tests/test_x.py: TestB::test_b, whose mark came off, did not pass: ")


def test_a_test_skipped_that_had_no_mark_is_counted_as_before(den):
    den.write(TESTS, WAITS + "\n\ndef test_mac():\n    pass\n")
    den.toy.skipped = {"test_mac"}
    code, out, err = code_form(den)
    assert (code, err) == (0, "") and "2 tests passed, 1 skipped" in out


# What a kill leaves

def kept(den, *names):
    return den.top.joinpath(".git", "commit-green", *names)


def names_at_work(den):
    return kept(den, "at-work").read_text().split("\0")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_files_changed_are_named_while_they_are_and_no_longer(den):
    seen = []
    den.toy.while_testing = lambda: seen.append(names_at_work(den))
    assert code_form(den, "--dry-run")[0] == 0
    assert seen == [[TESTS]] and names_at_work(den) == [""]
    assert code_form(den)[0] == 0
    assert seen == [[TESTS]] * 2 and names_at_work(den) == [""]


def killed(den, now):
    """As a run that was killed leaves the test file: NOW on the disk, its first text kept."""
    kept(den, "first", "tests").mkdir(parents=True)
    kept(den, "first", "tests", "test_x.py").write_text(WAITS)
    kept(den, "at-work").write_text(TESTS)
    den.write(TESTS, now)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_what_a_killed_run_left_is_said_and_its_first_text_kept_apart(den):
    killed(den, FREED)
    code, _, err = code_form(den)
    assert code == 0 and kept(den, "first-1", "tests", "test_x.py").read_text() == WAITS
    assert err == ("commit-green: an earlier run ended before it had put back tests/test_x.py, so look at its marks: as it was, it is in %s\n"
                   % kept(den, "first-1", "tests", "test_x.py"))
    killed(den, FREED + "# more\n")
    code_form(den)
    assert kept(den, "first-2", "tests", "test_x.py").read_text() == WAITS and kept(den, "first-1").is_dir()


def test_nothing_is_said_of_a_file_that_is_as_it_was(den):
    killed(den, WAITS)
    code, _, err = code_form(den)
    assert (code, err) == (0, "") and not kept(den, "first-1").exists()


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_that_could_not_be_put_back_is_still_named_at_the_next_run(den):
    den.toy.failing = {"test_a"}
    den.toy.while_testing = lambda: den.write(TESTS, "# an edit\n")
    code_form(den)
    assert names_at_work(den) == [TESTS]


# The commit, looked at

def fails_after_the_commit(den, word):
    git = den.toy.git
    return lambda args, cwd: (128, "fatal: no more memory") if word in args and den.toy.commits else git(args, cwd)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("word", ["status", "--short"])
def test_a_commit_that_cannot_be_looked_at_is_still_said_to_be_made(den, word):
    den.toy.git = fails_after_the_commit(den, word)
    code, out, err = code_form(den)
    assert code == 1 and out.startswith("Committed ") and " on main: f\n" in out and MARK not in den.read(TESTS)
    assert err.startswith("commit-green: the commit is made, but it could not be looked at: ") and "fatal: no more memory" in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_somebody_elses_commit_is_not_taken_for_ours(den):
    """It comes just before ours, which a hook then refuses."""
    git = den.toy.git

    def another_first(args, cwd):
        if "commit" in args:
            den.toy.commits.append(("theirs", {}))
            return 1, "a hook said no"
        return git(args, cwd)

    den.toy.git = another_first
    code, _, err = code_form(den)
    assert (code, den.read(TESTS)) == (4, WAITS)
    assert err == "commit-green: git did not commit: a hook said no; nothing is committed\n" + BACK


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_commit_that_may_have_been_made_is_said_to_be_so(den):
    den.toy.ends_badly = "fatal: no more memory"
    git = den.toy.git
    den.toy.git = lambda args, cwd: (128, "fatal: no more memory") if args == ["cat-file", "-p", "HEAD"] else git(args, cwd)
    code, _, err = code_form(den)
    assert code == 4 and err.startswith(
        "commit-green: git ended with 128: fatal: no more memory; whether it made the commit is not known: look at git log\n")


def test_a_message_that_git_tidies_is_still_ours(den):
    den.toy.ends_badly = "fatal: unable to write new index file"
    code, out, _ = den.run("-m", "f  \n\n\n\nmore ", "code.py", "--", TESTS)
    assert code == 1 and out.startswith("Committed ")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_named_that_has_not_changed_is_not_said_to_be_committed(den):
    den.write("same.py", "x = 1\n")
    den.toy.head["same.py"] = b"x = 1\n"
    code, out, _ = den.run("-m", "f", "code.py", "same.py", "--", TESTS)
    assert code == 0 and "  code.py\n" in out and "same.py" not in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_stop_as_the_handlers_are_put_in_place_is_said_in_words(den, monkeypatch):
    from lobstertools import green
    real, before = signal.signal, signal.getsignal(signal.SIGTERM)

    def ringing(signum, handler):
        got = real(signum, handler)
        if signum == signal.SIGTERM and handler != before:
            os.kill(os.getpid(), signal.SIGTERM)
        return got

    monkeypatch.setattr(green.signal, "signal", ringing)
    code, _, err = code_form(den)
    monkeypatch.undo()
    assert (code, err) == (143, "commit-green: stopped; nothing is committed\n") and signal.getsignal(signal.SIGTERM) == before


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_lock_whose_closing_fails_is_nothing_to_speak_of(den, monkeypatch):
    from lobstertools import green
    close, failed = os.close, []

    def failing(held):
        close(held)
        if den.toy.commits and not failed:
            failed.append(held)
            raise OSError(5, "Input/output error")

    monkeypatch.setattr(green.whole, "to_disk", lambda path: None)      # which closes files of its own
    monkeypatch.setattr(green.os, "close", failing)
    code, out, err = code_form(den)
    assert (code, err) == (0, "") and out.startswith(DONE) and failed


# Stopped anywhere

@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("stop_", [signal.SIGTERM, OSError(28, "No space left on device")], ids=["a stop", "a full disk"])
def test_stopped_anywhere_the_marks_are_back_or_the_commit_is_made_and_what_is_not_so_is_said(den, no_terminal, stop_, monkeypatch):
    import shutil

    from lobstertools import stopeach
    head, said, run = dict(den.toy.head), [], den.toy.run

    def unseen(argv, **options):
        """The stand-in's own calls to the system are nobody's to stop at."""
        profiler = sys.getprofile()
        sys.setprofile(None)
        try:
            return run(argv, **options)
        finally:
            sys.setprofile(profiler)

    monkeypatch.setattr(den.toy, "run", unseen)
    if not os.environ.get("EVERY_PLACE"):       # the places in held_back itself are tried in test_whole.py; with them it takes 10 s more
        monkeypatch.setattr(stopeach, "RECKON", stopeach.RECKON | {"signal", "pthread_sigmask"})

    def scene():
        shutil.rmtree(kept(den), ignore_errors=True)
        den.write(TESTS, WAITS)
        den.toy.head, den.toy.commits = dict(head), []
        said.clear()

    def look(ended):
        there = den.read(TESTS)
        if isinstance(ended, stopeach.Stopped):         # before its handlers were in place, or after all was said
            assert there == (FREED if den.toy.commits else WAITS)
            return
        ((code, _, err),) = said
        if den.toy.commits:
            assert there == FREED and (code == 0 or "commit" in err), (code, err)
        else:
            assert code != 0 and (there == WAITS or "as it was, it is in" in err), (code, err)
        assert os.listdir(den.top / "tests") == ["test_x.py"] or "left behind" in err

    places = stopeach.after_each(lambda: said.append(code_form(den)), look, stop_, scene=scene, most=3000)
    assert "posix.replace" in places and "fcntl.flock" in places
