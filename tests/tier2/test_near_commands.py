"""near-tests --commands: which commands can load what changed (Request 52, from film-director-tools)."""
import pytest
from near_helpers import COMMAND

NOT_SEEN = ("near-tests: not seen: a command that reaches the change by a name put together as it runs, through a program that is "
            "not Python, through Python code given with -c, or by reading a whole folder\n")


@pytest.fixture
def shop(pond):
    pond.write("cast-net", COMMAND % "net", command=True)
    pond.write("cut-reeds", COMMAND % "reeds", command=True)
    return pond


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_each_command_is_said_to_load_what_changed_or_not(shop):
    shop.changed("pond/fish.py")
    assert shop.run("--commands") == (0, "loads    cast-net\nneither  cut-reeds\n", NOT_SEEN)


def test_an_import_inside_a_function_counts(shop):
    shop.write("pond/reeds.py", "def main():\n    from pond import fish\n")
    assert shop.near("--commands", "pond/fish.py") == ["loads    cast-net", "loads    cut-reeds"]


def test_a_file_copied_to_a_server_by_its_name_is_told_apart_from_an_import(shop):
    shop.write("pond/far.py", "import json\n")
    shop.write("pond/reeds.py", "import os\nFAR = os.path.join(HERE, 'far.py')\n\n\ndef main():\n    return f'{RUN}/far.py'\n")
    assert shop.near("--commands", "pond/far.py") == ["names    cut-reeds", "neither  cast-net"]


def test_what_a_named_file_loads_is_reached_by_name_too(shop):
    shop.write("pond/far.py", "import mud\n")
    shop.write("pond/mud.py")
    shop.write("pond/reeds.py", "FAR = 'far.py'\n")
    assert shop.near("--commands", "pond/mud.py") == ["names    cut-reeds", "neither  cast-net"]


def test_a_module_no_command_reaches_leaves_them_all_in_neither(shop):
    shop.write("pond/spare.py")
    assert shop.near("--commands", "pond/spare.py") == ["neither  cast-net", "neither  cut-reeds"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_command_that_is_not_python_is_said_to_be_unreadable_and_a_plain_file_is_no_command(shop):
    shop.write("drain", "#!/bin/sh\nexec python3 -m pond.fish\n", command=True)
    shop.write("notes", "drain it\n")
    shop.changed("pond/fish.py")
    code, out, err = shop.run("--commands")
    assert (code, out) == (0, "loads    cast-net\nneither  cut-reeds\nunread   drain\n")
    assert err == "near-tests: drain is not Python, so what it loads is not known\n" + NOT_SEEN


def test_a_command_that_is_itself_changed_loads_what_changed(shop):
    assert shop.near("--commands", "cut-reeds") == ["loads    cut-reeds", "neither  cast-net"]


def test_what_the_server_loads_of_the_change_is_named(shop):
    shop.write("runner/go.py", "import tide\n")
    shop.write("runner/tide.py", "from pond import fish\n")
    shop.write("runner/flows/one.json", "{}\n")
    shop.changed("pond/fish.py", "runner/flows/one.json", "pond/reeds.py")
    assert shop.near("--commands", "--server", "runner") == [
        "loads    cast-net", "loads    cut-reeds", "server   pond/fish.py", "server   runner/flows/one.json"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_when_the_server_loads_nothing_of_the_change_it_says_that_its_copy_can_stay(shop):
    shop.write("runner/go.py", "import json\n")
    shop.write("pond/far.py")
    shop.changed("pond/fish.py")
    code, out, err = shop.run("--commands", "--server", "runner", "--server", "pond/far.py")
    assert (code, out) == (0, "loads    cast-net\nneither  cut-reeds\n")
    assert err == "near-tests: nothing the server loads has changed: its copy need not follow\n" + NOT_SEEN


def test_nothing_changed_prints_no_line(shop):
    assert shop.run("--commands") == (0, "", "near-tests: nothing has changed since the last commit\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_what_goes_with_the_other_form_is_refused(shop):
    assert shop.run("--server", "runner", "pond/fish.py") == (2, "", "near-tests: --server goes with --commands\n")
    assert shop.run("--commands", "--for-pytest", "pond/fish.py") == (
        2, "no-test-is-concerned\n", "near-tests: --for-pytest goes without --commands\n")
    assert shop.run("--commands", "--server", "nowhere", "pond/fish.py") == (
        2, "", "near-tests: nowhere is no file or folder of this project that git lists\n")


def test_a_file_that_cannot_be_read_as_python_makes_its_commands_doubtful(shop):
    shop.write("pond/reeds.py", "def broken(:\n")
    code, out, err = shop.run("--commands", "pond/fish.py")
    assert (code, out) == (0, "loads    cast-net\nloads    cut-reeds\n")
    assert "near-tests: pond/reeds.py cannot be read as Python, so it counts as changed: " in err
