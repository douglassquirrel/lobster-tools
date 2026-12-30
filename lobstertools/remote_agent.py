"""What runs on the other Mac for `job turn --on` (PLAN.md "qiang's Request 46"). It is sent down the ssh line and run there by
/usr/bin/python3, so it is one file of the standard library alone and imports nothing of this package.

Up, on standard input, lines: the request (one line of JSON), then `B` (still here), `S N` (signal N: stop) and `F NAME SIZE`
with SIZE bytes after it (a file), `G` (go: start the command). Down, on standard output, frames `KIND SIZE` with SIZE bytes: s a line to say, G send the files,
C the command is starting, o and e its output, R the result (JSON), X why nothing more can be done. A line that closes, or
brings nothing for `silence` seconds, ends the run: no terminal is given to the key, so nobody else would.

It writes only under ~/factory-trees, after the machine's name has been compared; it ends only processes of a run of its own and
removes only the folders of runs and unfinished environments there."""
import contextlib
import fcntl
import hashlib
import json
import os
import platform
import re
import select
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time

TREES = "factory-trees"
MARK = "LOBSTER_ON_RUN"
PIECE = 65536
GRACE = 10              # seconds between asking a run's processes to end and killing them
RUN = re.compile(r"[0-9a-f]{16}\Z")
PROJECT = "{project}"


class Over(Exception):
    """Nothing more can be done: what to say of it."""


class Line:
    """The ssh line: what comes up it, read by a thread of its own, and the frames that go down."""

    def __init__(self, source, sink):
        self.source, self.sink = source, sink
        self.lock, self.seen, self.silence = threading.Lock(), time.monotonic(), 60.0
        self.stop, self.closed, self.files, self.folder = None, False, {}, None
        self.busy = False           # a command was started and its processes not yet ended
        self.go = False             # this side has said that the command may start

    def send(self, kind, data=b""):
        data = data.encode("utf-8", "surrogateescape") if isinstance(data, str) else data
        with self.lock, contextlib.suppress(OSError, ValueError):
            self.sink.write(b"%s %d\n" % (kind.encode(), len(data)) + data)
            self.sink.flush()

    def say(self, text):
        self.send("s", text)

    def listen(self):
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        try:
            while True:
                word = self.source.readline().split()
                if not word:
                    break
                self.seen = time.monotonic()
                if word[0] == b"G":
                    self.go = True
                elif word[0] == b"S":
                    self.stop = int(word[1])
                elif word[0] == b"F":
                    self.receive(word[1].decode(), int(word[2]))
        except (OSError, ValueError, IndexError):
            pass
        self.closed = True

    def receive(self, name, size):
        path = os.path.join(self.folder, os.path.basename(name))
        with open(path, "wb") as handle:
            while size:
                data = self.source.read1(min(size, PIECE))
                if not data:
                    raise ValueError("cut")
                handle.write(data)
                size -= len(data)
                self.seen = time.monotonic()
        self.files[name] = path

    def over(self):
        """Why the run is to end now, or None."""
        if self.stop is not None:
            return "stopped"
        if self.closed:
            return "the line closed"
        if time.monotonic() - self.seen > self.silence:
            return "the line fell silent for %g seconds" % self.silence
        return None

    def check(self):
        why = self.over()
        if why:
            raise Over(why)


def told(argv):
    """What a program prints, or "" when it cannot be asked."""
    try:
        return subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                              timeout=30, check=False).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return ""


# The processes of a run

def processes():
    """{pid: (parent, group)} of every process."""
    found = {}
    for line in told(["ps", "-axo", "pid=,ppid=,pgid="]).splitlines():
        pid, parent, group = map(int, line.split())
        found[pid] = parent, group
    if not found:       # there are always some: none means they cannot be asked, never that nothing runs
        raise Over("the processes cannot be listed, so nothing there is ended or removed")
    return found


