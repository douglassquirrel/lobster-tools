"""job turn --on NAME: one commit's tree and a command go to another Mac over ssh, and its output and one result come back
(qiang's Request 46; PLAN.md). This Mac opens the line and nothing that comes back is unpacked or run: only framed bytes are read.
The program of the far side is remote_agent.py, sent down the line; the command line ssh is given is fixed text, so no argument
is ever part of a shell line. ssh is the one program started here, from start_ssh."""
import contextlib
import io
import json
import os
import posixpath
import re
import select
import shlex
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import types

from lobstertools.cleancopy import CannotCopy

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
SETTINGS = ("HOST", "USER", "KEY", "KNOWN_HOSTS", "MACHINE")
NO_ANSWER = 121
NEEDS = "requirements-dev.txt"
BEAT, SILENCE, ANSWERS_WITHIN = 5, 60, 20       # seconds: between heartbeats; of silence that ends a run there; after a stop
PIECE = 65536
TOOLS = os.environ.get("LOBSTER_ON_TOOLS") or os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
BOOT = "import sys\nr=sys.stdin.buffer\nexec(compile(r.read(int(r.readline())),'remote_agent','exec'))"
REMOTE = "/usr/bin/python3 -I -B -c %s" % shlex.quote(BOOT)


class Refused(Exception):
    """Nothing is sent: what to say."""


def this_machine():
    try:
        return os.uname().nodename.partition(".")[0]
    except OSError:
        return ""


def tools_tar(folder):
    """prepare-venv and the modules it may import, as they are in this checkout: the named step that makes a venv there."""
    held = io.BytesIO()
    package = os.path.join(folder, "lobstertools")
    with tarfile.open(fileobj=held, mode="w") as tar:
        tar.add(os.path.join(folder, "prepare-venv"), arcname="prepare-venv")
        for name in sorted(os.listdir(package)):
            if name.endswith(".py"):
                tar.add(os.path.join(package, name), arcname="lobstertools/" + name)
    return held.getvalue()


# What the claw's own marks (export-ignore) keep out of `git archive` stays here, but for what --with names.

def asked(paths):
    """--with's PATHS, each a plain path in the commit from the top of its tree; Refused for any other."""
    for given in paths:
        if not given or given.startswith(("-", "/")) or ".." in given.split("/") or posixpath.normpath(given) == ".":
            raise Refused("--with takes a path in the commit, file or folder, from the top of its tree, not %r" % given)
    return [posixpath.normpath(given) for given in paths]


def below(path, name):
    return path == name or path.startswith(name + "/")


def left_out(clean, every, tar_path):
    """Of EVERY file of the commit ({path: (mode, hash)}), those that the tar file made by git archive does not hold."""
    with tarfile.open(tar_path) as tar:
        sent = set(tar.getnames())
    return {path: about for path, about in every.items() if path not in sent}


def put_in(tar_path, clean, files):
    """Add FILES of the commit ({path: (mode, hash)}) to the tar file, as the commit has them. With nothing to add the file
    is left as git made it: appending writes git's global header a second time, and a tar that ends with one cannot be read."""
    if not files:
        return
    with tarfile.open(tar_path, "a") as tar:
        for path, (mode, digest) in sorted(files.items()):
            member, data = tarfile.TarInfo(path), clean.blob(digest)
            member.mtime = int(time.time())
            if mode == "120000":
                member.type, member.linkname = tarfile.SYMTYPE, data.decode("utf-8", "surrogateescape")
                tar.addfile(member)
            else:
                member.size, member.mode = len(data), 0o755 if mode == "100755" else 0o644
                tar.addfile(member, io.BytesIO(data))


def stayed(left):
    """The line that says what stayed out, so that a red there is not looked for in the code."""
    places = sorted({path.partition("/")[0] + ("/" if "/" in path else "") for path in left})
    return "left out by its claw's own marks: %d file%s under %s (--with PATH sends one)" % (
        len(left), "" if len(left) == 1 else "s", ", ".join(places))


def ssh_argv(user, host, key, known_hosts):
    options = ("BatchMode=yes", "IdentitiesOnly=yes", "IdentityAgent=none", "ForwardAgent=no", "ForwardX11=no",
               "ClearAllForwardings=yes", "StrictHostKeyChecking=yes", "UserKnownHostsFile=" + known_hosts,
               "ConnectTimeout=10", "ServerAliveInterval=15", "ServerAliveCountMax=4")
    argv = ["ssh", "-F", "none", "-4", "-T", "-i", key]
    for option in options:
        argv += ["-o", option]
    return argv + ["--", "%s@%s" % (user, host), REMOTE]


def start_ssh(argv):
    """The one place this module starts a program. A session of its own, so that a Ctrl-C at the terminal reaches job turn alone,
    which tells the other side to stop."""
    return subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True)


