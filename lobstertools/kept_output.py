"""What job turn keeps of its command's output (PLAN.md, Request 80): the two streams come through pipes, are passed on as they
come and written to one file, closed to other accounts from the moment it is made. It starts no program. It removes one
thing, in `prune`: files it made itself, beyond the newest KEEP of a queue ("Settled" 126), once they are AGE old and no run
holds them."""
import contextlib
import fcntl
import io
import os
import re
import select
import sys
import threading
import time

QUIET = 1.0                     # once the command has ended: how long nothing may come before a pipe still open is left
MOST = 100 * 1024 * 1024        # past this the folder of kept outputs is said to be large
LIMIT = 100 * 1024 * 1024       # the most one run's file holds
PIECE = 65536
DRAIN = 16                      # pieces: far more than a pipe holds, so a command's own last output is all taken
KEEP = 20                       # the files of a queue that stay
AGE = 24 * 3600                 # nothing changed within this is removed: a file just named to its caller stays to be read
NAME = re.compile(r"\d{8}T\d{6}Z-[A-Za-z0-9._-]+-\d{4,}-\d+\.out\Z")      # as Kept names a file: its time, project, number, process
KEEPS = "LOBSTER_JOB_KEEPS"     # set for job turn's command: "yes" or "no", whether what it prints is kept


def at_terminal():
    return os.isatty(1) or os.isatty(2)


def prune(folder):
    """Remove the run files in FOLDER beyond the newest KEEP by their last change, but none changed within AGE and none that
    a run holds locked, as each run holds its own."""
    with os.scandir(folder) as entries:
        made = sorted(((entry.stat(follow_symlinks=False).st_mtime, entry.name, entry) for entry in entries
                       if NAME.match(entry.name) and entry.is_file(follow_symlinks=False)),
                      key=lambda one: one[:2], reverse=True)
    for changed, _, entry in made[KEEP:]:
        if time.time() - changed < AGE:
            continue
        with contextlib.suppress(OSError), open(entry.path, "rb") as held:     # one that cannot be opened or locked stays
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.remove(entry.path)


def write_whole(fd, data):
    """DATA to FD, all of it."""
    while data:
        data = data[os.write(fd, data):]


keep = write_whole              # what goes to the file


class Kept:
    """One run's file, made now, its name saying whose it is. Raises OSError when it cannot be. SAY takes job turn's lines."""

    def __init__(self, folder, number, project, say):
        os.makedirs(folder, mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)
        self.folder, self.say = folder, say
        self.path = os.path.join(folder, "%s-%s-%04d-%d.out" % (
            time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), re.sub(r"[^A-Za-z0-9._-]", "-", project)[:60], number, os.getpid()))
        self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
        os.fchmod(self.fd, 0o600)
        fcntl.flock(self.fd, fcntl.LOCK_EX)      # held while the run goes on, so that no other run removes it; the system lets go
        first, second = os.fstat(1), os.fstat(2)
        self.joined = (first.st_dev, first.st_ino) == (second.st_dev, second.st_ino)     # one pipe then, so the order stays
        self.lock, self.ended, self.pumps, self.size = threading.Lock(), None, [], 0
        self.whole = True           # the file takes all that is read; False once a write failed or the limit was reached
        self.cut = False            # a pipe was left while it was still being written to
        self.left_open = False

    @property
    def part(self):
        return self.cut or not self.whole

    def start(self, child):
        """Pass on and keep what CHILD, started with pipes, writes."""
        pipes = [(child.stdout, 1)] + ([(child.stderr, 2)] if child.stderr else [])
        self.pumps = [threading.Thread(target=self.pump, args=pipe) for pipe in pipes]
        for pump in self.pumps:
            pump.start()

    def pump(self, source, to):
        """SOURCE to the file and to TO, the caller's descriptor, until it ends; TO becomes None once the caller is gone."""
        quiet_since = time.monotonic()
        while True:
            if select.select([source], [], [], 0.05)[0]:
                data = os.read(source.fileno(), PIECE)
                if not data:
                    return
                self.add(data)
                to = self.pass_on(data, to)
                if to is None and not self.whole:       # nothing to keep and nobody listens: the command ends as it would have
                    source.close()
                    return
                quiet_since = time.monotonic()
                if self.ended is not None and quiet_since - self.ended >= 10 * QUIET:
                    self.leave_while_written(source, to)
                    return
            elif self.ended is not None and time.monotonic() - max(self.ended, quiet_since) >= QUIET:
                self.left_open = True
                return

    def leave_while_written(self, source, to):
        """Somebody still writes, long after the command ended: take what is in the pipe now, then leave it."""
        for _ in range(DRAIN):
            if not select.select([source], [], [], 0)[0]:
                break
            data = os.read(source.fileno(), PIECE)
            if not data:
                return
            self.add(data)
            to = self.pass_on(data, to)
        self.left_open = self.cut = True

    def pass_on(self, data, to):
        """DATA to TO as TO can take it, so that a reader that stops cannot hold the turn once the command has ended."""
        taken = time.monotonic()
        while data and to is not None:
            if select.select([], [to], [], 0.05)[1]:
                try:
                    data = data[os.write(to, data[:select.PIPE_BUF]):]      # so small a write never blocks
                except OSError:
                    return None             # the caller has stopped reading: the copy goes on
                taken = time.monotonic()
            elif self.ended is not None and time.monotonic() - max(self.ended, taken) >= 10 * QUIET:
                if to == 2 or self.joined:          # job turn's own lines would wait on the same reader
                    sys.stderr = io.StringIO()
                self.say("the reader has taken nothing since the command ended: nothing more is passed on to it")
                return None
        return to

    def add(self, data):
        with self.lock:
            if not self.whole:
                return
            room = LIMIT - self.size
            try:
                keep(self.fd, data[:room])
            except OSError as error:
                self.whole = False
                self.say("the output is kept only up to here, in %s: %s; the command runs on"
                         % (self.path, error.strerror or error))
                return
            self.size += min(len(data), room)
            if len(data) > room:
                self.whole = False
                self.say("kept only the first %d MB, in %s" % (LIMIT // (1024 * 1024), self.path))

    def finish(self):
        """The command has ended: take what has come, and let go."""
        self.ended = time.monotonic()
        for pump in self.pumps:
            pump.join()
        if self.left_open:
            self.say("a program the command started still has its output open: what it writes from now on goes nowhere")

    def report(self):
        """Remove the old files; close this one; say when the folder has grown large, and last where the output is."""
        with contextlib.suppress(OSError):
            os.utime(self.path)         # its age is counted from the end of its run, not from its last line
        with contextlib.suppress(OSError):
            prune(self.folder)
        with contextlib.suppress(OSError):
            os.close(self.fd)
        try:
            with os.scandir(self.folder) as entries:
                size = sum(entry.stat().st_size for entry in entries if entry.is_file(follow_symlinks=False))
        except OSError:
            size = 0
        if size > MOST:
            self.say("kept outputs in %s now take %d MB; job turn keeps the last %d and removes older ones"
                     % (self.folder, size // (1024 * 1024), KEEP))
        if self.pumps:          # always the last line, so that a caller who reads only the end hears that a file is there
            how_much = "a part of the output" if not self.whole else "the output up to here" if self.cut else "the whole output"
            self.say("%s is in %s" % (how_much, self.path))
