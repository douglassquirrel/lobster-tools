"""job turn --clean COMMIT (Request 72): the command runs in a copy of one commit, made when its turn comes and taken away
whatever happens; only the copy this run made is ever removed. git is the stand-in tests/stubs/worktreestub."""
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import pathlib
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys

import pytest
from job_helpers import COMMAND, STUB
from test_job_turn import Pond

from lobstertools import cleancopy

ONE, TWO = "1" * 40, "2" * 40
GIT = str(pathlib.Path(__file__).resolve().parents[1] / "stubs" / "worktreestub")


class Project:
    """A toy repository with two commits, HEAD the second, and a folder `sub` in both; job turn run from it."""

    def __init__(self, pond, monkeypatch):
        self.pond, self.patch, self.scene = pond, monkeypatch, pond.scene
        tmp = pond.scene.tmp
        self.top = tmp / "a project"
        self.temp = tmp / "temp"
        self.temp.mkdir()
        for commit, text in ((ONE, "one"), (TWO, "two")):
            files = self.top / ".toygit" / "commits" / commit
            (files / "sub").mkdir(parents=True)
            (files / "text").write_text(text)
            (files / "sub" / "text").write_text("sub " + text)
            (files / "show").write_text("#!/bin/sh\ncat text\n")
            (files / "show").chmod(0o755)
        self.names(HEAD=TWO, old=ONE)
        (self.top / ".toygit" / "trees.json").write_text("{}")
        (self.top / "text").write_text("edited meanwhile")
        (self.top / "sub").mkdir()
        (self.top / "tool").write_text("#!/bin/sh\necho the tool of the project in \"$(pwd -P)\" > \"$JOBSTUB_DIR/said\"\n")
        (self.top / "tool").chmod(0o755)
        bin_ = tmp / "bin"
        bin_.mkdir()
        (bin_ / "git").symlink_to(GIT)
        monkeypatch.setenv("PATH", "%s:/usr/bin:/bin" % bin_)
        monkeypatch.setenv("TMPDIR", str(self.temp))
        monkeypatch.setattr("tempfile.tempdir", None)
        monkeypatch.setenv("TOYGIT_LOG", str(tmp / "git-calls"))
        monkeypatch.chdir(self.top)

    def names(self, **names):
        (self.top / ".toygit" / "names.json").write_text(json.dumps(names))

    def turn(self, commit, *command, before=()):
        return self.pond.turn(*before, "--clean", commit, "--", *command)

    def sh(self, commit, script, before=()):
        """Run a line of shell in the copy; it writes what it finds to a file, since the command has the terminal."""
        return self.turn(commit, "/bin/sh", "-c", script, before=before)

    def said(self):
        return (self.scene.stub / "said").read_text("utf-8")

    def trees(self):
        return json.loads((self.top / ".toygit" / "trees.json").read_text("utf-8"))

    def calls(self):
        path = self.scene.tmp / "git-calls"
        return [json.loads(line) for line in path.read_text("utf-8").splitlines()] if path.exists() else []

    def nothing_left(self):
        return self.trees() == {} and os.listdir(self.temp) == []


_loader = importlib.machinery.SourceFileLoader("worktreestub", GIT)
stub = importlib.util.module_from_spec(importlib.util.spec_from_loader("worktreestub", _loader))
_loader.exec_module(stub)


class InProcess:
    """What cleancopy.py uses of `subprocess`, the stand-in git answered in the test's own process (git_in_process.py says
    why); the tests that start `job turn` as a program start the stand-in too."""
    DEVNULL, PIPE, TimeoutExpired = subprocess.DEVNULL, subprocess.PIPE, subprocess.TimeoutExpired
    hangs, ticking, stubborn = {}, staticmethod(lambda ticks: None), False       # {a word of the call: how many times it has not ended yet}
    held_open = False       # whether git has done its work, and something it had started keeps its output open

    @staticmethod
    def Popen(argv, **options):
        return Hanging(argv, options)

    @staticmethod
    def run(argv, env, **_):
        if shutil.which(argv[0], path=env["PATH"]) is None:
            raise FileNotFoundError(argv[0])
        code, out, error = stub.answer(argv[1:], env)
        return subprocess.CompletedProcess(argv, code, out.encode("utf-8"), error.encode("utf-8"))