class Remote:
    """One run to send to the Mac NAME; refused, before anything is sent, where it cannot or must not be."""

    def __init__(self, name, setting, claw, clean, command, needs, named=()):
        if not NAME.match(name):
            raise Refused("--on takes a plain name of letters, figures, - and _, not %r" % name)
        found = {word: setting("ON_%s_%s" % (name, word)) for word in SETTINGS}
        missing = ["ON_%s_%s" % (name, word) for word in SETTINGS if not found[word]]
        if missing:
            raise Refused("--on %s: ~/.lobster-tools.conf does not say %s" % (name, ", ".join(missing)))
        if found["MACHINE"].lower() == this_machine().lower():
            raise Refused("--on %s: %s is this Mac; a run for it needs no --on" % (name, found["MACHINE"]))
        if claw != "code":
            raise Refused("only a claw's commit is sent to another Mac: the nearest lobster.conf must say KIND=code")
        if needs is None and clean.holds(NEEDS):
            needs = NEEDS
        elif needs is not None and (os.path.isabs(needs) or not clean.holds(os.path.normpath(needs))):
            raise Refused("--needs: %s is not in commit %s" % (needs, clean.commit))
        clean.command(command)          # refuses a program that the commit does not hold
        self.name, self.clean, self.command, self.needs = name, clean, command, needs
        self.user, self.host, self.machine = found["USER"], found["HOST"], found["MACHINE"]
        self.argv = ssh_argv(self.user, self.host, found["KEY"], found["KNOWN_HOSTS"])
        self.started, self.result = False, None
        self.named = asked(named)
        if self.named:
            self.check_named()

    def check_named(self):
        """Refuse a name of --with that adds nothing: one the commit does not have, or one that is sent as it is."""
        every = self.clean.files()
        with tempfile.TemporaryDirectory(prefix="job-turn-on-") as folder:
            tree = os.path.join(folder, "tree.tar")
            self.clean.archive(tree)
            left = left_out(self.clean, every, tree)
        for name in self.named:
            if not any(below(path, name) for path in left):
                there = any(below(path, name) for path in every)
                raise Refused("--with: %s is %s" % (name, "not left out: it is sent as it is" if there
                                                    else "not in commit %s" % self.clean.commit))

    def tree(self, path, say):
        """The tar file PATH of what is sent: the commit as git archive keeps it, and what --with names of the rest."""
        self.clean.archive(path)
        left = left_out(self.clean, self.clean.files(), path)
        added = {file: about for file, about in left.items() if any(below(file, name) for name in self.named)}
        put_in(path, self.clean, added)
        if len(left) > len(added):
            say(stayed(set(left) - set(added)))

    def where(self):
        return "%s (%s@%s)" % (self.name, self.user, self.host)

    def extra(self):
        """What the record of the run says of the other Mac."""
        answer = self.result or {}
        return {"on": self.name, **({"with": self.named} if self.named else {}),
                **{word: answer[word] for word in ("machine", "macos", "python") if word in answer}}

    def run(self, say, stop, kept=None):
        """Send the run and pass on what comes back; the command's exit code, NO_ANSWER, or 128+N after stop N."""
        project = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.basename(self.clean.top)).strip("-.") or "project"
        request = {"machine": self.machine, "run": os.urandom(8).hex(), "project": project, "commit": self.clean.commit,
                   "within": self.clean.within, "argv": self.command, "needs": self.needs, "silence": SILENCE}
        with tempfile.TemporaryDirectory(prefix="job-turn-on-") as folder:
            try:
                tree = os.path.join(folder, "tree.tar")
                self.tree(tree, say)
                with open(tree, "rb") as handle:
                    files = {"tools.tar": tools_tar(TOOLS), "tree.tar": handle.read()}
            except (CannotCopy, OSError) as why:
                say("nothing was sent: the tree of commit %s cannot be packed: %s" % (self.clean.commit, why))
                return NO_ANSWER
        say("sending commit %s to %s" % (self.clean.commit, self.name))
        try:
            child = start_ssh(self.argv)
        except OSError as problem:
            say("no answer from %s: ssh cannot be started: %s" % (self.name, problem.strerror or problem))
            return NO_ANSWER
        with passing(kept) as out:
            return Talk(self, child, request, files, say, stop, out).hold()


@contextlib.contextmanager
def passing(kept):
    """(where the command's output is written, where its errors): this program's own two streams, or with KEPT the pipes that
    it passes on and keeps."""
    if not kept:
        yield 1, 2
        return
    reads, writes = zip(*(os.pipe() for _ in range(1 if kept.joined else 2)))
    sources = [os.fdopen(fd, "rb", 0) for fd in reads]
    kept.start(types.SimpleNamespace(stdout=sources[0], stderr=sources[1] if len(sources) > 1 else None))
    try:
        yield writes[0], writes[-1]
    finally:
        for fd in writes:
            os.close(fd)
        kept.finish()
        for source in sources:
            source.close()


