"""commit-green --tests: the tests that fail are marked as waiting for the code, and committed alone (PLAN.md "`commit-green`")."""
import pytest
from green_helpers import MARK, Den

NEW = "import pytest\n\n\ndef test_old():\n    pass\n\n\ndef test_new():\n    assert f() == 2\n"


@pytest.fixture
def den(tmp_path, monkeypatch):
    made = Den(tmp_path, monkeypatch)
    made.write("tests/test_x.py", NEW)
    made.toy.failing = {"test_new"}
    return made


def refused(den, *argv, code=1):
    """It ends with CODE, commits nothing and leaves every file as it was; what it said."""
    before = den.snapshot()
    got, out, err = den.run(*argv)
    assert (got, den.toy.commits) == (code, []), (out, err)
    assert den.snapshot() == before
    return err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_what_fails_is_marked_and_committed_alone(den):
    den.write("code.py", "changed\n")
    code, out, err = den.run("--tests", "-m", "f gives two", "tests/test_x.py")
    assert code == 0, err
    marked = NEW.replace("def test_new", MARK + "def test_new")
    assert den.read("tests/test_x.py") == marked
    assert den.toy.commits == [("Tests: f gives two", {"tests/test_x.py": marked.encode()})]
    assert out == ("Committed abc0001 Tests: f gives two\n"
                   "  tests/test_x.py: test_new waits for the code\n"
                   "Changed and not in this commit: code.py\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_tests_is_not_put_before_a_message_that_has_it(den):
    assert den.run("--tests", "-m", "Tests: f\n\nCo-Authored-By: x", "tests/test_x.py")[0] == 0
    assert den.toy.commits[0][0] == "Tests: f\n\nCo-Authored-By: x"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_mark_goes_above_the_decorators_with_the_functions_own_indent(den):
    den.write("tests/test_x.py", "import pytest\n\n\nclass TestF:\n    @pytest.mark.slow\n    @other(\n        1)\n"
                                 "    def test_new(self):\n        assert f() == 2\n")
    assert den.run("--tests", "-m", "f", "tests/test_x.py")[0] == 0
    assert "class TestF:\n    " + MARK + "    @pytest.mark.slow\n" in den.read("tests/test_x.py")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_parametrized_test_all_of_whose_cases_fail_is_marked_once(den):
    den.write("tests/test_x.py", NEW.replace("test_new", "test_cases"))
    den.toy.failing = {"test_cases*"}
    assert den.run("--tests", "-m", "f", "tests/test_x.py")[0] == 0
    assert den.read("tests/test_x.py").count(MARK) == 1


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_without_pytest_is_given_it_on_a_line_that_says_why(den):
    den.write("tests/test_x.py", '"""About f."""\nfrom __future__ import annotations\n\nimport os\n\n\ndef test_new():\n    pass\n')
    assert den.run("--tests", "-m", "f", "tests/test_x.py")[0] == 0
    assert den.read("tests/test_x.py").startswith(
        '"""About f."""\nfrom __future__ import annotations\nimport pytest  # noqa: I001  (commit-green: for the marks)\n\nimport os\n')


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_tests_marked_by_hand_already_are_committed_as_they_are(den):
    marked = NEW.replace("def test_new", MARK + "def test_new")
    den.write("tests/test_x.py", marked)
    code, out, _ = den.run("--tests", "-m", "f", "tests/test_x.py")
    assert code == 0 and "test_new waits for the code" in out
    assert den.read("tests/test_x.py") == marked


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_helper_and_a_stand_in_go_with_the_tests(den):
    den.write("tests/helpers.py", "x = 1\n")
    den.write("tests/stub", "#!/bin/sh\n")
    assert den.run("--tests", "-m", "f", "tests/test_x.py", "tests/helpers.py", "tests/stub")[0] == 0
    assert sorted(den.toy.commits[0][1]) == ["tests/helpers.py", "tests/stub", "tests/test_x.py"]
    ran = [call for call in den.toy.calls if call[0].endswith("pytest")]
    assert [call[-1] for call in ran] == ["tests/test_x.py"] * 2


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_from_a_folder_of_the_project_the_files_are_named_from_there(den, monkeypatch):
    monkeypatch.chdir(den.top / "tests")
    assert den.run("--tests", "-m", "f", "test_x.py")[0] == 0
    assert list(den.toy.commits[0][1]) == ["tests/test_x.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_nothing_that_fails_is_refused(den):
    den.toy.failing = set()
    assert refused(den, "--tests", "-m", "f", "tests/test_x.py") == (
        "commit-green: every test passes already, so none waits for code; nothing is committed\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_marked_test_that_passes_is_refused(den):
    den.write("tests/test_x.py", NEW.replace("def test_old", MARK + "def test_old"))
    assert refused(den, "--tests", "-m", "f", "tests/test_x.py") == (
        "commit-green: tests/test_x.py: test_old is marked as waiting, and passes already: take its mark off; nothing is "
        "committed\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_some_of_whose_cases_pass_is_refused(den):
    den.write("tests/test_x.py", NEW.replace("test_new", "test_cases"))
    den.toy.failing = {"test_cases[2]"}
    assert refused(den, "--tests", "-m", "f", "tests/test_x.py") == (
        "commit-green: tests/test_x.py: some cases of test_cases pass and some fail, and a mark takes them all: split it; "
        "nothing is committed\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_that_cannot_be_loaded_is_refused_with_what_to_do(den):
    den.write("tests/test_x.py", "import nothing_there\n" + NEW)
    assert refused(den, "--tests", "-m", "f", "tests/test_x.py") == (
        "commit-green: tests/test_x.py cannot be loaded: collection failure (all of it in %s): what the code does not have "
        "yet is imported inside the test; nothing is committed\n" % (den.top / ".git" / "commit-green" / "pytest.txt"))


@pytest.mark.parametrize("path", ["code.py", "README.md"])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_that_is_no_test_is_refused(den, path):
    den.write(path, "x\n")
    assert refused(den, "--tests", "-m", "f", "tests/test_x.py", path, code=2) == (
        "commit-green: %s is not among the tests: --tests commits tests alone; the code goes with commit-green -m TEXT FILE... "
        "-- TESTS...\n" % path)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_that_fails_still_when_it_is_marked_puts_the_files_back(den):
    """It fails in one run and passes in the next, say."""
    runs = []

    def flaky():
        runs.append(1)
        den.toy.failing = set()

    den.toy.while_testing = flaky
    err = refused(den, "--tests", "-m", "f", "tests/test_x.py")
    assert "test_new" in err and "nothing is committed" in err and len(runs) == 2


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_changed_while_its_tests_ran_is_refused_and_not_written_over(den):
    den.toy.while_testing = lambda: den.write("tests/test_x.py", NEW + "# somebody else's line\n")
    code, _, err = den.run("--tests", "-m", "f", "tests/test_x.py")
    assert (code, den.toy.commits) == (1, [])
    assert err == "commit-green: tests/test_x.py was changed while its tests ran; nothing is committed\n"
    assert den.read("tests/test_x.py").endswith("# somebody else's line\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_what_git_refuses_puts_the_files_back(den):
    den.toy.git_refuses = "fatal: a hook says no\n"
    assert refused(den, "--tests", "-m", "f", "tests/test_x.py", code=4) == (
        "commit-green: git did not commit: fatal: a hook says no\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_dry_run_does_all_but_the_commit_and_puts_the_files_back(den):
    before = den.snapshot()
    code, out, _ = den.run("--tests", "--dry-run", "-m", "f", "tests/test_x.py")
    assert code == 0 and out.startswith("Would commit Tests: f\n  tests/test_x.py: test_new waits for the code\n")
    assert den.toy.commits == [] and den.snapshot() == before