class Hanging:
    """A git started; one that hangs is asked again and again, and does its work at its end."""

    def __init__(self, argv, options):
        if shutil.which(argv[0], path=options["env"]["PATH"]) is None:
            raise FileNotFoundError(argv[0])
        self.argv, self.options, self.returncode, self.ticks = argv, options, None, 0
        self.left = max([ticks for word, ticks in InProcess.hangs.items() if word in argv], default=0)
        self.stdout = self.stderr = io.BytesIO()

        self.done = None

    def poll(self):
        if InProcess.held_open and self.left and self.done is None:
            self.done = InProcess.run(self.argv, **self.options)
            self.returncode = self.done.returncode
        return self.returncode

    def communicate(self, timeout):
        if self.ticks < self.left:
            self.ticks += 1
            InProcess.ticking(self.ticks)
            raise subprocess.TimeoutExpired(self.argv, timeout, *((self.done.stdout, self.done.stderr) if self.done else ()))
        done = InProcess.run(self.argv, **self.options)
        self.returncode = done.returncode
        return done.stdout, done.stderr

    def terminate(self):
        SENT.append("TERM")
        self.returncode = None if InProcess.stubborn else -15

    def kill(self):
        SENT.append("KILL")
        InProcess.run(self.argv, **self.options)        # what it had begun stays
        self.returncode = -9

    def wait(self, timeout=None):
        if self.returncode is None:
            raise subprocess.TimeoutExpired(self.argv, timeout)
        return self.returncode


SENT = []


@pytest.fixture
def project(scene, monkeypatch):
    SENT.clear()
    monkeypatch.setattr(cleancopy, "subprocess", InProcess)
    return Project(Pond(scene, monkeypatch), monkeypatch)


SAY = 'cat text > "$JOBSTUB_DIR/said"; '


def test_the_command_sees_the_commit_and_not_the_projects_folder(project):
    code, out, err = project.sh("old", SAY + "pwd -P >> \"$JOBSTUB_DIR/said\"")
    assert (code, out) == (0, "")
    text, folder = project.said()[:3], project.said()[3:].strip()
    assert text == "one"
    assert os.path.dirname(folder) == os.path.realpath(str(project.temp))
    assert re.fullmatch("a-project-111111111111-[0-9a-f]{16}", os.path.basename(folder))
    assert err == "job turn: commit %s, in %s\n" % (ONE, folder)
    assert project.nothing_left()
    assert (project.top / "text").read_text() == "edited meanwhile"


def test_a_name_is_settled_before_the_wait_and_the_record_has_the_whole_commit(project):
    end = project.pond.other("brook")
    project.pond.at = {5: lambda: (project.names(HEAD=ONE), end())}
    code, _, err = project.sh("HEAD", SAY)
    assert code == 0 and "waiting: 1 before this" in err
    assert project.said() == "two"
    assert project.pond.record()[-1]["commit"] == TWO


def test_without_clean_the_record_is_as_it_was(project):
    project.pond.turn("--", STUB, "A", "0")
    assert "commit" not in project.pond.record()[-1]
    assert project.calls() == []


def test_a_copy_that_could_not_be_known_when_it_was_made_is_not_removed(project, monkeypatch):
    monkeypatch.setattr(cleancopy, "seen", lambda path: None)
    code, _, err = project.sh("HEAD", "exit 3")
    assert code == 3 and "is not removed: it is no longer the copy this run made" in err
    assert len(project.trees()) == 1


def test_a_fault_right_after_the_copy_is_made_still_takes_it_away(project, monkeypatch):
    flock = fcntl.flock

    def refused(held, how):
        if stat.S_ISDIR(os.fstat(held).st_mode):        # the copy's; the turn's own locks are on files
            raise OSError(77, "No locks available")
        flock(held, how)

    monkeypatch.setattr(cleancopy.fcntl, "flock", refused)
    code, _, err = project.sh("HEAD", SAY)
    assert (code, err) == (125, "job turn: no copy of commit %s: No locks available; the command is not run\n" % TWO)
    assert project.nothing_left()