def marked(folder, run):
    """The processes known to be a run's by what they are: its marker in their environment (macOS hides that of its own
    programs), or their working folder in the run's folder."""
    found = set()
    for line in told(["ps", "-Eww", "-axo", "pid=,command="]).splitlines():
        if " %s=%s" % (MARK, run) in line:
            found.add(int(line.split()[0]))
    pid = None
    folders = told(["lsof", "-a", "-d", "cwd", "-u", str(os.getuid()), "-Fpn"]).splitlines()
    if not folders:
        raise Over("the working folders of the processes cannot be listed, so nothing there is ended or removed")
    for line in folders:
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("n") and pid and (line[1:] + "/").startswith(os.path.realpath(folder) + "/"):
            found.add(pid)
    return found


def of_run(folder, run, group=None):
    """The processes of a run: those marked, those of its process group, and all their children and groups."""
    table = processes()
    mine = {os.getpid(), os.getppid()}
    found = (marked(folder, run) | {pid for pid, (_, other) in table.items() if other == group}) - mine
    while True:
        groups = {table[pid][1] for pid in found if pid in table} - {table[pid][1] for pid in mine if pid in table}
        more = {pid for pid, (parent, other) in table.items() if parent in found or other in groups} - mine
        if more <= found:
            return found & set(table)
        found |= more


def end(folder, run, group=None, ask=signal.SIGTERM):
    """End the processes of a run, asking first; how many there were."""
    try:
        found = of_run(folder, run, group)
    except Over:
        if group:                       # the command's own group is known without them, and is ended all the same
            with contextlib.suppress(OSError):
                os.killpg(group, signal.SIGKILL)
        raise
    count, limit = len(found), time.monotonic() + GRACE
    while found:
        for pid in found:
            with contextlib.suppress(OSError):
                os.kill(pid, ask if time.monotonic() < limit else signal.SIGKILL)
        time.sleep(0.2)
        found = of_run(folder, run, group)
        if time.monotonic() > limit + GRACE:
            break
    return count


def some(count):
    return "%d process%s" % (count, "" if count == 1 else "es")


# The folders

def lock(line, path):
    """The one turn of this Mac, held until this program ends."""
    held = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    said = False
    while True:
        line.check()
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return held
        except OSError:
            if not said:
                line.say("waiting for the turn there: another run holds it")
                said = True
            time.sleep(0.2)


def clear_left(line, runs):
    """Under the turn's lock no other run is live, so any run's folder was left by one that was cut off."""
    for name in sorted(os.listdir(runs)):
        folder = os.path.join(runs, name)
        if RUN.match(name) and os.path.isdir(folder) and not os.path.islink(folder):
            count = end(folder, name)
            shutil.rmtree(folder, ignore_errors=True)
            done = "could not remove all of %s" if os.path.lexists(folder) else "removed %s"
            line.say(done % folder + ", left by a run that was cut off, after ending %s of it" % some(count))


def unpack(archive, folder):
    """The tar ARCHIVE into FOLDER; nothing of it may lie or lead outside."""
    top = os.path.realpath(folder)
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        for member in members:
            where = os.path.normpath(os.path.join(top, member.name))
            to = os.path.join(os.path.dirname(where), member.linkname) if member.issym() else where
            if member.islnk():
                to = os.path.join(top, member.linkname)
            for path in (where, os.path.normpath(to)):
                if path != top and not path.startswith(top + os.sep):
                    raise Over("%s in the tree leads out of the tree" % member.name)
            if not (member.isfile() or member.isdir() or member.issym() or member.islnk()):
                raise Over("%s in the tree is no file, folder or link" % member.name)
        tar.extractall(folder, members)


