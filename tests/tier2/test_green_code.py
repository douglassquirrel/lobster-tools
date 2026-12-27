"""commit-green -m TEXT FILE... -- TESTS...: the code is committed only when ruff and the tests named pass."""
import json
import os
import signal
import threading

import pytest
from green_helpers import MARK, Den

WAITS = "import pytest\n\n\ndef test_old():\n    pass\n\n\n" + MARK + "def test_new():\n    assert f() == 2\n"
OFF = WAITS.replace(MARK, "")
TESTS = "tests/test_x.py"


@pytest.fixture
def den(tmp_path, monkeypatch):
    made = Den(tmp_path, monkeypatch)
    made.write(TESTS, WAITS)
    made.toy.head = made.toy.disk()
    made.write("code.py", "def f():\n    return 2\n")
    return made


def refused(den, *argv, code=1):
    before = den.snapshot()
    got, out, err = den.run(*argv)
    assert (got, den.toy.commits) == (code, []), (out, err)
    assert den.snapshot() == before
    return err


def test_the_marks_come_off_and_code_and_tests_are_committed(den):
    den.write("README.md", "more\n")
    code, out, err = den.run("-m", "f gives two", "code.py", "--", TESTS)
    assert code == 0, err
    assert den.toy.commits == [("f gives two", {"code.py": b"def f():\n    return 2\n", TESTS: OFF.encode()})]
    assert den.read(TESTS) == OFF
    assert out == ("Committed abc0001 on main: f gives two\n  code.py\n  tests/test_x.py\n  ruff is clean; 2 tests passed\n"
                   "Changed and not in this commit: README.md\n")


def test_ruff_and_pytest_are_the_projects_own_and_nothing_is_pushed(den):
    den.run("-m", "f", "code.py", "--", TESTS)
    bin_ = str(den.top / ".venv" / "bin")
    ran = [call for call in den.toy.calls if call[0] != "git"]
    assert ran[0] == [bin_ + "/ruff", "check", "."]
    assert ran[1] == [bin_ + "/pytest", "-q", "-p", "no:cacheprovider", "-o", "junit_family=xunit1", "--maxfail=0",
                      "--junitxml=" + str(den.top / ".git" / "commit-green" / "report.xml"), "--no-cov", TESTS]
    assert not [call for call in den.toy.calls if "push" in call]


def test_no_cov_is_given_only_where_the_project_asks_for_coverage(den):
    den.write("pyproject.toml", "")
    den.run("-m", "f", "code.py", "--", TESTS)
    assert not [call for call in den.toy.calls if "--no-cov" in call]


def test_a_test_that_fails_commits_nothing_and_says_which(den):
    den.toy.failing = {"test_new"}
    assert refused(den, "-m", "f", "code.py", "--", TESTS) == (
        "commit-green: 1 of 2 tests failed; nothing is committed:\n"
        "  tests/test_x.py: test_new: assert 1 == 2\n"
        "All of it: %s\n"
        "commit-green: as they were again: tests/test_x.py\n" % (den.top / ".git" / "commit-green" / "pytest.txt"))


def test_what_ruff_refuses_commits_nothing_and_no_test_is_run(den):
    den.toy.lint = "F401 unused import\nFound 1 error.\n"
    assert refused(den, "-m", "f", "code.py", "--", TESTS) == (
        "commit-green: ruff is not clean; nothing is committed:\n"
        "  F401 unused import\n  Found 1 error.\ncommit-green: as they were again: tests/test_x.py\n")
    assert not [call for call in den.toy.calls if call[0].endswith("pytest")]


def test_no_test_that_ran_is_not_green(den):
    den.write(TESTS, "x = 1\n")
    assert "no test ran" in refused(den, "-m", "f", "code.py", "--", TESTS)


def test_the_line_that_brought_pytest_for_the_marks_goes_with_them(den):
    den.write(TESTS, "import pytest  # noqa: I001  (commit-green: for the marks)\nimport os\n\n\n" + MARK +
              "def test_new():\n    pass\n")
    assert den.run("-m", "f", "code.py", "--", TESTS)[0] == 0
    assert den.read(TESTS) == "import os\n\n\ndef test_new():\n    pass\n"


