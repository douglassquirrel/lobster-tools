"""What job turn keeps of its command's output (PLAN.md, Request 80): the two streams come through pipes, are passed on as they
come and written to one file, closed to other accounts from the moment it is made. It starts no program and removes nothing."""
import os
import select
import threading
import time

QUIET = 1.0                     # once the command has ended: how long nothing may come before a pipe still open is left
MOST = 100 * 1024 * 1024        # past this the folder of kept outputs is said to be large


def at_terminal():
    return os.isatty(1) or os.isatty(2)


def write_whole(fd, data):
    """DATA to FD, all of it."""
    while data:
        data = data[os.write(fd, data):]


keep = write_whole              # what goes to the file


class Kept:
    """One run's file, made now. Raises OSError when it cannot be. SAY takes job turn's lines."""

    def __init__(self, folder, number, say):
        os.makedirs(folder, mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)
        self.folder, self.say = folder, say
        self.path = os.path.join(folder, "%s-%04d-%d.out" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), number, os.getpid()))
        self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
        os.fchmod(self.fd, 0o600)
        first, second = os.fstat(1), os.fstat(2)
        self.joined = (first.st_dev, first.st_ino) == (second.st_dev, second.st_ino)     # one pipe then, so the order stays
        self.lock, self.ended, self.left_open, self.whole, self.pumps = threading.Lock(), None, False, True, []

    def start(self, child):
        """Pass on and keep what CHILD, started with pipes, writes."""
        pipes = [(child.stdout, 1)] + ([(child.stderr, 2)] if child.stderr else [])
        self.pumps = [threading.Thread(target=self.pump, args=pipe) for pipe in pipes]
        for pump in self.pumps:
            pump.start()

    def pump(self, source, to):
        last = time.monotonic()
        while True:
            if select.select([source], [], [], 0.05)[0]:
                data = os.read(source.fileno(), 65536)
                if not data:
                    return
                last = time.monotonic()
                if to is not None:
                    try:
                        write_whole(to, data)
                    except OSError:
                        to = None           # the caller has stopped reading: the copy goes on
                self.add(data)
            ended = self.ended
            if ended is not None and (time.monotonic() - max(ended, last) >= QUIET or time.monotonic() - ended >= 10 * QUIET):
                self.left_open = True
                return

    def add(self, data):
        with self.lock:
            if not self.whole:
                return
            try:
                keep(self.fd, data)
            except OSError as error:
                self.whole = False
                self.say("the output is no longer kept: %s; the command runs on" % (error.strerror or error))

    def finish(self):
        """The command has ended: take what has come, and let go."""
        self.ended = time.monotonic()
        for pump in self.pumps:
            pump.join()
        if self.left_open:
            self.say("a program the command started still has its output open: what it writes from now on goes nowhere")

    def report(self):
        """Close the file; say when the folder has grown large, and last where the whole output is."""
        os.close(self.fd)
        try:
            with os.scandir(self.folder) as entries:
                size = sum(entry.stat().st_size for entry in entries if entry.is_file(follow_symlinks=False))
        except OSError:
            size = 0
        if size > MOST:
            self.say("kept outputs in %s now take %d MB; job turn removes none: move away the old ones by hand"
                     % (self.folder, size // (1024 * 1024)))
        if self.pumps and self.whole:
            self.say("the whole output is in %s" % self.path)
