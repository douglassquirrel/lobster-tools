"""gardener's Request 98: twelve points on near-tests."""
import os
import platform

import pytest

from lobstertools import check

AUTOUSE = ("import pytest\nfrom pond import fish\n\n\n@pytest.fixture(autouse=True)\ndef wet():\n    return fish\n")


# 1: a bare conftest.py or __init__.py in a string says nothing about which

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_bare_conftest_or_init_name_in_a_string_links_to_none(pond):
    pond.write("tests/tier2/conftest.py", "from pond import fish\n")
    pond.write("pond/rules.py", "NAMES = ('conftest.py', '__init__.py', './conftest.py')\n")
    pond.write("tests/test_rules.py", "from pond import rules\n")
    assert pond.near("pond/fish.py") == ["tests/test_net.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_with_a_folder_given_the_name_links_to_that_file_only(pond):
    pond.write("tests/tier2/conftest.py", "")
    pond.write("other/conftest.py", "")
    pond.write("pond/rules.py", "PATH = 'tier2/conftest.py'\n")
    pond.write("tests/test_rules.py", "from pond import rules\n")
    assert pond.near("tests/tier2/conftest.py") == ["tests/test_rules.py"]
    assert pond.near("other/conftest.py") == []


# 2: tests named only because a file cannot be read are counted apart

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_tests_named_only_for_an_unreadable_file_are_counted_apart(pond):
    pond.write("pond/broken.py", "def broken(:\n")
    pond.write("tests/test_broken_user.py", "from pond import broken\n")
    code, out, err = pond.run("pond/fish.py")
    assert code == 0
    assert out.splitlines() == ["tests/test_broken_user.py", "tests/test_net.py"]
    version = platform.python_version()
    assert ("near-tests: 1 of 3 test files; 1 more only because pond/broken.py cannot be read as Python %s; 1 left out\n"
            % version) in err
    assert "pond/broken.py cannot be read as Python %s, so it counts as changed" % version in err


def test_a_test_that_the_change_also_reaches_is_counted_once(pond):
    pond.write("pond/broken.py", "def broken(:\n")
    pond.write("tests/test_both.py", "from pond import broken, fish\n")
    _, out, err = pond.run("pond/fish.py")
    assert out.splitlines() == ["tests/test_both.py", "tests/test_net.py"]
    assert "near-tests: 2 of 3 test files; 1 left out\n" in err
    assert "only because" not in err


# 3: --commands says how many commands it looked at

@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("changed", [("pond/fish.py",), ()])
def test_commands_says_when_there_is_no_command(pond, changed):
    pond.write("bin/net", "#!/usr/bin/env python3\nfrom pond import net\n", command=True)
    pond.changed(*changed)
    code, out, err = pond.run("--commands")
    assert (code, out) == (0, "")
    assert "near-tests: no command at the top of the project\n" in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_commands_says_how_many_it_looked_at(pond):
    pond.write("net", "#!/usr/bin/env python3\nfrom pond import net\n", command=True)
    pond.write("reeds", "#!/usr/bin/env python3\nfrom pond import reeds\n", command=True)
    pond.changed("pond/fish.py")
    code, _, err = pond.run("--commands")
    assert code == 0
    assert "near-tests: 2 commands looked at\n" in err


# 4: a fixture named in a helper outside the conftest's folder

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_fixture_named_in_a_helper_elsewhere_is_followed(pond):
    pond.write("tests/conftest.py", "import pytest\nfrom pond import fish\nfrom pondtest.fixtures import bath\n\n\n"
               "@pytest.fixture\ndef water():\n    return fish\n")
    pond.write("pondtest/__init__.py")
    pond.write("pondtest/fixtures.py", "import pytest\n\n\n@pytest.fixture\ndef bath(water):\n    return water\n")
    pond.write("tests/test_bath.py", "def test_bath(bath):\n    pass\n")
    assert pond.near("pond/fish.py") == ["tests/test_bath.py", "tests/test_net.py"]


# 5: symbolic links

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_change_to_what_a_link_points_at_concerns_what_loads_the_link(pond):
    pond.write("pond/shared.py", "VALUE = 1\n")
    (pond.path / "tests").mkdir(exist_ok=True)
    os.symlink("../pond/shared.py", str(pond.path / "tests" / "shared.py"))
    pond.write("tests/test_shared.py", "import shared\n")
    assert pond.near("pond/shared.py") == ["tests/test_shared.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_link_to_data_is_followed_and_is_still_not_python(pond):
    pond.write("config/flows.json", "{}\n")
    pond.write("runner/go.py", "FLOWS = HERE / 'active.json'\n")
    os.symlink("../config/flows.json", str(pond.path / "runner" / "active.json"))
    pond.changed("config/flows.json")
    code, out, err = pond.run("--commands", "--server", "runner")
    assert code == 0
    assert "server names config/flows.json\n" in out
    assert "runner/active.json: not Python" in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_linked_folder_is_said_to_be_passed_over(pond):
    os.symlink("pond", str(pond.path / "linked"))
    pond.gone = ["linked"]
    code, _, err = pond.run("pond/fish.py")
    assert code == 0
    assert "near-tests: linked is a link to a folder: what is under it is not followed\n" in err


def test_links_that_lead_nowhere_in_the_project_are_left_alone(pond):
    outside = pond.path.parent / "elsewhere.py"
    outside.write_text("VALUE = 1\n", encoding="utf-8")
    os.symlink(str(outside), str(pond.path / "tests" / "outside.py"))
    os.symlink("nothing.py", str(pond.path / "tests" / "dangling.py"))
    os.symlink("circle.py", str(pond.path / "tests" / "circle.py"))
    pond.gone = ["tests/dangling.py", "tests/circle.py"]
    code, out, _ = pond.run("pond/fish.py")
    assert (code, out) == (0, "tests/test_net.py\n")


# 6: join, imported by itself

@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("imported", ["from os.path import join", "from posixpath import join", "from os.path import join as j"])
def test_an_imported_join_makes_its_words_parts_of_a_path(pond, imported):
    pond.write("card", "#!/bin/sh\n")
    name = imported.split()[-1]
    pond.write("pond/go.py", "%s\nCARD = %s(HERE, 'card')\n" % (imported, name))
    pond.write("tests/test_go.py", "from pond import go\n")
    assert pond.near("card") == ["tests/test_go.py"]


def test_a_join_of_the_projects_own_is_no_path(pond):
    pond.write("card", "#!/bin/sh\n")
    pond.write("pond/go.py", "def join(a, b):\n    return a\n\n\nCARD = join(HERE, 'card')\n")
    pond.write("tests/test_go.py", "from pond import go\n")
    assert pond.near("card") == []


# 7: options before -m

@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("command", [
    "subprocess.run([sys.executable, '-B', '-m', 'pond'])",
    "subprocess.run(['python3', '-X', 'dev', '-W', 'error', '-I', '-m', 'pond'])",
    "subprocess.run(['python3', '-Xdev', '-BI', '-Werror', '-m', 'pond'])",
    "subprocess.run(['python3', '-Im', 'pond'])",
    "subprocess.run(['python3', '-mpond'])",
    "os.system('python3 -u -E -m pond')",
])
def test_options_before_m_are_passed_over(pond, command):
    pond.write("pond/__main__.py", "from pond import fish\n")
    pond.write("tests/test_cli.py", command + "\n")
    assert pond.near("pond/fish.py") == ["tests/test_cli.py", "tests/test_net.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("command", [
    "subprocess.run(['python3', 'run.py', '-m', 'pond'])",
    "subprocess.run(['python3', '-c', 'pass', '-m', 'pond'])",
    "os.system('python3 -B run.py -m pond')",
    "subprocess.run(['python3', OPTION, '-m', 'pond'])",
])
def test_an_m_that_is_not_pythons_is_not_followed_and_the_limit_is_said(pond, command):
    pond.write("pond/__main__.py", "from pond import fish\n")
    pond.write("tests/test_cli.py", command + "\n")
    code, out, err = pond.run("pond/fish.py")
    assert (code, out) == (0, "tests/test_net.py\n")
    assert "a -m it cannot read" in err


# 8: an autouse fixture handed on by a package

@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("handed_on", ["from .water import wet\n", "from .water import *\n", "from .more import wet\n"])
def test_an_autouse_fixture_handed_on_by_a_package_concerns_every_test_beneath(pond, handed_on):
    pond.write("wetfix/__init__.py", handed_on)
    pond.write("wetfix/more.py", "from .water import wet\n")
    pond.write("wetfix/water.py", AUTOUSE)
    pond.write("checks/conftest.py", "from wetfix import wet\n")
    pond.write("checks/test_dry.py", "def test_dry():\n    pass\n")
    assert pond.near("pond/fish.py") == ["checks/test_dry.py", "tests/test_net.py"]


# 9: git is asked about this repository, whatever the caller's environment says

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_git_is_given_no_word_of_another_repository(monkeypatch):
    given = []

    class Done:
        returncode, stdout, stderr = 0, b"", b""

    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_COMMON_DIR"):
        monkeypatch.setenv(name, "/another")
    monkeypatch.setattr(check.subprocess, "run", lambda _argv, **options: given.append(options["env"]) or Done())
    check.run_git("/here", ["status"])
    assert not {"GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_COMMON_DIR"} & set(given[0])
    assert given[0]["GIT_OPTIONAL_LOCKS"] == "0"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_log_is_asked_without_signatures(pond):
    pond.since("pond/fish.py")
    pond.near("--since", "abc123")
    assert [args for args in pond.asked() if "log" in args] and all(
        "--no-show-signature" in args for args in pond.asked() if "log" in args)


# 10: a name that $( ) would split

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_file_whose_name_would_be_split_is_named(pond):
    pond.write("tests/test_two words.py", "from pond import fish\n")
    code, out, err = pond.run("--for-pytest", "pond/fish.py")
    assert code == 0
    assert "tests/test_two words.py\n" in out
    assert ("near-tests: tests/test_two words.py has a space or a line break in its name: $(near-tests --for-pytest) "
            "splits it, so give it to pytest by itself\n") in err


def test_without_for_pytest_nothing_is_said_of_splitting(pond):
    pond.write("tests/test_two words.py", "from pond import fish\n")
    assert "splits it" not in pond.run("pond/fish.py")[2]


# 12: pytest's dotted and newer settings files

@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("settings", [".pytest.ini", "pytest.toml", ".pytest.toml"])
def test_every_settings_file_of_pytests_may_concern_every_test(pond, settings):
    pond.write(settings)
    code, _, err = pond.run(settings)
    assert code == 0
    assert settings + " may concern every test" in err