def test_another_mark_stays(den):
    den.toy.failing = {"test_mac"}
    other = '@pytest.mark.xfail(strict=True, reason="a fault of macOS")\n'
    den.write(TESTS, WAITS + "\n\n" + other + "def test_mac():\n    pass\n")
    den.run("-m", "f", "code.py", "--", TESTS)
    assert den.read(TESTS) == OFF + "\n\n" + other + "def test_mac():\n    pass\n"


def test_one_test_can_be_named_and_its_file_is_committed(den):
    den.toy.failing = {"test_old"}
    assert den.run("-m", "f", "code.py", "--", TESTS + "::test_new")[0] == 0
    assert sorted(den.toy.commits[0][1]) == ["code.py", TESTS]


def test_a_file_that_was_removed_can_be_named(den):
    (den.top / "code.py").rename(den.top.parent / "code.py")
    assert den.run("-m", "f goes", "code.py", "--", TESTS)[0] == 0
    assert den.toy.commits[0][1]["code.py"] is None


def test_a_file_changed_while_the_tests_ran_is_refused(den):
    den.toy.while_testing = lambda: den.write("code.py", "half of an edit\n")
    code, _, err = den.run("-m", "f", "code.py", "--", TESTS)
    assert (code, den.toy.commits, den.read(TESTS)) == (1, [], WAITS)
    assert err == ("commit-green: code.py was changed while its tests ran; nothing is committed\n"
                   "commit-green: as they were again: tests/test_x.py\n")
    assert den.read("code.py") == "half of an edit\n"


def test_ctrl_c_puts_the_marks_back(den):
    def stop():
        raise KeyboardInterrupt

    den.toy.while_testing = stop
    code, _, err = den.run("-m", "f", "code.py", "--", TESTS)
    assert (code, den.toy.commits, den.read(TESTS)) == (130, [], WAITS)
    assert err == "commit-green: stopped; nothing is committed\ncommit-green: as they were again: tests/test_x.py\n"


@pytest.mark.parametrize(("argv", "why"), [
    (["-m", "f", "code.py"], "name the tests after --: commit-green -m TEXT FILE... -- TESTS..."),
    (["-m", "f", "code.py", "--"], "name the tests after --: commit-green -m TEXT FILE... -- TESTS..."),
    (["-m", " ", "code.py", "--", TESTS], "the message is empty"),
    (["-m", "f", "nowhere.py", "--", TESTS], "there is no nowhere.py, and git knows of none"),
    (["-m", "f", "../out.py", "--", TESTS], "../out.py is outside the project"),
    (["-m", "f", "tests", "--", TESTS], "tests is a folder: name its files"),
    (["--tests", "-m", "f", "--", TESTS], "--tests takes its files without a --")])
def test_wrong_use_is_refused_before_anything_runs(den, argv, why):
    (den.top.parent / "out.py").write_text("x")
    assert refused(den, *argv, code=2) == "commit-green: %s\n" % why
    assert not [call for call in den.toy.calls if call[0] != "git"]


def test_a_file_that_is_no_test_file_is_refused_with_both_names_pytest_takes(den):
    assert refused(den, "-m", "f", "code.py", "--", "code.py", code=2) == (
        "commit-green: code.py is not a file of tests (test_*.py, *_test.py)\n")
    assert not [call for call in den.toy.calls if call[0] != "git"]


def test_files_that_have_not_changed_are_refused(den):
    den.write("code.py", "def f():\n    return 1\n")
    den.write(TESTS, OFF)
    den.toy.head = den.toy.disk()
    assert refused(den, "-m", "f", "code.py", "--", TESTS, code=2) == (
        "commit-green: none of the files named has changed since the last commit\n")


def test_no_repository_and_no_venv_are_said(den):
    (den.top / ".venv" / "bin" / "ruff").rename(den.top / "ruff")
    assert "there is no .venv/bin/ruff in" in refused(den, "-m", "f", "code.py", "--", TESTS, code=3)
    (den.top / ".git").rename(den.top.parent / "git-elsewhere")
    assert "is in no git repository" in den.run("-m", "f", "code.py", "--", TESTS)[2]


def test_dry_run_commits_nothing_and_puts_the_marks_back(den):
    before = den.snapshot()
    code, out, _ = den.run("--dry-run", "-m", "f", "code.py", "--", TESTS)
    assert code == 0 and out.startswith("Would commit f\n  code.py\n")
    assert den.toy.commits == [] and den.snapshot() == before


