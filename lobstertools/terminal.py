"""terminal: a question for something private (ask_private, nothing_more), and, for tests, a command at a real terminal, stopped as a person stops it, so that the system decides which programs hear of it.
From lobster-tools (github.com/douglassquirrel/lobster-tools), lobstertools/terminal.py, 31 December 2026; it needs nothing but
Python 3.9 or newer on a Mac or Linux, so a project may take a copy along: keep these lines.

    with Terminal([sys.executable, "command.py"]) as window:
        window.ctrl_c()         Ctrl-C typed: the command and every program in its group hear SIGINT
        window.close()          the window closed: the command hears SIGHUP, and then every program in its group
        window.term()           SIGTERM to the command alone, as `kill` sends it
        code = window.wait(10); window.text()       its exit code (-N when signal N ended it), and all that was shown

At the end of the `with`, also when the test has failed, the command is killed with its group if it still runs, and the terminal is closed. What the
command had started in a session of its own (as running.py does) is not reached: what of that still runs is named on standard error, but only when the
command itself had not ended yet, since nobody can say afterwards whose it was.
A test that signals the command alone does not see what a Ctrl-C does to the programs it has started.

    word = ask_private("Passphrase (not shown): ", tries=3)      asks at /dev/tty; what is typed ahead never reaches the shell
    nothing_more()          a command that refuses before it asks: the same end

The limit: throwing away what was typed ahead does not stop what is typed afterwards. So the last line on the screen says
"nothing more is asked: what you type now goes to the shell": print nothing after it."""
import contextlib
import fcntl
import os
import select
import signal
import subprocess
import sys
import termios
import threading
import time

NOTHING_MORE = "nothing more is asked: what you type now goes to the shell"
TTY = "/dev/tty"
STOPS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
GAP = 0.2       # seconds with nothing more from the terminal: what was pasted has all come


class NoTerminal(OSError):
    """There is no terminal to ask on."""


class Stopped(Exception):
    """Ctrl-C, a stop sent, or a terminal that has gone: there is no answer."""


class Refused(ValueError):
    """What was typed is not one line of text: none of it is given."""


def _quiet(saved):
    """SAVED, the terminal's settings, changed to hand over every byte as typed and to show none."""
    quiet = list(saved)
    quiet[0] &= ~(termios.ICRNL | termios.INLCR | termios.IGNCR)     # a return and a newline stay told apart
    quiet[3] &= ~(termios.ICANON | termios.ECHO | termios.ISIG | termios.IEXTEN)
    quiet[6] = list(saved[6])
    quiet[6][termios.VMIN], quiet[6][termios.VTIME] = 1, 0
    return quiet


@contextlib.contextmanager
def _held():
    """The four stops wait at the system's door until the end of this, so that none cuts a putting back short; one that came is
    acted on then. It holds them back from this thread, which is enough in a program of one thread."""
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, [])
    try:
        signal.pthread_sigmask(signal.SIG_BLOCK, STOPS)
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def rest_of_paste(fd):
    """What the terminal still sends, until it has been quiet for GAP: read so that it is thrown away here and never
    reaches the shell, which would show it, try it and keep it in its history."""
    rest = b""
    try:
        while select.select([fd], [], [], GAP)[0]:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            rest += chunk
    except OSError:         # the terminal has gone
        pass
    return rest


def _take(fd, byte, typed, shown):
    """One byte of the answer: into TYPED, or out of it, and on the screen when the answer may be SHOWN."""
    gone = 0
    if byte in (0x7F, 0x08):
        while typed and typed[-1] & 0xC0 == 0x80:
            typed.pop()
        if typed:
            typed.pop()
            gone = 1
    elif byte == 0x15:
        gone = len(typed.decode("utf-8", "replace"))
        typed.clear()
    else:
        typed.append(byte)
        if shown and byte >= 0x20:
            os.write(fd, bytes([byte]))
    if shown and gone:
        os.write(fd, b"\b \b" * gone)


