"""terminal: for tests. A command at a real terminal, stopped as a person stops it, so that the system decides which programs hear of it.
From lobster-tools (github.com/douglassquirrel/lobster-tools), lobstertools/terminal.py, 25 December 2026; it needs nothing but
Python 3.9 or newer on a Mac or Linux, so a project may take a copy along: keep these lines.

    with Terminal([sys.executable, "command.py"]) as window:
        window.ctrl_c()         Ctrl-C typed: the command and every program in its group hear SIGINT
        window.close()          the window closed: the command hears SIGHUP, and then every program in its group
        window.term()           SIGTERM to the command alone, as `kill` sends it
        code = window.wait(10); window.text()       its exit code (-N when signal N ended it), and all that was shown

At the end of the `with`, also when the test has failed, the command is killed with its group if it still runs, and the terminal is closed. What the
command had started in a session of its own (as running.py does) is not reached: what of that still runs is named on standard error, but only when the
command itself had not ended yet, since nobody can say afterwards whose it was.
A test that signals the command alone does not see what a Ctrl-C does to the programs it has started."""
import fcntl
import os
import select
import signal
import subprocess
import sys
import termios
import time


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