@pytest.mark.parametrize(("script", "expected"), [("exit 3", 3), ("kill -9 $$", 137), ("rm -rf \"$(pwd -P)\"; exit 4", 4),
                                                  ("echo x > new; mkdir -p deep/er; exit 5", 5)])
def test_the_copy_goes_however_the_command_ends_and_its_exit_code_is_kept(project, script, expected):
    code, _, err = project.sh("HEAD", script)
    assert code == expected
    assert len(err.splitlines()) == 1, err
    assert project.nothing_left()


def test_a_command_that_is_not_there_leaves_no_copy(project):
    code, _, err = project.turn("HEAD", "no-such-program")
    assert code == 127 and "no-such-program: command not found" in err
    assert project.nothing_left()


def test_run_from_a_folder_of_the_project_it_runs_in_that_folder_of_the_copy(project, monkeypatch):
    monkeypatch.chdir(project.top / "sub")
    assert project.sh("old", SAY + 'echo ":$PWD" >> "$JOBSTUB_DIR/said"')[0] == 0
    text, folder = project.said().strip().split(":")
    assert text == "sub one" and folder.endswith("/sub") and folder.startswith(os.path.realpath(str(project.temp)))


def test_project_in_an_argument_is_the_projects_own_folder(project):
    assert project.turn("HEAD", "{project}/tool")[0] == 0
    assert project.said().startswith("the tool of the project in %s/" % os.path.realpath(str(project.temp)))
    assert project.sh("HEAD", 'printf "%s|" "$@" > "$JOBSTUB_DIR/said"; exit 0')[0] == 0
    project.turn("HEAD", "/bin/sh", "-c", 'printf "%s|" "$@" > "$JOBSTUB_DIR/said"', "sh", "{project}", "{project}/a b",
                 "x{project}", "{projects}")
    assert project.said() == "%s|%s/a b|x{project}|{projects}|" % (project.top, project.top)
    assert project.pond.record()[0]["command"] == "'{project}/tool'"


def test_a_command_of_the_commit_runs_from_the_copy(project):
    assert project.turn("HEAD", "./show")[0] == 0


@pytest.mark.parametrize(("commit", "command", "why"), [
    ("nowhere", ["true"], "git knows no commit 'nowhere' here"),
    ("", ["true"], "git knows no commit '' here"),
    ("--all", ["true"], "git knows no commit '--all' here"),
    ("HEAD", [".venv/bin/pytest", "-q"], ".venv/bin/pytest is not in commit %s, so not in its copy; for the project's own "
                                         "write {project}/.venv/bin/pytest" % TWO)])
def test_what_cannot_work_is_refused_before_any_waiting(project, commit, command, why):
    project.pond.other("brook")
    code, out, err = project.pond.turn("--clean=" + commit, "--", *command)
    assert (code, out, err) == (2, "", "job turn: --clean: %s\n" % why)
    assert [p for p in project.pond.states() if p[0] == "pond"] == []


def test_a_folder_that_is_not_in_the_commit_or_in_no_repository_is_refused(project, monkeypatch):
    (project.top / "new").mkdir()
    monkeypatch.chdir(project.top / "new")
    assert project.turn("HEAD", "true")[::2] == (2, "job turn: --clean: this folder, new, is not in commit %s\n" % TWO)
    monkeypatch.chdir(project.scene.tmp)
    assert project.turn("HEAD", "true")[::2] == (2, "job turn: --clean: %s is in no git repository\n" % project.scene.tmp)


def test_no_git_is_said(project, monkeypatch):
    monkeypatch.setenv("PATH", str(project.temp))
    assert project.turn("HEAD", "/usr/bin/true")[::2] == (2, "job turn: --clean: git is not installed\n")


