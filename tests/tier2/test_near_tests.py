"""near-tests: the test files of a change (in-house-tools' Request 51)."""
import pytest

NOT_SEEN = ("near-tests: not seen: a test that reaches the change by a name put together as it runs, through a program that is "
            "not Python, through Python code given with -c, or by reading a whole folder. The whole suite still has to run.\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_that_imports_a_module_built_on_the_changed_one_is_named(pond):
    pond.changed("pond/fish.py")
    code, out, err = pond.run()
    assert (code, out) == (0, "tests/test_net.py\n")
    assert err == "near-tests: 1 of 2 test files; 1 left out\n" + NOT_SEEN


@pytest.mark.parametrize("line", [
    "def test_a():\n    from pond import fish\n",
    "def test_a():\n    import pond.fish as f\n",
    "from pond.fish import count\n",
    "from pond.fish import *\n",
    "import importlib\nfish = importlib.import_module('pond.fish')\n",
    "def test_a(monkeypatch):\n    monkeypatch.setattr('pond.fish.count', None)\n",
])
def test_every_way_of_importing_is_followed(pond, line):
    pond.write("tests/tier1/test_a.py", line)
    pond.changed("pond/fish.py")
    assert pond.near() == ["tests/test_net.py", "tests/tier1/test_a.py"]


def test_relative_imports_are_followed_up_through_the_folders(pond):
    pond.write("pond/deep/__init__.py")
    pond.write("pond/deep/mud.py", "from ..fish import count\n")
    pond.write("pond/deep/weed.py", "from . import mud\n")
    pond.write("tests/test_weed.py", "from pond.deep.weed import mud\n")
    pond.changed("pond/fish.py")
    assert pond.near() == ["tests/test_net.py", "tests/test_weed.py"]


def test_a_packages_init_is_loaded_with_every_module_in_it(pond):
    pond.changed("pond/__init__.py")
    assert pond.near() == ["tests/test_net.py", "tests/test_reeds.py"]


def test_a_changed_test_file_and_the_tests_that_use_a_changed_helper_are_named(pond):
    pond.write("tests/pondhelp.py", "WET = True\n")
    pond.write("tests/tier2/test_wet.py", "from pondhelp import WET\n")
    pond.changed("tests/pondhelp.py", "tests/test_reeds.py")
    assert pond.near() == ["tests/test_reeds.py", "tests/tier2/test_wet.py"]


def test_a_conftest_concerns_every_test_beneath_it_and_what_it_imports_does_too(pond):
    pond.write("tests/tier2/conftest.py", "import wading\n")
    pond.write("tests/tier2/wading.py")
    pond.write("tests/tier2/deep/test_deep.py")
    pond.changed("tests/tier2/conftest.py")
    assert pond.near() == ["tests/tier2/deep/test_deep.py"]
    pond.changed("tests/tier2/wading.py")
    assert pond.near() == ["tests/tier2/deep/test_deep.py"]


def test_a_changed_stand_in_concerns_the_tests_that_name_it(pond):
    pond.write("tests/stubs/heron", "#!/bin/sh\necho caught\n")
    pond.write("tests/test_heron.py", "STUB = HERE / 'stubs' / 'heron'\n")
    pond.write("tests/test_path.py", "STUB = 'tests/stubs/heron'\n")
    pond.write("tests/test_words.py", "SAID = 'the heron left'\n")
    pond.changed("tests/stubs/heron")
    assert pond.near() == ["tests/test_heron.py", "tests/test_path.py"]


def test_a_test_that_starts_a_command_by_its_file_name_reaches_what_the_command_imports(pond):
    from near_helpers import COMMAND
    pond.write("cast-net", COMMAND % "net", command=True)
    pond.write("tests/test_cast.py", "import subprocess\nsubprocess.run([str(ROOT / 'cast-net')])\n")
    pond.changed("pond/fish.py")
    assert pond.near() == ["tests/test_cast.py", "tests/test_net.py"]


def test_a_module_of_pythons_own_is_not_taken_for_one_of_the_projects_with_its_name(pond):
    pond.write("pond/secrets.py")
    pond.write("tests/test_token.py", "import secrets\n")
    pond.changed("pond/secrets.py")
    assert pond.near() == []


def test_a_module_imported_as_its_neighbour_is_found_beside_the_file(pond):
    pond.write("pond/step.py")
    pond.write("pond/walk.py", "import step\n")
    pond.write("tests/test_walk.py", "import pond.walk\n")
    pond.changed("pond/step.py")
    assert pond.near() == ["tests/test_walk.py"]


def test_a_module_that_was_deleted_concerns_the_tests_that_still_import_it(pond):
    (pond.path / "pond/fish.py").unlink()
    pond.gone = ["pond/fish.py"]
    pond.changed("pond/fish.py", code=" D")
    assert pond.near() == ["tests/test_net.py"]


def test_a_deleted_test_is_not_named(pond):
    pond.gone = ["tests/test_old.py"]
    pond.changed("tests/test_old.py", code=" D")
    assert pond.near() == []


def test_since_a_commit_takes_what_was_committed_and_what_is_not_yet(pond):
    pond.since("pond/fish.py")
    pond.changed("pond/reeds.py", code="??")
    assert pond.near("--since", "abc123") == ["tests/test_net.py", "tests/test_reeds.py"]
    assert ["-C", str(pond.path), "log", "--format=", "--name-only", "-z", "--no-renames", "-m", "abc123...HEAD", "--"] in pond.asked()


def test_files_given_stand_for_what_changed(pond):
    pond.changed("pond/reeds.py")
    assert pond.near("pond/fish.py") == ["tests/test_net.py"]


def test_from_a_folder_inside_the_project_paths_are_as_seen_from_there(pond, monkeypatch):
    monkeypatch.chdir(pond.path / "tests")
    pond.changed("pond/fish.py")
    assert pond.near() == ["test_net.py"]
    assert pond.near("../pond/reeds.py") == ["test_reeds.py"]


def test_nothing_changed_prints_no_line_and_says_so(pond):
    assert pond.run() == (0, "", ("near-tests: nothing has changed since the last commit, so there is no test to name. Given no file, "
                                 "pytest runs the whole suite: --for-pytest prevents it\n"))
    pond.since()
    code, out, err = pond.run("--since", "abc123")
    assert (code, out) == (0, "") and err.startswith("near-tests: nothing has changed since abc123, so")


def test_for_pytest_a_name_that_pytest_does_not_find_stands_for_no_test(pond):
    code, out, err = pond.run("--for-pytest")
    assert (code, out) == (0, "no-test-is-concerned\n")
    assert err == ("near-tests: nothing has changed since the last commit, so there is no test to name: pytest is given a file that is not "
                   "there, so that it stops and does not run the whole suite\n")
    pond.changed("pond/fish.py")
    assert pond.near("--for-pytest") == ["tests/test_net.py"]


def test_a_changed_file_no_test_leads_to_is_named_and_a_document_at_the_top_is_not_followed(pond):
    pond.write("README.md", "# Pond\n")
    pond.write("data/depths.txt", "3\n")
    pond.write("tests/test_docs.py", "NAMES = ['README.md']\n")
    pond.changed("README.md", "data/depths.txt")
    code, out, err = pond.run()
    assert (code, out) == (0, "")
    assert "near-tests: no test leads to data/depths.txt, README.md (a document at the top of the project is not looked for)\n" in err


def test_a_file_that_cannot_be_read_as_python_counts_as_changed_and_is_named(pond):
    pond.write("pond/reeds.py", "def broken(:\n")
    pond.write("old/two.py", "print 'unused'\n")
    pond.changed("pond/fish.py")
    code, out, err = pond.run()
    assert (code, out) == (0, "tests/test_net.py\ntests/test_reeds.py\n")
    assert "near-tests: pond/reeds.py cannot be read as Python, so it counts as changed: " in err
    assert "old/two.py" not in err


def test_a_hostile_file_is_read_and_never_run(pond):
    pond.write("pond/fish.py", "raise SystemExit('ran')\n")
    pond.write("tests/test_odd.py", "# coding: utf-8\nX = 'pond.fish; $(touch x) `y`'\nY = '\\udcff/../..'\nZ = '" + "a." * 50 + "'\n")
    pond.changed("pond/fish.py")
    assert pond.near() == ["tests/test_net.py"]


def test_modules_that_import_each_other_do_not_go_round_for_ever(pond):
    pond.write("pond/fish.py", "from pond import net\n")
    pond.changed("pond/net.py")
    assert pond.near() == ["tests/test_net.py"]


def test_outside_a_repository_it_says_so(pond, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert pond.run() == (3, "", "near-tests: %s is in no git repository\n" % tmp_path)


def test_a_commit_git_does_not_know_is_refused(pond):
    code, out, err = pond.run("--since", "nosuch")
    assert (code, out) == (2, "")
    assert err == "near-tests: git knows no commit nosuch: fatal: ambiguous argument\n"


@pytest.mark.parametrize("commit", ["", "--output=x", "a..b", "a b"])
def test_a_commit_that_is_not_one_name_is_refused_before_git_is_asked(pond, commit):
    code, out, err = pond.run("--since=" + commit)
    assert (code, out) == (2, "")
    assert err == "near-tests: --since takes one commit, not %r\n" % commit


def test_a_file_git_does_not_list_is_refused(pond):
    code, out, err = pond.run("pond/fihs.py")
    assert (code, out, err) == (2, "", "near-tests: pond/fihs.py is no file of this project that git lists\n")


def test_files_and_since_are_not_taken_together_and_a_shortened_flag_is_refused(pond):
    code, out, err = pond.run("--since", "abc123", "pond/fish.py")
    assert (code, out, err) == (2, "", "near-tests: give either --since or files, not both\n")
    code, out, err = pond.run("--sin", "abc123")
    assert (code, out) == (2, "") and "--sin" in err


def test_without_git_it_says_so(pond, monkeypatch):
    monkeypatch.setenv("PATH", str(pond.path))
    assert pond.run() == (3, "", "near-tests: git is not there to say what changed\n")


@pytest.mark.parametrize(("line", "leads"), [
    ("KINDS = ('cast-net', 'reeds')", False), ("MARK = 'cast-net'", False),
    ("CAST = os.path.join(HERE, 'cast-net')", True),
    ("CAST = HERE / 'cast-net'", True), ("CAST = HERE.joinpath('cast-net')", True), ("CAST = '../cast-net'", True),
    ("FAR = 'fish.py'", True)])
def test_outside_the_tests_a_bare_word_is_a_file_only_as_part_of_a_path(pond, line, leads):
    from near_helpers import COMMAND
    pond.write("cast-net", COMMAND % "net", command=True)
    pond.write("pond/reeds.py", line + "\n")
    assert pond.near("pond/fish.py") == ["tests/test_net.py"] + (["tests/test_reeds.py"] if leads else [])