def key_of(needs, tools):
    """What a venv is made of: the requirements file, every file it names, the prepare-venv.conf beside it (which may let a
    young package in) and the Python. The files are listed by the sent prepare-venv's own reader of them."""
    sys.path.insert(0, tools)
    from lobstertools import prepare
    files = set()
    try:
        prepare.vet_requirements(needs, files)
    except prepare.Failure as why:
        raise Over("the environment could not be made: %s" % why) from None
    beside = os.path.join(os.path.dirname(needs), "prepare-venv.conf")
    if os.path.isfile(beside):
        files.add(os.path.realpath(beside))
    whole = hashlib.sha256(platform.python_version().encode())
    top = os.path.dirname(os.path.realpath(needs))
    for path in sorted(files):
        with open(path, "rb") as handle:
            data = handle.read()
        whole.update(("\n%s %d\n" % (os.path.relpath(path, top), len(data))).encode("utf-8", "surrogateescape") + data)
    return whole.hexdigest()[:16]


def environment(line, run, venvs, tree, tools):
    """The folder of the venv for the run's requirements file, made by prepare-venv when it is not there, or None."""
    needs = run.request["needs"]
    if needs is None:
        return None
    needs = os.path.join(tree, run.request["within"], needs)
    key = key_of(needs, tools)
    venv = os.path.join(venvs, "%s-%s" % (re.sub(r"[^A-Za-z0-9_-]+", "-", run.request["project"]), key))
    made = venv + ".made"
    if os.path.exists(made) and os.path.isdir(venv):
        return venv
    if os.path.isdir(venv):
        shutil.rmtree(venv)             # one that was not finished: only this program makes folders here, under the lock
    line.say("making the environment there, %s" % venv)
    code = run.command([sys.executable, "-B", os.path.join(tools, "prepare-venv"), "--requirements", needs, "--venv", venv],
                       tree)
    if code:
        shutil.rmtree(venv, ignore_errors=True)
        raise Over("the environment could not be made: prepare-venv ended with %d" % code)
    with open(made, "w", encoding="utf-8"):
        pass
    return venv