def test_a_copy_git_cannot_make_ends_with_125_and_the_command_is_not_run(project, monkeypatch):
    monkeypatch.setenv("TOYGIT_FAIL", "add")
    code, _, err = project.sh("HEAD", SAY)
    assert code == 125
    assert re.fullmatch(r"job turn: no copy of commit %s: fatal: could not create work tree dir '.*': No space left on "
                        r"device; the command is not run\n" % TWO, err)
    assert not (project.scene.stub / "said").exists() and project.nothing_left()
    assert project.pond.states() == [("pond", "ended")]


def test_a_copy_git_cannot_remove_is_named_and_the_commands_exit_code_kept(project, monkeypatch):
    monkeypatch.setenv("TOYGIT_FAIL", "refuse")
    code, _, err = project.sh("HEAD", "exit 3")
    assert code == 3
    (path,) = project.trees()
    assert err.splitlines()[-1] == (
        "job turn: the copy is still there: fatal: could not lock '%s'; look, then: git -C %s worktree "
        "remove --force --force %s" % (path, shlex.quote(str(project.top)), path))


def test_what_is_no_longer_its_copy_is_never_removed(project):
    """The command puts another folder, with something of its own, where the copy was."""
    code, _, err = project.sh("HEAD", 'here=$(pwd -P); mv "$here" "$here-moved"; mkdir "$here"; echo mine > "$here/keep"')
    assert code == 0
    (path,) = project.trees()
    assert pathlib.Path(path, "keep").read_text() == "mine\n"
    assert "job turn: %s is not removed: it is no longer the copy this run made" % path in err
    assert not [call for call, _ in project.calls() if "remove" in call]


def test_a_copy_whose_mark_in_git_is_not_this_runs_is_never_removed(project):
    trees = shlex.quote(str(project.top / ".toygit" / "trees.json"))
    code, _, err = project.sh("HEAD", "sed 's/process [0-9]*/process 1/' %s > t && cp t %s" % (trees, trees))
    assert code == 0 and "is not removed: it is no longer the copy this run made" in err
    assert len(project.trees()) == 1 and not [call for call, _ in project.calls() if "remove" in call]


def test_a_stop_while_it_waits_makes_no_copy(project):
    project.pond.other("brook")
    project.pond.at = {3: lambda: os.kill(os.getpid(), signal.SIGTERM)}
    code, _, err = project.sh("HEAD", SAY)
    assert code == 143 and "the command not run" in err
    assert project.nothing_left() and not [call for call, _ in project.calls() if "add" in call]


