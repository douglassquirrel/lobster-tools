"""terminal.py: what a test that fails leaves behind, and what an exit code says."""
import os
import signal
import subprocess
import sys
import time

import pytest

from lobstertools import terminal



def until(window, word):
    end = time.monotonic() + 6
    while word not in window.text():
        assert time.monotonic() < end, window.text()
        time.sleep(0.01)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_command_that_a_signal_ended_is_not_one_that_cleared_up_and_left_with_143():
    with terminal.Terminal(["/bin/sh", "-c", "kill -TERM $$"]) as window:
        assert window.wait(6) == -signal.SIGTERM
    with terminal.Terminal(["/bin/sh", "-c", "trap 'exit 143' TERM; kill -TERM $$"]) as window:
        assert window.wait(6) == 143


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_when_the_test_fails_the_command_and_its_group_are_ended_and_the_terminal_closed(capfd):
    with pytest.raises(KeyError), terminal.Terminal(["/bin/sh", "-c", "sleep 8 & echo ready; wait"]) as window:
        until(window, "ready")
        raise KeyError("the test's own")
    assert window.child.returncode == -signal.SIGKILL and window.master is None
    with pytest.raises(OSError):
        for _ in range(100):        # what was killed is gone in a moment
            os.killpg(window.child.pid, 0)
            time.sleep(0.02)
    assert capfd.readouterr().err == ""


OUTSIDE = "import subprocess, sys, time\nother = subprocess.Popen(['/bin/sleep', '7.25'], start_new_session=True)\nprint('ready', other.pid, 'x', flush=True)\ntime.sleep(8)"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_program_out_of_its_reach_is_named_when_it_ends_the_command_and_when_waiting_is_over(capfd):
    with terminal.Terminal([sys.executable, "-c", OUTSIDE]) as window:
        until(window, " x")
    first = int(window.text().split()[1])
    assert capfd.readouterr().err == "still running, started by the command and out of its group: %d /bin/sleep 7.25\n" % first
    with terminal.Terminal([sys.executable, "-c", OUTSIDE]) as window:
        until(window, " x")
        second = int(window.text().split()[1])
        with pytest.raises(AssertionError, match="had not ended after 0 seconds; still running, .*: %d /bin/sleep 7.25" % second):
            window.wait(0)
    for number in (first, second):
        assert subprocess.run(["/bin/ps", "-o", "command=", "-p", str(number)], capture_output=True, text=True, check=True).stdout == "/bin/sleep 7.25\n"
        os.kill(number, signal.SIGKILL)