def test_a_shortened_flag_is_refused(den):
    assert den.run("--test", "-m", "f", TESTS)[0] == 2
    assert json.loads(den.snapshot())[TESTS] == WAITS


def test_a_stop_puts_the_marks_back_too(den):
    den.toy.while_testing = lambda: os.kill(os.getpid(), signal.SIGTERM)
    before = signal.getsignal(signal.SIGTERM)
    code, _, err = den.run("-m", "f", "code.py", "--", TESTS)
    assert (code, den.toy.commits, den.read(TESTS)) == (143, [], WAITS)
    assert err == "commit-green: stopped; nothing is committed\ncommit-green: as they were again: tests/test_x.py\n"
    assert signal.getsignal(signal.SIGTERM) == before


def kept_files(den):
    """What commit-green's own folder holds, apart from its lock and its note of what it is about."""
    folder = den.top / ".git" / "commit-green"
    return {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file() and path.name not in ("lock", "at-work")}


def test_under_secrets_run_what_pytest_prints_and_reports_is_not_kept(den, monkeypatch):
    monkeypatch.setenv("LOBSTER_SECRETS_RUN", "1")
    code, _, err = den.run("-m", "f gives two", "code.py", "--", TESTS)
    assert code == 0, err
    assert den.toy.commits[-1][0] == "f gives two"
    assert "commit-green: under secrets run: what pytest prints is not kept, so that no value is written to disk\n" in err
    assert kept_files(den) == {"pytest.txt": b"under secrets run: what pytest printed was not kept\n"}
    assert not [path for path in (den.top / ".git" / "commit-green").iterdir() if path.name.endswith(".xml")
                and path.is_file()]


def test_under_secrets_run_a_red_test_is_still_red(den, monkeypatch):
    monkeypatch.setenv("LOBSTER_SECRETS_RUN", "1")
    den.write("code.py", "def f():\n    return 3\n")
    den.toy.ends = [1]
    refused(den, "-m", "f", "code.py", "--", TESTS)
    assert kept_files(den) == {"pytest.txt": b"under secrets run: what pytest printed was not kept\n"}


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_under_secrets_run_an_older_report_is_emptied(den, monkeypatch):
    monkeypatch.setenv("LOBSTER_SECRETS_RUN", "1")
    folder = den.top / ".git" / "commit-green"
    folder.mkdir()
    (folder / "report.xml").write_text("a value an older run left here: invented-value-4711\n")
    code, _, err = den.run("-m", "f gives two", "code.py", "--", TESTS)
    assert code == 0, err
    assert not [path.name for path in folder.iterdir() if path.is_file() and b"invented-value-4711" in path.read_bytes()]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("how", ["failing", "skipped", "ends"])
def test_under_secrets_run_a_refusal_says_how_to_see_why_and_names_no_empty_file(den, monkeypatch, how):
    monkeypatch.setenv("LOBSTER_SECRETS_RUN", "1")
    if how == "ends":
        den.toy.ends = [3]
    else:
        setattr(den.toy, how, {"test_new"})
    err = refused(den, "-m", "f", "code.py", "--", TESTS)
    assert "what pytest printed is not kept under secrets run: pytest itself, typed under the same secrets run, shows it" in err
    assert "pytest.txt" not in err
    assert how != "failing" or "tests/test_x.py: test_new" in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_stop_as_the_reading_thread_starts_leaves_no_thread_behind(monkeypatch):
    from lobstertools import green
    started, writing = [], []
    pipe = os.pipe

    def noted_pipe():
        ends = pipe()
        writing.append(ends[1])
        return ends

    class StoppedAsItStarts(threading.Thread):
        def start(self):
            super().start()
            started.append(self)
            raise KeyboardInterrupt

    monkeypatch.setattr(green.os, "pipe", noted_pipe)
    monkeypatch.setattr(green.threading, "Thread", StoppedAsItStarts)
    try:
        with pytest.raises(KeyboardInterrupt), green.report_pipe():
            pass
        started[0].join(timeout=2)
        assert not started[0].is_alive()
    finally:
        if started and started[0].is_alive():       # so that a failing run of this test ends all the same
            os.close(writing[0])
            started[0].join(timeout=5)
