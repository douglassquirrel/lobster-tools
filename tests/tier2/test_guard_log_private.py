"""script-guard's log is private and holds no value given as NAME= (gardener's Request 145, mend 4)."""
import pytest
from secrets_helpers import mode

XFAIL = pytest.mark.xfail(strict=True, reason="waiting for the code")


@XFAIL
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


@XFAIL
@pytest.mark.parametrize("command, kept", [
    ("TOKEN=abc123 python3 -c 'print(1)'", "TOKEN=…"),
    ("python3 -c 'go()' --token=abc123", "python3 -c 'go()' --token=…")])
def test_the_log_leaves_out_all_from_the_first_value_given_as_name_equals(desk, command, kept):
    assert desk.hook(command, desk.claw())[0] == 2
    assert desk.log("pond-tools")[0]["command"] == kept
