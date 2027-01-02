"""A clean copy of one commit, for `job turn --clean`: a detached git worktree in the temporary folder, made for one run and
taken away after it.

git alone makes the copy and removes it, from run_git, which takes no other argument list than the few in `allowed`. A copy is
known to be this run's by what it is, never by its name: the folder itself (device and inode) and the link to the repository
in it are those seen when it was made, and git's own list gives the folder the reason this run gave it, which holds a number no
other run has. Where any of that has changed, nothing is removed and it is said. While the run lives it holds a lock on the
folder, so the copy of one that was killed is told from one in use; such a copy is named, never used and never removed."""
import contextlib
import fcntl
import os
import re
import shlex
import stat
import subprocess
import tempfile

from lobstertools import job

REASON = "job turn --clean %s: process %d"
OURS = re.compile(r"job turn --clean [0-9a-f]{16}: process ([0-9]+)\Z")
COMMIT = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?\Z")
PATH = re.compile(r"/.*-[0-9a-f]{12}-[0-9a-f]{16}\Z", re.DOTALL)
EVERY, SLOW, READING, WRITING, ENDS_WITHIN = 0.5, 10, 60, 300, 10       # seconds: between two looks at git; until it is spoken of; what a
#       call that reads and one that makes or removes a copy may take; until a git asked to end is killed
PROJECT = "{project}"       # at the start of an argument: the project's own folder, for what is not in git (a .venv)
ARCHIVE = ["archive", "--format=tar"]     # to a file of the temporary folder, for job turn --on
LIST, BLOB = ["ls-tree", "-r", "-z"], ["cat-file", "blob"]      # what the commit holds, and one file of it, for --with
ADD = ["worktree", "add", "--quiet", "--detach", "--lock", "--reason"]
REMOVE = ["worktree", "remove", "--force", "--force"]       # twice, since the copy is locked
RESOLVE = ["rev-parse", "--verify", "--quiet", "--end-of-options"]
# What `git rev-parse --local-env-vars` lists (git 2.55): each says which repository git is to work on.
LOCAL = frozenset(("GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_OBJECT_DIRECTORY",
                   "GIT_DIR", "GIT_WORK_TREE", "GIT_IMPLICIT_WORK_TREE", "GIT_GRAFT_FILE", "GIT_INDEX_FILE", "GIT_NO_REPLACE_OBJECTS",
                   "GIT_REPLACE_REF_BASE", "GIT_PREFIX", "GIT_SHALLOW_FILE", "GIT_COMMON_DIR"))


class CannotCopy(Exception):
    pass


def allowed(args):
    """Whether ARGS is one of the argument lists this module gives git; only three of them write."""
    if args in (["rev-parse", "--show-toplevel"], ["worktree", "list", "--porcelain"],
                ["--no-optional-locks", "status", "--porcelain", "--untracked-files=normal"]):      # job turn --suite (passes.py)
        return True
    if args[:4] == RESOLVE:
        return len(args) == 5
    if args[:2] == ["cat-file", "-e"]:
        return len(args) == 3 and bool(COMMIT.match(args[2].partition(":")[0]))
    if args[:2] == ARCHIVE:
        return len(args) == 4 and args[2].startswith("--output=/") and bool(COMMIT.match(args[3]))
    if args[:3] == LIST:
        return len(args) == 4 and bool(COMMIT.match(args[3]))
    if args[:2] == BLOB:
        return len(args) == 3 and bool(COMMIT.match(args[2]))
    if args[:6] == ADD:
        return len(args) == 9 and bool(OURS.match(args[6]) and PATH.match(args[7]) and COMMIT.match(args[8]))
    return args[:4] == REMOVE and len(args) == 5 and bool(PATH.match(args[4]))