def read_answer(fd, prompt, shown=False):
    """Write PROMPT to the terminal FD and read one line from it, not echoed unless SHOWN, with the terminal out of its
    line mode, so the answer has no length limit (macOS takes 1,024 characters on a line). Return, newline or Ctrl-D
    ends it; Backspace takes back one character, Ctrl-U clears, Ctrl-C raises Stopped. Several lines pasted, bytes
    that are not UTF-8, or a key that is not text (an arrow, Ctrl-Z, Tab) raise Refused. What is typed before the prompt,
    until the terminal has been quiet for GAP, is thrown away. The terminal's settings are put back however it ends, and
    what is still unread is thrown away."""
    saved = termios.tcgetattr(fd)
    typed, after, ended = bytearray(), b"", None
    try:
        termios.tcsetattr(fd, termios.TCSAFLUSH, _quiet(saved))
        if b"\x03" in rest_of_paste(fd):        # typed ahead in more than one piece
            raise Stopped("stopped at the prompt")
        os.write(fd, prompt.encode("utf-8"))
        while ended is None:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                chunk = b""
            if not chunk:
                raise Stopped("the terminal has gone")
            for at, byte in enumerate(chunk):
                if byte in (0x0A, 0x0D, 0x04):
                    ended, after = byte, chunk[at + 1:]
                    break
                if byte == 0x03:
                    raise Stopped("stopped at the prompt")
                _take(fd, byte, typed, shown)
    finally:
        with _held():
            after += rest_of_paste(fd)
            try:
                termios.tcsetattr(fd, termios.TCSAFLUSH, saved)
                os.write(fd, b"\n")
            except (OSError, termios.error):    # the terminal has gone: nothing to put back
                pass
    if after and not (ended == 0x0D and after == b"\n"):        # a return and a newline together end one line
        raise Refused("the value has more than one line")
    try:
        answer = typed.decode("utf-8")
    except UnicodeDecodeError:
        answer = None       # raised below: an error raised here would carry every byte typed
    if answer is None:
        raise Refused("the value is not UTF-8 text")
    if any(ch < " " or "\x7f" <= ch <= "\x9f" for ch in answer):
        raise Refused("a key that is not text was typed (an arrow, Ctrl-Z, a paste's marks)")
    return answer


