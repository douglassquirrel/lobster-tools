"""script-guard: three ways round it closed (gardener's Request 145, mends 6 and 7 of its third part, and a quoted value
in front of a command)."""
import pytest

from lobstertools import guard


def claw(command, cwd="/project"):
    return guard.judge(command, guard.CODE, "/project", cwd, temp=("/tmp",))


def ganglion(command):
    return guard.judge(command, guard.NON_CODE, "/project", "/project", temp=("/tmp",))


@pytest.mark.parametrize("command", [
    "KEY='a b c' python3 -c 1", 'A="x" B=2 python3 -c 1', 'A="$(cat f)" B=2 python3 -c 1', "A=a\\ b python3 -c 1",
    "PATH+=':/s' python3 -c 1", "if x; then A='1' python3 -c 1; fi"])
def test_a_quoted_value_in_front_of_a_command_does_not_hide_it(command):
    assert claw(command) == "an inline program (python3 -c)"


def test_a_word_quoted_whole_is_a_command_and_not_a_value():
    assert claw("'A=1' python3 -c 1") is None


@pytest.mark.parametrize("command", [
    "bash /tmp/x.sh -rc", "bash /tmp/x.sh -force", "zsh /tmp/x.sh -c name", "sh -o errexit /tmp/x.sh",
    "bash --rcfile my.rc /tmp/x.sh"])
def test_a_flag_behind_a_scripts_name_is_the_scripts_own(command):
    assert claw(command) == "a script in a temporary folder (/tmp/x.sh)"


def test_a_ganglion_refuses_a_script_with_a_flag_that_has_a_c():
    assert ganglion("sh build.sh -force") == "a shell given a script or standard input (sh)"


@pytest.mark.parametrize("command", [
    "bash -c 'python3 -c 1'", "bash -ec 'python3 -c 1'", "bash -o pipefail -c 'python3 -c 1'",
    "bash -c -x 'python3 -c 1'"])
def test_the_command_of_a_shells_c_is_still_judged(command):
    assert claw(command) == "an inline program (python3 -c)"


@pytest.mark.parametrize("command", [
    "cd /tmp/x && python3 y.py", "cd /tmp/x; python3 y.py", "cd /tmp && cd x && python3 y.py",
    "(cd /tmp/x && python3 y.py)", "env -C /tmp/x python3 y.py", "env --chdir=/tmp/x python3 y.py",
    "nohup env -C /tmp/x python3 y.py"])
def test_a_script_is_looked_for_where_the_line_has_gone(command):
    assert claw(command) == "a script in a temporary folder (y.py)"


@pytest.mark.parametrize("command", [
    "(cd /tmp/x && ls); python3 y.py", "cd \"$SOMEWHERE\" && python3 y.py", "cd - && python3 y.py",
    "cd /project/sub && python3 y.py"])
def test_a_cd_that_does_not_reach_the_script_changes_nothing(command):
    assert claw(command) is None


@pytest.mark.parametrize("command", [". /tmp/x.sh", "source /tmp/x.sh", "cd /tmp && source ./x.sh"])
def test_a_sourced_file_is_judged_as_a_shell_given_it(command):
    assert claw(command).startswith("a script in a temporary folder (")


def test_a_ganglion_refuses_a_sourced_file():
    assert ganglion("source ./run.sh") == "a shell given a script or standard input (source)"


XFAIL = pytest.mark.xfail(strict=True, reason="waiting for the code")


@XFAIL
@pytest.mark.parametrize("command", [
    'P=~/code/x; cd /tmp/t && python3 "$P/kept-scripts/a.py"', 'cd /tmp/t && bash "$P/x.sh"', 'cd /tmp/t && . "$P/env.sh"',
    'cd /tmp/t && python3 "$(git rev-parse --show-toplevel)/x.py"'])
def test_a_script_named_through_a_variable_is_not_known_and_so_not_temporary(command):
    assert claw(command) is None


def test_a_variable_under_a_temporary_folder_is_still_temporary():
    assert claw("python3 /tmp/$X/y.py") == "a script in a temporary folder (/tmp/$X/y.py)"


@XFAIL
@pytest.mark.parametrize("command", [
    "cd /tmp/t && ls; cd - && python3 kept-scripts/a.py", 'cd /tmp/t && ls; cd "$P" && python3 kept-scripts/a.py',
    "cd /tmp/t && ls; cd && python3 kept-scripts/a.py"])
def test_a_cd_that_cannot_be_read_goes_back_to_where_the_line_began(command):
    assert claw(command) is None


def test_so_a_ganglion_still_refuses_a_file_run_after_cd_back():
    assert guard.judge("cd /elsewhere && ls; cd - && . ./tools/run.sh", guard.NON_CODE, "/project", "/project",
                       temp=("/tmp",)) is not None


@pytest.mark.parametrize("command", [
    ". .venv/bin/activate && pytest", 'set -a; . "$HOME/x/env.sh"; set +a', "cd /tmp/x && git status",
    "cd /tmp/x && python3 /kept/p.py", "D=$(cd /tmp/x && pwd); python3 y.py", "cd /tmp/x && env -C /project make",
    "bash -n kept-scripts/a.sh", "bash -lc 'git status'"])
def test_useful_commands_pass_in_a_claw(command):
    assert claw(command) is None


@pytest.mark.parametrize("command", [
    "cd /tmp/x && (python3 y.py)", 'cd "$TMPDIR" && python3 y.py', "bash +x /tmp/x.sh", "bash -O extglob /tmp/x.sh",
    "bash -s a < /tmp/x.sh"])
def test_and_these_are_still_refused(command, monkeypatch):
    monkeypatch.setenv("TMPDIR", "/tmp/session")
    assert claw(command) is not None