def run_git(folder, args, stops=lambda: 0, slow=lambda: None):
    """(exit code, output, first line of the error) of git ARGS in FOLDER. No hook of the repository runs, no GIT_DIR of
    the caller's misleads it, and a Ctrl-C at the terminal does not reach it: a copy half made or half removed is worse
    than a moment's wait. But a git that hangs is ended, after its time or once STOPS(), the number of stops so far, has grown by
    two; SLOW is called when it takes long. It is asked to end first: then git takes away the copy it had begun."""
    if not allowed(args):
        raise ValueError("job turn --clean gives git only its few argument lists, not %r" % (args,))
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    before, looks = stops(), 0
    verb, limit = ("worktree " + args[1], WRITING) if args[:4] == REMOVE or args[:6] == ADD else (args[0], READING)
    try:
        child = subprocess.Popen(["git", "-c", "core.hooksPath=/dev/null", "-C", folder] + args, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                                 env=dict(env, LC_ALL="C", GIT_TERMINAL_PROMPT="0"))
    except FileNotFoundError:
        raise CannotCopy("git is not installed") from None
    except OSError as problem:
        raise CannotCopy("git cannot be started: %s" % (problem.strerror or problem)) from None
    while True:
        over = child.poll() is not None
        try:
            out, wrong = child.communicate(timeout=EVERY)
            break
        except subprocess.TimeoutExpired as late:
            looks += 1
            out, wrong = late.output or b"", late.stderr or b""
        if over:        # all that git wrote is read by now; something it had started keeps the output open
            child.stdout.close()
            child.stderr.close()
            break
        hurried = stops() - before > 1
        if hurried or looks * EVERY >= limit:
            child.terminate()
            try:
                child.wait(ENDS_WITHIN)         # for git alone: what it had started may live on, and keep its output open
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            child.stdout.close()
            child.stderr.close()
            raise CannotCopy("git %s %s stopped; what it had started, a filter say, may still run" % (
                verb, "was" if hurried else "had not ended after %dm and was" % (limit // 60)))
        if looks * EVERY == SLOW:
            slow()
    error = wrong.decode("utf-8", "replace").strip().splitlines()
    return child.returncode, os.fsdecode(out), error[0] if error else ""


class CleanCopy:
    """What NAME stands for now, as a commit of the repository FOLDER is in, to be copied when the turn comes."""

    def __init__(self, name, folder):
        self.folder = folder
        code, out, _ = run_git(folder, ["rev-parse", "--show-toplevel"])
        if code:
            raise CannotCopy("%s is in no git repository" % folder)
        self.top = out.rstrip("\n")
        code, out, _ = run_git(folder, RESOLVE + [name + "^{commit}"])
        self.commit = out.strip()
        if code or not COMMIT.match(self.commit):       # ^NAME is answered too, with a ^ before the commit
            raise CannotCopy("git knows no commit %r here" % name)
        self.within = os.path.relpath(os.path.realpath(folder), os.path.realpath(self.top))
        if not self.holds(""):
            raise CannotCopy("this folder, %s, is not in commit %s" % (self.within, self.commit))

    def holds(self, path):
        """Whether the commit has PATH, taken from this folder."""
        return run_git(self.folder, ["cat-file", "-e", "%s:./%s" % (self.commit, path)])[0] == 0

    def archive(self, path):
        """The whole tree of the commit, as git keeps it, into the tar file PATH."""
        code, _, error = run_git(self.top, ARCHIVE + ["--output=" + path, self.commit])
        if code:
            raise CannotCopy(error or "git archive ended with %d" % code)

    def files(self):
        """{path: (mode, hash)} of every file and link of the commit."""
        code, out, error = run_git(self.top, LIST + [self.commit])
        if code:
            raise CannotCopy(error or "git ls-tree ended with %d" % code)
        found = {}
        for entry in filter(None, out.split("\0")):
            about, _, path = entry.partition("\t")
            mode, kind, digest = about.split()
            if kind == "blob":
                found[path] = (mode, digest)
        return found

    def blob(self, digest):
        """The bytes of the file of that hash."""
        code, out, error = run_git(self.top, BLOB + [digest])
        if code:
            raise CannotCopy(error or "git cat-file ended with %d" % code)
        return os.fsencode(out)

    def command(self, argv):
        """ARGV with the project's own folder put in for {project} at the start of an argument."""
        program = argv[0]
        if "/" in program and not program.startswith(("/", PROJECT)) and not self.holds(os.path.normpath(program)):
            raise CannotCopy("%s is not in commit %s, so not in its copy; for the project's own write %s/%s"
                             % (program, self.commit, PROJECT, os.path.normpath(program)))
        return [self.folder + word[len(PROJECT):] if word == PROJECT or word.startswith(PROJECT + "/") else word
                for word in argv]

    def trees(self):
        """(folder, commit, reason) of each worktree of the repository that is locked with a reason."""
        code, out, error = run_git(self.top, ["worktree", "list", "--porcelain"])
        if code:
            raise CannotCopy(error or "git worktree list ended with %d" % code)
        found = []
        for block in out.split("\n\n"):
            said = dict(line.partition(" ")[::2] for line in block.splitlines())
            if said.get("locked"):
                found.append((said.get("worktree"), said.get("HEAD"), said["locked"]))
        return found

    def lists(self, path, reason):
        return (path, reason) in [(tree, mark) for tree, _, mark in self.trees()]

    def by_hand(self, path):
        return "git -C %s %s %s" % (shlex.quote(self.top), " ".join(REMOVE), shlex.quote(path))

    def left(self):
        """What to say of each copy left by a run that was killed. A copy being made is listed before it is locked, so one whose
        process lives is not spoken of."""
        said = []
        try:
            trees = self.trees()
        except CannotCopy as why:
            return ["whether a run that was killed left a copy is not known: %s" % why]
        for path, commit, reason in trees:
            ours = OURS.match(reason)
            if ours and not in_use(path) and not job.alive(int(ours.group(1))):
                said.append("a copy of commit %s was left by a run that was killed (process %s): %s; see that nothing runs "
                            "in it, then: %s" % (commit, ours.group(1), path, self.by_hand(path)))
        return said

    @contextlib.contextmanager
    def made(self, say, stops):
        """The copy, for as long as the block runs: the folder in it that the project's folder is. STOPS() is the number of stops so far."""
        token = os.urandom(8).hex()
        reason = REASON % (token, os.getpid())
        project = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.basename(self.top)).strip("-.") or "project"
        try:
            temporary = os.path.realpath(tempfile.gettempdir())
        except OSError as problem:
            raise CannotCopy(problem.strerror or str(problem)) from None
        path = os.path.join(temporary, "%s-%s-%s" % (project, self.commit[:12], token))

        def slow():
            say("git is still making the copy of commit %s; it is stopped after %dm, or at a second stop" % (self.commit, WRITING // 60))

        try:
            code, _, error = run_git(self.top, ADD + [reason, path, self.commit], stops, slow)
        except CannotCopy as why:
            if os.path.lexists(path):       # git was killed
                raise CannotCopy("%s; what git had begun is left: %s; see that nothing runs in it, then: %s" % (why, path, self.by_hand(path))) from None
            raise
        if code:
            raise CannotCopy(error or "git worktree add ended with %d" % code)
        mark, held = seen(path), None
        try:
            try:
                held = os.open(path, os.O_RDONLY)
                fcntl.flock(held, fcntl.LOCK_EX)
            except OSError as problem:
                raise CannotCopy(problem.strerror or str(problem)) from None
            yield os.path.normpath(os.path.join(path, self.within))
        finally:
            self.remove(path, mark, reason, say, stops)
            if held is not None:
                os.close(held)

    def remove(self, path, mark, reason, say, stops):
        """Take away the copy this run made, and nothing else. Whatever goes wrong here is only said: the command has run, and its
        exit code stands."""
        gone = not os.path.lexists(path)        # the command removed it: git still lists it
        changed = not gone and (mark is None or seen(path) != mark)
        try:
            if changed or not self.lists(path, reason):
                say("%s is not removed: it is no longer the copy this run made" % path)
                return
            try:
                code, _, error = run_git(self.top, REMOVE + [path], stops)
            except CannotCopy as why:
                code, error = 1, why
            if code and self.lists(path, reason):
                say("the copy is still there: %s; look, then: %s" % (error, self.by_hand(path)))
            elif code and os.path.lexists(path):        # git drops its entry also when it could not delete all of the folder
                say("the copy is not wholly removed: %s. git no longer lists it, so no later run will name it: look in %s, see that "
                    "nothing runs in it, and remove that folder by hand" % (error, path))
        except CannotCopy as why:
            say("%s is not removed: whether it is still the copy this run made is not known: %s; look, then: %s"
                % (path, why, self.by_hand(path)))


def seen(path):
    """What tells a folder from any other that takes its name: itself, and the link to its repository in it. None when
    that cannot be read."""
    try:
        found = os.lstat(path)
        with open(os.path.join(path, ".git"), "rb") as handle:
            return stat.S_ISDIR(found.st_mode), found.st_dev, found.st_ino, handle.read()
    except OSError:
        return None


def in_use(path):
    """Whether the run that made the copy still lives: it holds the lock on the folder."""
    try:
        held = os.open(path, os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(held, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        return True
    finally:
        os.close(held)
    return False
