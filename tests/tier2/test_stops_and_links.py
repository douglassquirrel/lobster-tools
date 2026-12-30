"""A stop between two writes, and a command reached through a link (gardener's Request 145, mail mends 7 and 10, and the
line a held stop hid)."""
import os
import pathlib
import signal
import subprocess
import sys

import pytest
from history_helpers import shed  # noqa: F401  (the fixture)
from test_move_history import BEFORE, MOVED
from test_own_copy import HI, send_hi

from lobstertools import move

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")
TOP = pathlib.Path(__file__).resolve().parents[2]


def test_a_stop_in_the_middle_of_a_move_waits_until_both_files_are_in_place(shed, monkeypatch):  # noqa: F811
    real = move.put

    def stop_after_the_history(place, temp):
        real(place, temp)
        if place.shown.startswith("old"):
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(move, "put", stop_after_the_history)
    with pytest.raises(KeyboardInterrupt):
        shed.run(*BEFORE)
    assert shed.old.read_bytes() == MOVED
    assert b"Moved by move-history" in shed.diary.read_bytes()
    assert not list(shed.project.rglob("*.partial"))


def test_a_stop_that_waited_between_the_two_copies_says_the_letter_went(run, root, two, monkeypatch):
    real = os.rename

    def stop_after_the_first(src, dst):
        real(src, dst)
        if os.path.dirname(dst) == str(root / "b" / "new"):
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(os, "rename", stop_after_the_first)
    out_said = []
    real_print = print

    def seen(*words, **how):
        out_said.append(" ".join(map(str, words)))
        real_print(*words, **how)

    monkeypatch.setattr("builtins.print", seen)
    with pytest.raises(KeyboardInterrupt):
        send_hi(run, root, two)
    assert any("stopped, but %s was delivered to b; do not send it again" % HI in line for line in out_said)


@pytest.mark.parametrize("name", ["lobster-mail", "request", "session-check"])
def test_a_command_reached_through_a_link_starts_and_leaves_no_bytecode(tmp_path, name):
    link = tmp_path / name
    link.symlink_to(TOP / name)
    env = {key: value for key, value in os.environ.items() if key != "PYTHONDONTWRITEBYTECODE"}
    done = subprocess.run([sys.executable, "-X", "pycache_prefix=%s" % (tmp_path / "cache"), str(link), "--help"],
                          capture_output=True, text=True, cwd=str(tmp_path), env=env, check=False)
    assert done.returncode == 0, done.stderr
    assert not list((tmp_path / "cache").rglob("mail*.pyc"))
