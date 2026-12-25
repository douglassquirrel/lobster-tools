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

REASON = "job turn --clean %s: process %d"
OURS = re.compile(r"job turn --clean [0-9a-f]{16}: process ([0-9]+)\Z")
COMMIT = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?\Z")
PATH = re.compile(r"/.*-[0-9a-f]{12}-[0-9a-f]{16}\Z", re.DOTALL)
PROJECT = "{project}"       # at the start of an argument: the project's own folder, for what is not in git (a .venv)
ADD = ["worktree", "add", "--quiet", "--detach", "--lock", "--reason"]
REMOVE = ["worktree", "remove", "--force", "--force"]       # twice, since the copy is locked
RESOLVE = ["rev-parse", "--verify", "--quiet", "--end-of-options"]


class CannotCopy(Exception):
    pass


def allowed(args):
    """Whether ARGS is one of the argument lists this module gives git; only two of them write."""
    if args in (["rev-parse", "--show-toplevel"], ["worktree", "list", "--porcelain"]):
        return True
    if args[:4] == RESOLVE:
        return len(args) == 5
    if args[:2] == ["cat-file", "-e"]:
        return len(args) == 3 and bool(COMMIT.match(args[2].partition(":")[0]))
    if args[:6] == ADD:
        return len(args) == 9 and bool(OURS.match(args[6]) and PATH.match(args[7]) and COMMIT.match(args[8]))
    return args[:4] == REMOVE and len(args) == 5 and bool(PATH.match(args[4]))


def run_git(folder, args):
    """(exit code, output, first line of the error) of git ARGS in FOLDER. No hook of the repository runs, no GIT_DIR of
    the caller's misleads it, and a Ctrl-C at the terminal does not reach it: a copy half made or half removed is worse
    than a moment's wait."""
    if not allowed(args):
        raise ValueError("job turn --clean gives git only its few argument lists, not %r" % (args,))
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    try:
        done = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", folder] + args, check=False,
                              stdin=subprocess.DEVNULL, capture_output=True, start_new_session=True,
                              env=dict(env, LC_ALL="C", GIT_TERMINAL_PROMPT="0"))
    except FileNotFoundError:
        raise CannotCopy("git is not installed") from None
    error = done.stderr.decode("utf-8", "replace").strip().splitlines()
    return done.returncode, os.fsdecode(done.stdout), error[0] if error else ""


class CleanCopy:
    """What NAME stands for now, as a commit of the repository FOLDER is in, to be copied when the turn comes."""

    def __init__(self, name, folder):
        self.folder = folder
        code, out, _ = run_git(folder, ["rev-parse", "--show-toplevel"])
        if code:
            raise CannotCopy("%s is in no git repository" % folder)
        self.top = out.rstrip("\n")
        code, out, _ = run_git(folder, RESOLVE + [name + "^{commit}"])
        if code:
            raise CannotCopy("git knows no commit %r here" % name)
        self.commit = out.strip()
        self.within = os.path.relpath(os.path.realpath(folder), os.path.realpath(self.top))
        if not self.holds(""):
            raise CannotCopy("this folder, %s, is not in commit %s" % (self.within, self.commit))

    def holds(self, path):
        """Whether the commit has PATH, taken from this folder."""
        return run_git(self.folder, ["cat-file", "-e", "%s:./%s" % (self.commit, path)])[0] == 0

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
        found = []
        for block in run_git(self.folder, ["worktree", "list", "--porcelain"])[1].split("\n\n"):
            said = dict(line.partition(" ")[::2] for line in block.splitlines())
            if said.get("locked"):
                found.append((said.get("worktree"), said.get("HEAD"), said["locked"]))
        return found

    def by_hand(self, path):
        return "git -C %s %s %s" % (shlex.quote(self.top), " ".join(REMOVE), shlex.quote(path))

    def left(self):
        """What to say of each copy left by a run that was killed."""
        said = []
        for path, commit, reason in self.trees():
            ours = OURS.match(reason)
            if ours and not in_use(path):
                said.append("a copy of commit %s was left by a run that was killed (process %s): %s; see that nothing runs "
                            "in it, then: %s" % (commit, ours.group(1), path, self.by_hand(path)))
        return said

    @contextlib.contextmanager
    def made(self, say):
        """The copy, for as long as the block runs: the folder in it that the project's folder is."""
        token = os.urandom(8).hex()
        reason = REASON % (token, os.getpid())
        project = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.basename(self.top)).strip("-.") or "project"
        path = os.path.join(os.path.realpath(tempfile.gettempdir()), "%s-%s-%s" % (project, self.commit[:12], token))
        code, _, error = run_git(self.folder, ADD + [reason, path, self.commit])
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
            self.remove(path, mark, reason, say)
            if held is not None:
                os.close(held)

    def remove(self, path, mark, reason, say):
        """Take away the copy this run made, and nothing else."""
        gone = not os.path.lexists(path)        # the command removed it: git still lists it
        changed = not gone and (mark is None or seen(path) != mark)
        if changed or (path, reason) not in [(p, r) for p, _, r in self.trees()]:
            say("%s is not removed: it is no longer the copy this run made" % path)
            return
        code, _, error = run_git(self.folder, REMOVE + [path])
        if code:
            say("the copy is still there: %s; look, then: %s" % (error, self.by_hand(path)))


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
