"""terminal.ask_private and nothing_more, and secrets set going by them: a question for something private ends safely, whatever
is typed after it (gardener's Request 137). Each command runs at a real pseudo-terminal; every word is invented."""
import os
import signal
import sys
import time

import pytest

from lobstertools import terminal

PACKAGE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
END = "nothing more is asked: what you type now goes to the shell\n"
PRELUDE = """
import os, select, signal, sys, termios
sys.path.insert(0, %r)
from lobstertools import terminal
def left():
    "What a later reading of the terminal would get."
    got = b""
    while select.select([0], [], [], 0.4)[0]:
        chunk = os.read(0, 4096)
        if not chunk:
            break
        got += chunk
    return got
def mode():
    print("echo", bool(termios.tcgetattr(0)[3] & termios.ECHO), flush=True)
""" % PACKAGE

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")


def at(body):
    return terminal.Terminal([sys.executable, "-B", "-c", PRELUDE + body])


def until(window, word, times=1):
    end = time.monotonic() + 8
    while window.text().count(word) < times:
        assert time.monotonic() < end, window.text()
        time.sleep(0.01)


def type_(window, keys):
    os.write(window.master, keys)


def test_an_empty_answer_asks_again_and_the_answer_is_not_shown():
    with at('print(repr(terminal.ask_private("Word: ", tries=3, last=False)))') as window:
        until(window, "Word: ")
        type_(window, b"\r")
        until(window, "Word: ", 2)
        type_(window, b"plum\r")
        assert window.wait(8) == 0
        assert window.text() == "Word: \nWord: \n'plum'\n"


def test_after_the_last_answer_the_line_is_the_last_on_the_screen():
    with at('terminal.ask_private("Word: ")') as window:
        until(window, "Word: ")
        type_(window, b"plum\r")
        assert window.wait(8) == 0
        assert window.text() == "Word: \n" + END


def test_every_try_empty_gives_nothing_and_says_the_line():
    with at('got = terminal.ask_private("Word: ", tries=2, last=False)\nprint(repr(got))\nterminal.nothing_more()') as window:
        for number in (1, 2):
            until(window, "Word: ", number)
            type_(window, b"\r")
        assert window.wait(8) == 0
        assert window.text() == "Word: \nWord: \n''\n" + END


def test_an_answer_that_may_be_shown_is_shown_as_it_is_typed():
    with at('print(repr(terminal.ask_private("Name: ", shown=True, last=False)))') as window:
        until(window, "Name: ")
        type_(window, b"plux\x7fm\r")
        assert window.wait(8) == 0
        assert window.text() == "Name: plux\b \bm\n'plum'\n"


def test_of_two_answers_pasted_at_once_the_second_reaches_no_later_reading():
    with at('try:\n    terminal.ask_private("Word: ")\nexcept terminal.Refused as why:\n    print(why)\nprint(repr(left()))') as window:
        until(window, "Word: ")
        type_(window, b"one\rtwo\r")
        assert window.wait(8) == 0
        assert window.text() == "Word: \n" + END + "the value has more than one line\nb''\n"


def test_what_was_typed_ahead_while_a_command_refuses_is_thrown_away():
    body = ('signal.signal(signal.SIGUSR1, lambda *_: None)\nprint("ready", flush=True)\nsignal.pause()\n'
            'print("refused")\nterminal.nothing_more()\nprint(repr(left()))')
    with at(body) as window:
        until(window, "ready")
        type_(window, b"my secret words\rand a half")
        until(window, "half")
        window.child.send_signal(signal.SIGUSR1)
        assert window.wait(8) == 0
        assert window.text().endswith("refused\n" + END + "b''\n"), window.text()


@pytest.mark.parametrize("stop", ["ctrl_c", "term"])
def test_a_stop_at_the_question_puts_the_terminal_back_and_says_the_line(stop):
    body = ('try:\n    terminal.ask_private("Word: ")\nexcept terminal.Stopped as why:\n    print(why)\nmode()\nprint(repr(left()))')
    with at(body) as window:
        until(window, "Word: ")
        type_(window, b"half")
        getattr(window, stop)()
        assert window.wait(8) == 0
        assert window.text() == "Word: \n" + END + "stopped at the prompt\necho True\nb''\n"


def test_a_closed_window_at_the_question_gives_no_answer(tmp_path):
    said = tmp_path / "said"
    with at('got = terminal.ask_private("Word: ")\nopen(%r, "w").write(got)' % str(said)) as window:
        until(window, "Word: ")
        type_(window, b"half")
        window.close()
        assert window.wait(8) != 0
    assert not said.exists()


def test_with_no_terminal_to_open_it_says_so_and_nothing_more_says_nothing(tmp_path):
    with pytest.raises(terminal.NoTerminal):
        terminal.ask_private("Word: ", tty=str(tmp_path / "none"))
    terminal.nothing_more(str(tmp_path / "none"))


def vault(tmp_path):
    root = tmp_path / "secrets"
    (root / "demo").mkdir(parents=True, mode=0o700)
    os.chmod(root, 0o700)
    (root / "demo" / "env.sh").write_text("export D_TOKEN='old'\n", encoding="utf-8")
    os.chmod(root / "demo" / "env.sh", 0o600)
    return str(root)


def secrets_set(tmp_path, *argv):
    env = dict(os.environ, HOME=str(tmp_path))
    return terminal.Terminal([sys.executable, "-B", os.path.join(PACKAGE, "secrets"), "set", *argv], env=env)


def test_secrets_set_says_the_line_after_all_it_prints(tmp_path):
    with secrets_set(tmp_path, "demo", "D_TOKEN", "--root", vault(tmp_path)) as window:
        until(window, "(not shown): ")
        type_(window, b"invented-token\r")
        assert window.wait(8) == 0
        assert window.text().endswith("D_TOKEN set in demo (replaced, 14 characters; was 3)\n" + END), window.text()


def test_secrets_set_says_the_line_last_when_stopped(tmp_path):
    with secrets_set(tmp_path, "demo", "D_TOKEN", "--root", vault(tmp_path)) as window:
        until(window, "(not shown): ")
        window.ctrl_c()
        assert window.wait(8) == 130
        assert window.text().endswith("secrets: stopped at the prompt; nothing changed\n" + END), window.text()


def test_secrets_set_says_the_line_when_it_refuses_before_it_asks(tmp_path):
    with secrets_set(tmp_path, "nosuch", "D_TOKEN", "--root", vault(tmp_path)) as window:
        assert window.wait(8) != 0
        assert window.text().endswith(END) and "(not shown)" not in window.text(), window.text()


@pytest.mark.parametrize("flag", ["--dry-run"])
def test_secrets_set_that_asks_nothing_says_no_such_line(tmp_path, flag):
    with secrets_set(tmp_path, "demo", "D_TOKEN", flag, "--root", vault(tmp_path)) as window:
        assert window.wait(8) == 0
        assert window.text().startswith("Would set") and END not in window.text(), window.text()