def as_program(project, *command):
    started = subprocess.Popen([sys.executable, COMMAND, "turn", "--as", "pond", "--clean", "HEAD", "--", *command],
                               cwd=str(project.top), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    project.scene.runners.append(started)
    return started


def test_a_stop_while_the_command_runs_is_passed_on_and_the_copy_goes(project):
    project.scene.hold("A")
    started = as_program(project, STUB, "A", "0")
    project.scene.wait_until(lambda: project.scene.log())
    assert len(project.trees()) == 1
    started.send_signal(signal.SIGTERM)
    started.communicate(timeout=10)
    assert started.returncode == 143
    assert project.nothing_left()


def test_a_copy_left_by_a_run_that_was_killed_is_named_and_neither_used_nor_removed(project):
    project.scene.hold("A")
    started = as_program(project, STUB, "A", "0")
    project.scene.wait_until(lambda: project.scene.log())
    (left,) = project.trees()
    code, _, err = project.sh("HEAD", "exit 0", before=("--under", "1m"))
    assert code == 0 and "was left by" not in err       # its run lives, so nothing is said of it
    started.kill()
    started.wait(timeout=10)            # its command goes on, and still has its output
    code, _, err = project.sh("HEAD", 'pwd -P > "$JOBSTUB_DIR/said"')
    assert code == 0
    assert err.splitlines()[0] == (
        "job turn: a copy of commit %s was left by a run that was killed (process %d): %s; see that nothing runs in it, then: "
        "git -C %s worktree remove --force --force %s" % (TWO, started.pid, left, shlex.quote(str(project.top)), left))
    assert project.said().strip() != left
    assert list(project.trees()) == [left] and os.path.isdir(left)


def test_somebody_elses_worktree_is_not_spoken_of(project):
    (project.top / ".toygit" / "trees.json").write_text(json.dumps({"/elsewhere/work": [ONE, "on a stick"]}))
    code, _, err = project.sh("HEAD", "exit 0")
    assert code == 0 and "elsewhere" not in err
    assert list(project.trees()) == ["/elsewhere/work"]


def test_dry_run_says_the_commit_and_makes_nothing(project):
    code, out, err = project.turn("HEAD", "make", before=("--dry-run",))
    assert (code, err) == (0, "")
    assert out == "Would run at once, in a copy of commit %s: make\n" % TWO
    assert project.nothing_left() and not project.pond.turns.exists()


def test_a_git_folder_in_the_environment_does_not_mislead_it(project, monkeypatch):
    monkeypatch.setenv("GIT_DIR", "/nowhere")
    assert project.sh("HEAD", SAY)[0] == 0
    assert {tuple(names) for _, names in project.calls()} == {()}


def test_git_is_given_nothing_but_its_few_argument_lists():
    reason, path = "job turn --clean 0123456789abcdef: process 12", "/t/p-111111111111-0123456789abcdef"
    good = [["rev-parse", "--show-toplevel"], ["rev-parse", "--verify", "--quiet", "--end-of-options", "x^{commit}"],
            ["cat-file", "-e", ONE + ":./a b"], ["worktree", "list", "--porcelain"],
            ["worktree", "add", "--quiet", "--detach", "--lock", "--reason", reason, path, ONE],
            ["worktree", "remove", "--force", "--force", path]]
    bad = [["worktree", "remove", "--force", "--force", "/Users/somebody/project"], ["worktree", "prune"],
           ["worktree", "remove", "--force", "--force", "p-111111111111-0123456789abcdef"], ["push"], ["rev-parse", "HEAD"],
           ["worktree", "add", "--quiet", "--detach", "--lock", "--reason", "mine", path, ONE],
           ["worktree", "add", "--quiet", "--detach", "--lock", "--reason", reason, path, "HEAD"], []]
    assert [cleancopy.allowed(args) for args in good + bad] == [True] * len(good) + [False] * len(bad)
    for args in bad:
        with pytest.raises(ValueError, match="job turn --clean gives git only"):
            cleancopy.run_git("/", args)


# What gardener's helper found on reading 1321ab2 (25 December 2026)

def test_a_copy_removed_half_way_is_named_with_the_folder_to_remove_by_hand(project, monkeypatch):
    """git drops its own entry even when it could not delete the folder, so no line of git's can finish it (M2)."""
    monkeypatch.setenv("TOYGIT_FAIL", "remove")
    code, _, err = project.sh("HEAD", "exit 3")
    assert code == 3 and project.trees() == {}
    (left,) = project.temp.iterdir()
    assert err.splitlines()[-1] == (
        "job turn: the copy is not wholly removed: error: failed to delete '%s': Permission denied. git no longer lists it, so no "
        "later run will name it: look in %s, see that nothing runs in it, and remove that folder by hand"
        % (os.path.realpath(str(left)), os.path.realpath(str(left))))


def test_the_command_in_the_copy_is_not_sent_to_the_projects_own_repository(project, monkeypatch):
    """From a hook, or a session that exported one, the caller's GIT_DIR would have the suite's git work on the project (M5)."""
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX", "GIT_COMMON_DIR", "GIT_CONFIG_COUNT", "GIT_AUTHOR_NAME"):
        monkeypatch.setenv(name, "x")
    listed = "env | sed -n 's/^\\(GIT_[A-Z_]*\\)=.*/\\1/p' | sort > \"$JOBSTUB_DIR/said\""
    assert project.sh("HEAD", listed)[0] == 0
    assert project.said() == "GIT_AUTHOR_NAME\n"
    assert project.pond.turn("--", "/bin/sh", "-c", listed)[0] == 0
    assert len(project.said().splitlines()) == 7        # without --clean the command has them, as ever


def test_a_copy_whose_run_lives_is_not_called_left_before_it_is_locked(project):
    """git lists a copy with its reason before its files are written, and the lock comes after (M1)."""
    being_made = project.temp / "being-made"
    being_made.mkdir()
    (project.top / ".toygit" / "trees.json").write_text(json.dumps(
        {str(being_made): [ONE, "job turn --clean 0123456789abcdef: process %d" % os.getpid()]}))
    code, _, err = project.sh("HEAD", "exit 0")
    assert code == 0 and "was left by" not in err


def test_no_temporary_folder_is_said_and_the_command_not_run(project, monkeypatch):
    def none():
        raise FileNotFoundError(2, "No usable temporary directory found in ['/tmp']")
    monkeypatch.setattr("tempfile.gettempdir", none)
    code, _, err = project.sh("HEAD", SAY)
    assert (code, err) == (125, "job turn: no copy of commit %s: No usable temporary directory found in ['/tmp']; the command is "
                                "not run\n" % TWO)


def test_git_gone_at_the_clean_up_leaves_the_commands_exit_code_as_it_was(project, monkeypatch):
    monkeypatch.setenv("PATH", str(project.scene.tmp / "bin"))      # not the Mac's own git
    git = shlex.quote(str(project.scene.tmp / "bin" / "git"))
    code, _, err = project.sh("HEAD", "/bin/rm %s; exit 3" % git)
    assert code == 3
    (left,) = project.trees()
    assert err.splitlines()[1:] == [
        "job turn: %s is not removed: whether it is still the copy this run made is not known: git is not installed; look, then: git "
        "-C %s worktree remove --force --force %s" % (left, shlex.quote(str(project.top)), left)]


def test_a_git_that_cannot_be_started_is_said_as_one_that_is_not_there_is(project, monkeypatch):
    def refused(*_, **__):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(InProcess, "Popen", staticmethod(refused))
    assert project.sh("HEAD", SAY)[::2] == (2, "job turn: --clean: git cannot be started: Permission denied\n")


def test_a_list_git_cannot_give_is_not_taken_for_an_empty_one(project, monkeypatch):
    monkeypatch.setenv("TOYGIT_FAIL", "list")
    code, _, err = project.sh("HEAD", "exit 3")
    (left,) = project.trees()
    first, _, last = err.splitlines()
    assert code == 3
    assert first == "job turn: whether a run that was killed left a copy is not known: fatal: the list went wrong"
    assert last.startswith("job turn: %s is not removed: whether it is still the copy this run made is not known: fatal: the list went "
                           "wrong; look, then: git -C " % left)


def test_the_copy_goes_though_the_folder_it_was_started_in_is_gone(project, monkeypatch):
    """A change of branch in the project takes a subfolder away while the suite runs (M4)."""
    monkeypatch.chdir(project.top / "sub")
    code, _, err = project.sh("HEAD", "rmdir %s; exit 3" % shlex.quote(str(project.top / "sub")))
    assert code == 3 and len(err.splitlines()) == 1, err
    assert project.nothing_left()


def test_a_name_that_leaves_a_commit_out_is_refused(project):
    code, out, err = project.pond.turn("--clean=^HEAD", "--", "true")
    assert (code, out, err) == (2, "", "job turn: --clean: git knows no commit '^HEAD' here\n")


# A git that hangs (gardener's I1 of its reading of 1321ab2): a filter that fetches from the network, a password asked for

EVER = 10 ** 6
MAY_RUN = "what it had started, a filter say, may still run"


@pytest.fixture
def git(monkeypatch):
    """How the stand-in git hangs: set `git.hangs`, `git.stubborn`, `git.ticking`."""
    for name, value in (("hangs", {}), ("stubborn", False), ("ticking", staticmethod(lambda ticks: None)), ("held_open", False)):
        monkeypatch.setattr(InProcess, name, value)
    return InProcess


def stops_at(*ticks):
    return staticmethod(lambda tick: os.kill(os.getpid(), signal.SIGTERM) if tick in ticks else None)


def test_a_copy_that_takes_long_is_spoken_of_and_waited_for(project, git):
    git.hangs = {"add": 100}
    code, _, err = project.sh("HEAD", "exit 3")
    assert code == 3 and SENT == [] and project.nothing_left()
    assert err.splitlines()[0] == "job turn: git is still making the copy of commit %s; it is stopped after 5m, or at a second stop" % TWO


def test_a_copy_that_is_never_made_gives_up_the_turn(project, git):
    git.hangs = {"add": EVER}
    code, _, err = project.sh("HEAD", SAY)
    assert code == 125 and SENT == ["TERM"] and project.nothing_left() and not (project.scene.stub / "said").exists()
    assert err.splitlines()[-1] == ("job turn: no copy of commit %s: git worktree add had not ended after 5m and was stopped; %s; the command is not "
                                    "run" % (TWO, MAY_RUN))
    assert project.pond.states() == [("pond", "ended")]


def test_one_stop_while_the_copy_is_made_waits_for_git(project, git):
    git.hangs, git.ticking = {"add": 9}, stops_at(2)
    code, _, _ = project.sh("HEAD", SAY)
    assert code == 143 and SENT == [] and project.nothing_left() and not (project.scene.stub / "said").exists()


def test_a_second_stop_while_the_copy_is_made_ends_git(project, git):
    git.hangs, git.ticking = {"add": EVER}, stops_at(2, 4)
    code, _, err = project.sh("HEAD", SAY)
    assert code == 143 and SENT == ["TERM"] and project.nothing_left() and not (project.scene.stub / "said").exists()
    assert err == "job turn: no copy of commit %s: git worktree add was stopped; %s; the command is not run\n" % (TWO, MAY_RUN)


def test_a_git_that_does_not_end_is_killed_and_what_it_had_begun_is_named(project, git):
    git.hangs, git.stubborn = {"add": EVER}, True
    code, _, err = project.sh("HEAD", SAY)
    (left,) = project.trees()
    assert code == 125 and SENT == ["TERM", "KILL"]
    assert "; what git had begun is left: %s; see that nothing runs in it, then: git -C %s worktree remove --force --force %s; the command " % (
        left, shlex.quote(str(project.top)), left) in err


def test_a_copy_that_is_never_removed_is_named_and_the_commands_exit_code_kept(project, git):
    git.hangs = {"remove": EVER}
    code, _, err = project.sh("HEAD", "exit 3")
    assert len(project.trees()) == 1
    assert code == 3 and err.splitlines()[-1].startswith(
        "job turn: the copy is still there: git worktree remove had not ended after 5m and was stopped; %s; look, then: git -C " % MAY_RUN)


def test_stops_that_came_before_do_not_cut_the_removal_short(project, git):
    git.hangs = {"remove": 5}
    code, _, _ = project.sh("HEAD", "trap '' TERM; kill -TERM %d; kill -TERM %d; sleep 0.1; exit 3" % (os.getpid(), os.getpid()))
    assert code == 3 and SENT == [] and project.nothing_left()


def test_a_question_git_never_answers_is_refused_before_any_waiting(project, git):
    git.hangs = {"rev-parse": EVER}
    assert project.sh("HEAD", SAY)[::2] == (2, "job turn: --clean: git rev-parse had not ended after 1m and was stopped; %s\n" % MAY_RUN)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("word", ["add", "remove", "rev-parse", "list"])
def test_a_git_that_has_ended_is_not_waited_for_while_something_keeps_its_output_open(project, git, word):
    """What it said is what it had said by then; the copy is whole, used and taken away."""
    looks = []
    git.hangs, git.held_open, git.ticking = {word: EVER}, True, staticmethod(looks.append)
    code, _, err = project.sh("HEAD", "exit 3")
    assert (code, SENT, len(err.splitlines())) == (3, [], 1) and project.nothing_left()
    assert set(looks) == {1}