def nothing_more(tty=TTY):
    """The end of the asking, and of a command that refuses before it asks: throw away what was typed ahead, then say on
    the terminal that what is typed now goes to the shell. Call it once, after everything else the command prints. It
    does not stop what is typed afterwards. Without a terminal, or in the background, it does nothing."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError, AttributeError):
            pass
    try:
        fd = os.open(tty, os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return
    try:
        try:
            if os.tcgetpgrp(fd) != os.getpgrp():
                return          # in the background the terminal is the shell's: touching it would stop the command
        except OSError:
            pass                # not this process's controlling terminal
        with _held():
            saved = termios.tcgetattr(fd)
            try:
                termios.tcsetattr(fd, termios.TCSANOW, _quiet(saved))
                rest_of_paste(fd)
            finally:
                termios.tcsetattr(fd, termios.TCSANOW, saved)      # no waiting for output to drain; tcflush below throws the input away
            os.write(fd, (NOTHING_MORE + "\n").encode("utf-8"))
            termios.tcflush(fd, termios.TCIFLUSH)
    except (OSError, termios.error):
        pass
    finally:
        os.close(fd)


@contextlib.contextmanager
def _stops():
    """A stop sent while a question waits raises Stopped, so that the terminal is put back. In the main thread alone."""
    before = {}

    def stop(*_):
        for number in before:
            signal.signal(number, signal.SIG_IGN)       # a second stop would cut the putting back short
        raise Stopped("stopped at the prompt")

    try:
        if threading.current_thread() is threading.main_thread():
            for number in STOPS:
                if signal.getsignal(number) != signal.SIG_IGN:
                    before[number] = signal.signal(number, stop)
        yield
    finally:
        with _held():
            for number, old in before.items():
                signal.signal(number, old)


def ask_private(prompt, tries=1, shown=False, tty=TTY, last=True):
    """Ask PROMPT at the terminal for something private and give the line typed; "" when every one of TRIES answers was
    empty. The answer is not shown unless SHOWN. What was typed ahead of the question, or after the answer, is thrown
    away. With LAST (the default) nothing_more() is called however this ends; a command that asks again, or prints more,
    gives last=False and calls it itself at its very end. Raises NoTerminal, Stopped (Ctrl-C, SIGTERM, a closed window)
    and Refused (several lines, not UTF-8, a key that is not text).

    For the person: wait for the prompt, since what is typed before it stands readable on the screen. The limit: "all has
    come" means GAP of quiet, so the rest of a paste that pauses longer (a slow line), and what is typed after the end,
    go to the shell all the same. With last=False: catch everything, also a stop, print it, and call nothing_more() last
    of all, also when this raises."""
    try:
        fd = os.open(tty, os.O_RDWR | os.O_NOCTTY)
    except OSError as why:
        raise NoTerminal("no terminal to ask on") from why
    try:
        with _stops():
            answer = ""
            for _ in range(max(1, tries)):
                answer = read_answer(fd, prompt, shown)
                if answer:
                    break
    finally:
        os.close(fd)
        if last:
            nothing_more(tty)
    return answer


class Terminal:
    """ARGV, started as the leading program of a new terminal. OPTIONS: cwd, env, as for subprocess.Popen."""

    def __init__(self, argv, **options):
        self.master, slave = os.openpty()
        self.shown = b""

        def take():
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
        try:
            self.child = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                                          preexec_fn=take, **options)       # noqa: PLW1509  (nothing else gives it the terminal)
        finally:
            os.close(slave)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        left = self.end()
        if left:
            sys.stderr.write(left + "\n")

    def ctrl_c(self):
        os.write(self.master, b"\x03")

    def term(self):
        self.child.send_signal(signal.SIGTERM)

    def close(self):
        """The system tells the leading program alone, at first, and the group once that has ended; a shell tells its group too, and so does this."""
        self._shut()
        if self.child.poll() is None:
            os.killpg(self.child.pid, signal.SIGHUP)

    def text(self):
        """All that was shown so far; to be read now and then by a test whose command writes much."""
        while self.master is not None and select.select([self.master], [], [], 0)[0]:
            try:
                got = os.read(self.master, 65536)
            except OSError:         # the command has ended, on Linux
                break
            if not got:
                break
            self.shown += got
        return self.shown.decode("utf-8", "replace").replace("\r\n", "\n")

    def wait(self, seconds):
        """The exit code; an AssertionError when the command has not ended after SECONDS, and it is ended."""
        end = time.monotonic() + seconds
        while self.child.poll() is None:
            self.text()
            if time.monotonic() > end:
                left = self.end()
                raise AssertionError("the command had not ended after %s seconds; %sshown: %s" % (seconds, left and left + "; ", self.text()))
            time.sleep(0.01)
        self.text()
        return self.child.returncode

    def end(self):
        """Kill the command and its group if it still runs, and close the terminal; in words, what still runs all the same."""
        others = self._others()
        if self.child.poll() is None:
            os.killpg(self.child.pid, signal.SIGKILL)
            self.child.wait()
            others = [words for group, words in others if group != self.child.pid]
        else:
            others = [words for _, words in others]
        self._shut()
        return "still running, started by the command and out of its group: " + ", ".join(others) if others else ""

    def _shut(self):
        self.text()
        if self.master is not None:
            os.close(self.master)
            self.master = None

    def _others(self):
        """(group, "number command line") of each program that the command, or one of these, has started, and of each in its group."""
        listed = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,pgid=,stat=,command="], capture_output=True, check=True).stdout
        rows = [line.split(None, 4) for line in listed.decode("utf-8", "replace").splitlines()]
        rows = [(int(row[0]), int(row[1]), int(row[2]), row[4]) for row in rows if len(row) == 5 and not row[3].startswith("Z")]
        ours, before = {self.child.pid}, 0
        while len(ours) > before:
            before = len(ours)
            ours |= {number for number, parent, group, _ in rows if parent in ours or group == self.child.pid}
        return [(group, "%d %s" % (number, line)) for number, _, group, line in rows if number in ours and number != self.child.pid]
