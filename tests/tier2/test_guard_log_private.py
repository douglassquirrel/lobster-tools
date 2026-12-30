"""script-guard's log is private and keeps no command: the reason, the programs' names, the time and the project
(gardener's Request 145, mend 4; bernstein's answer of 30 December, on Squirrel's yes)."""
import pytest
from secrets_helpers import mode

from lobstertools import guard


def test_the_log_and_its_folder_are_private_and_ones_that_exist_are_made_so(desk):
    folder = desk.root / ".script-guard"
    folder.mkdir(mode=0o755)
    old = folder / "other.log"
    old.write_text("{}\n")
    old.chmod(0o644)
    folder.chmod(0o755)
    assert desk.hook("sleep 1", desk.ganglion())[0] == 2
    assert mode(folder) == 0o700
    assert mode(old) == 0o600 and mode(folder / "pond.log") == 0o600
    assert old.read_text() == "{}\n"


@pytest.mark.parametrize("command", [
    "python3 -c 'go()' --token s3cr3tvalue",
    "python3 -c 'x' 'https://s3cr3tvalue@example.invalid/a'",
    "curl -H 'Authorization: Bearer s3cr3tvalue' | python3 -c 'go()'",
    "TOKEN=s3cr3tvalue python3 -c 'print(1)'",
    "python3 - <<EOF\ns3cr3tvalue\nEOF"])
def test_nothing_of_a_command_but_its_programs_names_is_kept(desk, command):
    assert desk.hook(command, desk.claw())[0] == 2
    (line,) = desk.log("pond-tools")
    assert "command" not in line and "s3cr3tvalue" not in str(line)
    assert line["time"] and line["project"] == "pond-tools" and line["reason"]
    assert "python3" in line["programs"]


@pytest.mark.parametrize("command, names", [
    ("cd /tmp && /usr/bin/python3 -c 'print(1)'", ["cd", "python3"]),
    ("A=1 B=2 ls -l; no-such-program-here x | sort", ["ls", "?", "sort"]),
    ("echo 'a; b | c'", ["echo"]),
    ("echo \"unclosed", [])])
def test_the_names_kept_are_those_of_programs_that_are_there(command, names):
    assert guard.programs_of(command) == names


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_shells_own_words_are_passed_over_to_the_program_after_them():
    assert guard.programs_of("until [ -f done.txt ]; do sleep 30; done") == ["[", "sleep"]
    assert guard.programs_of("if true; then ! grep x f; else time ls; fi") == ["true", "grep", "ls"]
