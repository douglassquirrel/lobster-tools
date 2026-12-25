"""terminal: for tests. A command at a real terminal, stopped as a person stops it, so that the system decides which programs hear of it.
From lobster-tools (github.com/douglassquirrel/lobster-tools), lobstertools/terminal.py, 25 December 2026; it needs nothing but
Python 3.9 or newer on a Mac or Linux, so a project may take a copy along: keep these lines.

    window = Terminal([sys.executable, "command.py"])
    window.ctrl_c()         Ctrl-C typed: the command and every program in its group hear SIGINT
    window.close()          the window closed: the command hears SIGHUP, and then every program in its group
    window.term()           SIGTERM to the command alone, as `kill` sends it
    code = window.wait(10); window.text()       its exit code (128 + N when signal N ended it), and all that was shown

A test that signals the command alone does not see what a Ctrl-C does to the programs it has started."""
import fcntl
import os
import select
import signal
import subprocess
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

    def ctrl_c(self):
        os.write(self.master, b"\x03")

    def term(self):
        self.child.send_signal(signal.SIGTERM)

    def close(self):
        """The system tells the leading program alone, at first, and the group once that has ended; a shell tells its group too, and so does this."""
        self.text()
        os.close(self.master)
        self.master = None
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
        """The exit code; an AssertionError when the command has not ended after SECONDS, and it is killed."""
        end = time.monotonic() + seconds
        while self.child.poll() is None:
            self.text()
            if time.monotonic() > end:
                self.child.kill()
                self.child.wait()
                raise AssertionError("the command had not ended after %s seconds; shown: %s" % (seconds, self.text()))
            time.sleep(0.01)
        self.text()
        return 128 - self.child.returncode if self.child.returncode < 0 else self.child.returncode
