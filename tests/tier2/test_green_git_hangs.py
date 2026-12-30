"""commit-green can be stopped while git hangs, and does not wait for what git left behind (gardener's Request 145, what
runs and stops, mend 3)."""
import os
import pathlib
import signal
import threading
import time

import pytest

from lobstertools import green

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")
STUB = pathlib.Path(__file__).resolve().parents[1] / "stubs" / "gitslow"
ASK = ["git", "rev-parse", "--short", "HEAD"]


@pytest.fixture
def slow(tmp_path, monkeypatch):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "git").symlink_to(STUB)
    monkeypatch.setenv("PATH", "%s:/usr/bin:/bin" % bin_)
    return tmp_path


def test_what_git_left_holding_its_output_is_not_waited_for(slow, monkeypatch):
    monkeypatch.setenv("GITSLOW", "holds")
    began = time.monotonic()
    code, out = green.start(ASK, str(slow))
    assert (code, out) == (0, "done\n") and time.monotonic() - began < 4


def test_one_stop_waits_for_git_and_a_second_asks_it_to_end(slow, monkeypatch):
    monkeypatch.setenv("GITSLOW", "hangs")
    came = []
    before = signal.signal(signal.SIGINT, lambda signum, frame: came.append(signum))
    timers = [threading.Timer(after, os.kill, (os.getpid(), signal.SIGINT)) for after in (0.3, 0.9)]
    try:
        for timer in timers:
            timer.start()
        began = time.monotonic()
        code, out = green.start(ASK, str(slow))
    finally:
        for timer in timers:
            timer.cancel()
        signal.signal(signal.SIGINT, before)
    assert code != 0 and "git was ended at a second stop" in out
    assert 0.8 < time.monotonic() - began < 4 and came