def write_all(fd, data):
    """What can no longer be written is left: the run goes on, and its exit code still counts."""
    with contextlib.suppress(OSError):
        while data:
            data = data[os.write(fd, data):]


class Talk:
    """One conversation with the far side."""

    def __init__(self, remote, child, request, files, say, stop, out):
        self.remote, self.child, self.files, self.say, self.stop, self.out = remote, child, files, say, stop, out
        self.request, self.lock, self.over = request, threading.Lock(), threading.Event()
        self.held, self.why = b"", None

    def send(self, data):
        with self.lock, contextlib.suppress(OSError, ValueError):
            self.child.stdin.write(data)
            self.child.stdin.flush()

    def opening(self):
        with open(os.path.join(os.path.dirname(__file__), "remote_agent.py"), "rb") as handle:
            program = handle.read()
        self.send(b"%d\n%s%s\n" % (len(program), program, json.dumps(self.request).encode("utf-8")))

    def beat(self):
        while not self.over.wait(BEAT):
            self.send(b"B\n")

    def hold(self):
        beating = threading.Thread(target=self.beat, daemon=True)
        try:
            self.opening()
            beating.start()
            self.listen()
        finally:
            self.over.set()
            self.hang_up()
        return self.ending()

    def listen(self):
        """Read frames until the result, the refusal, or the end of the line."""
        stopped_at, told = None, 0
        while True:
            if self.stop.signum is not None and self.stop.times > told:
                told = self.stop.times
                if stopped_at is not None:
                    return
                stopped_at = time.monotonic()
                self.say("stopping the run on %s" % self.remote.name)
                self.send(b"S %d\n" % self.stop.signum)
            if stopped_at is not None and time.monotonic() - stopped_at > ANSWERS_WITHIN:
                return
            if not select.select([self.child.stdout], [], [], 0.1)[0]:
                continue
            data = os.read(self.child.stdout.fileno(), PIECE)
            if not data:
                return
            self.held += data
            if self.take_frames():
                return

    def take_frames(self):
        """Act on each whole frame held; True once nothing more is to come."""
        while b"\n" in self.held:
            head, _, rest = self.held.partition(b"\n")
            kind, _, size = head.partition(b" ")
            if not size.isdigit():
                self.why = "what came back is not from the program sent there: %r" % head[:80]
                return True
            if len(rest) < int(size):
                return False
            data, self.held = rest[:int(size)], rest[int(size):]
            if self.take(kind, data):
                return True
        return False

    def take(self, kind, data):
        text = data.decode("utf-8", "replace")
        if kind == b"o":
            write_all(self.out[0], data)
        elif kind == b"e":
            write_all(self.out[1], data)
        elif kind == b"s":
            self.say("%s: %s" % (self.remote.name, text))
        elif kind == b"G":
            for name, held in self.files.items():
                self.send(b"F %s %d\n" % (name.encode(), len(held)) + held)
        elif kind == b"C":
            self.remote.started = True      # noted before the go is sent: from here on it may have run
            self.send(b"G\n")
        elif kind == b"X":
            self.why = text
            return True
        elif kind == b"R":
            try:
                answer = json.loads(text)
                answer["exit"] = int(answer["exit"])
                if not 0 <= answer["exit"] <= 255:      # 256 would end this program with 0
                    raise ValueError("no exit code")
            except (ValueError, KeyError, TypeError):
                self.why = "its result cannot be read"
            else:
                self.remote.result = answer
            return True
        return False

    def hang_up(self):
        with contextlib.suppress(OSError):
            self.child.stdin.close()
        try:
            self.child.wait(5)
        except subprocess.TimeoutExpired:
            self.child.kill()       # our own ssh; the far side ends its run when the line closes
            self.child.wait()
        self.child.stdout.close()

    def ending(self):
        remote, answer = self.remote, self.remote.result
        if self.stop.signum is not None:
            if self.why:
                self.say("%s: %s" % (remote.name, self.why))
            return 128 + self.stop.signum
        if answer:
            sys.stdout.flush()
            commit = "%s%s" % (answer.get("commit"), ", with %s" % ", ".join(remote.named) if remote.named else "")
            self.say("on %s (%s, macOS %s, Python %s): commit %s, exit %d; load %s, %s, %s GB free"
                     % (remote.name, answer.get("machine"), answer.get("macos"), answer.get("python"), commit,
                        answer["exit"], answer.get("load"), answer.get("battery"), answer.get("free_gb")))
            return answer["exit"]
        if self.why:
            self.say("%s: %s" % (remote.name, self.why))
        if remote.started:
            self.say("no answer from %s: the command may have run there, and its result is not known" % remote.name)
        else:
            self.say("no answer from %s: the command did not run there" % remote.name)
        return NO_ANSWER