class Run:
    def __init__(self, line, request, folder):
        self.line, self.request, self.folder = line, request, folder
        path = os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
        self.env = dict(os.environ, PATH=path + ":/opt/homebrew/bin", PYTHONDONTWRITEBYTECODE="1",
                        **{MARK: request["run"]})

    def command(self, argv, cwd):
        """ARGV in CWD, its output sent down as it comes, until it ends or the run is to end; its exit code."""
        try:
            child = subprocess.Popen(argv, cwd=cwd, env=dict(self.env, PWD=cwd), stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        except FileNotFoundError:
            self.line.send("e", "%s: command not found\n" % argv[0])
            return 127
        except OSError as problem:
            self.line.send("e", "%s cannot be run: %s\n" % (argv[0], problem.strerror))
            return 126
        self.line.busy = True
        ended = threading.Event()
        watch = threading.Thread(target=self.watch, args=(child, ended), daemon=True)
        watch.start()
        pipes, over = {child.stdout: "o", child.stderr: "e"}, None
        while pipes:
            for pipe in select.select(list(pipes), [], [], 0.1)[0]:
                data = os.read(pipe.fileno(), PIECE)
                if data:
                    self.line.send(pipes[pipe], data)
                else:
                    del pipes[pipe]
            if child.poll() is not None:
                over = over or time.monotonic()
                if time.monotonic() - over > 1:         # something the command left still holds the output open
                    break
        code = child.wait()
        ended.set()
        watch.join()
        left = end(self.folder, self.request["run"], child.pid)
        self.line.busy = False
        if left and not self.line.over():
            self.line.say("ended %s the command left running" % some(left))
        for pipe, kind in pipes.items():
            while select.select([pipe], [], [], 0)[0]:
                data = os.read(pipe.fileno(), PIECE)
                if not data:
                    break
                self.line.send(kind, data)
        child.stdout.close()
        child.stderr.close()
        self.line.check()
        return 128 - code if code < 0 else code

    def watch(self, child, ended):
        """In a thread of its own, so that a line that takes no more output cannot keep the run alive."""
        while not ended.wait(0.1):
            if self.line.over():
                with contextlib.suppress(Over):      # the command says it itself, when it has ended
                    end(self.folder, self.request["run"], child.pid, self.line.stop or signal.SIGTERM)
                return


def machine():
    return told(["scutil", "--get", "LocalHostName"]).strip()


def reading(folder):
    power = [part.strip() for part in told(["pmset", "-g", "batt"]).splitlines()]
    percent = re.search(r"\d+%[^;]*;[^;]*", " ".join(power))
    return {"load": round(os.getloadavg()[0], 2), "free_gb": round(shutil.disk_usage(folder).free / 1e9, 1),
            "battery": " ".join(([power[0].partition("'")[2].rstrip("'")] if power else [])
                                + ([percent.group(0)] if percent else [])).strip() or "not known"}


def serve(line, request):
    name = machine()
    if name != request["machine"]:
        raise Over("this machine is %s, not %s: nothing was written there" % (name or "not known by name", request["machine"]))
    top = os.path.join(os.path.expanduser("~"), TREES)
    runs, venvs = os.path.join(top, "runs"), os.path.join(top, "venvs")
    for folder in (top, runs, venvs):
        os.makedirs(folder, mode=0o700, exist_ok=True)
    held = lock(line, os.path.join(top, "turn.lock"))
    try:
        clear_left(line, runs)
        if not RUN.match(request["run"]):
            raise Over("the run's number is not one")
        folder = os.path.join(runs, request["run"])
        os.mkdir(folder, 0o700)
        try:
            result = in_folder(line, request, folder, venvs)
        finally:
            if line.busy:
                end(folder, request["run"])
            shutil.rmtree(folder, ignore_errors=True)
        line.send("R", json.dumps(result))
    finally:
        os.close(held)


def in_folder(line, request, folder, venvs):
    line.folder = folder
    line.send("G")
    while not {"tools.tar", "tree.tar"} <= set(line.files):
        line.check()
        time.sleep(0.05)
    tree, tools = os.path.join(folder, "tree"), os.path.join(folder, "tools")
    for name, to in (("tools.tar", tools), ("tree.tar", tree)):
        os.mkdir(to)
        unpack(line.files[name], to)
    run = Run(line, request, folder)
    venv = environment(line, run, venvs, tree, tools)
    link = os.path.join(tree, ".venv")
    if venv and not os.path.lexists(link):
        os.symlink(venv, link)
    argv = [tree + word[len(PROJECT):] if word == PROJECT or word.startswith(PROJECT + "/") else word
            for word in request["argv"]]
    cwd = os.path.normpath(os.path.join(tree, request["within"]))
    line.check()
    awake = None
    with contextlib.suppress(OSError):
        awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    line.send("C")
    while not line.go:          # no go, no run: were nothing heard here, this side would say it never ran and may run it itself
        line.check()
        time.sleep(0.05)
    try:
        code = run.command(argv, cwd)
    finally:
        if awake:
            awake.kill()
            awake.wait()
    return dict(reading(folder), exit=code, commit=request["commit"], machine=request["machine"],
                macos=told(["sw_vers", "-productVersion"]).strip() or "not known", python=platform.python_version())


def main():
    signal.signal(signal.SIGHUP, lambda *_: None)     # ignored would be inherited by all that is run; a handler is not
    line = Line(sys.stdin.buffer, sys.stdout.buffer)
    try:
        request = json.loads(line.source.readline().decode("utf-8", "surrogateescape"))
        line.silence, line.seen = request["silence"], time.monotonic()
        line.listen()
        serve(line, request)
    except Over as why:
        line.send("X", str(why))
    except (OSError, ValueError, KeyError, tarfile.TarError) as problem:
        line.send("X", "%s: %s" % (type(problem).__name__, problem))


if __name__ == "__main__":
    main()
    os._exit(0)             # the thread that reads the line is still in its read
