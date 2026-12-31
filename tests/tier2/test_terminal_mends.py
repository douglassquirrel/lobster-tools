"""terminal.py's question for something private: gardener's points on Request 137 (M1 to M3, I3). Each on a pseudo-terminal; a stop or a
late piece is put in at the very step it is about, so nothing waits for a clock."""
import io
import os
import pty
import select
import signal
import subprocess
import sys
import termios
import threading
import types

import pytest

from lobstertools import secrets, terminal

PROMPT = "Value (not shown): "
NOT_TEXT = "a key that is not text was typed (an arrow, Ctrl-Z, a paste's marks)"


class Stop(BaseException):
    """What the handlers these tests set raise."""


def settings(fd):
    now = termios.tcgetattr(fd)
    now[3] &= ~getattr(termios, "PENDIN", 0)        # the kernel's own, not a setting
    return now


@pytest.fixture
def window():
    master, slave = pty.openpty()
    yield types.SimpleNamespace(master=master, slave=slave, name=os.ttyname(slave))
    os.close(master)
    os.close(slave)


@pytest.fixture
def handlers():
    """All four stops raise Stop, and are what they were afterwards."""
    def stop(number, frame):
        raise Stop(number)

    before = {number: signal.signal(number, stop) for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)}
    yield stop
    for number, old in before.items():
        signal.signal(number, old)


def answering(window, keys):
    """A person who types KEYS once the prompt has appeared."""
    def work():
        shown = b""
        while not shown.endswith(PROMPT.encode("utf-8")) and select.select([window.master], [], [], 5)[0]:
            shown += os.read(window.master, 1024)
        os.write(window.master, keys)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread


def read(window, keys):
    person = answering(window, keys)
    try:
        return terminal.read_answer(window.slave, PROMPT)
    finally:
        person.join(6)


def test_a_stop_just_after_enter_still_leaves_the_terminal_as_it_was(window, monkeypatch):
    before, taken, real_take, real_rest = settings(window.slave), [], terminal._take, terminal.rest_of_paste
    monkeypatch.setattr(terminal, "_take", lambda *a: (taken.append(1), real_take(*a)))

    def rest(fd):
        if taken:
            signal.raise_signal(signal.SIGTERM)
        return real_rest(fd)

    monkeypatch.setattr(terminal, "rest_of_paste", rest)
    person = answering(window, b"word\n")
    with pytest.raises(terminal.Stopped):
        terminal.ask_private(PROMPT, tty=window.name, last=False)
    person.join(6)
    assert settings(window.slave) == before


# A process of its own: the system's handler for TERM ends it, and no `finally` runs.
KILLED = """
import signal, sys
from lobstertools import terminal
real = terminal.rest_of_paste
def rest(fd):
    signal.raise_signal(signal.SIGTERM)
    return real(fd)
terminal.rest_of_paste = rest
terminal.nothing_more(sys.argv[1])
"""


def test_a_stop_during_nothing_more_still_leaves_the_terminal_as_it_was(window):
    before = settings(window.slave)
    root = os.path.dirname(os.path.dirname(terminal.__file__))
    ran = subprocess.run([sys.executable, "-c", KILLED, window.name], check=False, cwd=root, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
    assert ran.returncode == -signal.SIGTERM, ran.stderr
    assert settings(window.slave) == before


def test_a_stop_while_the_handlers_are_put_back_leaves_every_one_of_them_back(handlers, monkeypatch):
    real, sent = signal.signal, []

    def put(number, handler):
        old = real(number, handler)
        if handler is handlers and not sent:
            sent.append(number)
            signal.raise_signal(signal.SIGTERM)
        return old

    with pytest.raises(Stop), terminal._stops():
        monkeypatch.setattr(signal, "signal", put)
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
        assert signal.getsignal(number) is handlers, number


@pytest.mark.parametrize("keys", [b"ab\x1b[Dc\n", b"ab\x1a\n", b"\x1b[200~abc\x1b[201~\n", b"a\tb\n", "a\u0085b\n".encode("utf-8")],
                         ids=["arrow", "ctrl-z", "paste marks", "tab", "C1"])
def test_a_key_that_is_not_text_is_refused_and_nothing_of_the_answer_given(window, keys):
    with pytest.raises(terminal.Refused) as refused:
        read(window, keys)
    assert str(refused.value) == NOT_TEXT


def test_a_no_break_space_is_text_and_the_second_half_of_something_typed_ahead_is_not_the_answer(window, monkeypatch):
    real = termios.tcsetattr
    late = [b"second half\n"]

    def set_and_then_more_arrives(fd, when, new):
        real(fd, when, new)
        if late:
            os.write(window.master, late.pop())

    monkeypatch.setattr(termios, "tcsetattr", set_and_then_more_arrives)
    assert read(window, "the\u00a0answer\n".encode("utf-8")) == "the\u00a0answer"


def test_the_error_for_bytes_that_are_not_utf_8_carries_none_of_them(window):
    with pytest.raises(terminal.Refused) as refused:
        read(window, b"secret\xff\n")
    assert refused.value.__context__ is None

    with pytest.raises(secrets.Refusal) as refusal:
        secrets.read_value(types.SimpleNamespace(stdin=True), io.BytesIO(b"secret\xff\n"), "demo")
    assert refusal.value.__context__ is None


def test_ctrl_c_typed_while_what_was_typed_ahead_is_thrown_away_still_stops(window, monkeypatch):
    real = termios.tcsetattr
    late = [b"\x03"]

    def set_and_then_more_arrives(fd, when, new):
        real(fd, when, new)
        if late:
            os.write(window.master, late.pop())

    monkeypatch.setattr(termios, "tcsetattr", set_and_then_more_arrives)
    with pytest.raises(terminal.Stopped):
        read(window, b"the answer\n")
