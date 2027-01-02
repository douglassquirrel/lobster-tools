"""job turn --on NAME (qiang's Request 46): one commit's tree goes to another Mac, the command runs there in that Mac's turn, and
only its output and one result come back. ssh is the stand-in tests/stubs/onmacstub, which runs the real program of the far side
on this machine under another home folder and machine name; git is the stand-in worktreestub; prepare-venv there is a stand-in."""
import fcntl
import io
import json
import os
import pathlib
import signal
import subprocess
import sys
import tarfile
import time

import pytest
from job_helpers import COMMAND
from test_job_turn import Pond
from test_job_turn_clean import ONE, Project

from lobstertools import cleancopy, onmac

STUBS = pathlib.Path(__file__).resolve().parents[1] / "stubs"
CONF = {"ON_factory_HOST": "factory-mac.local", "ON_factory_USER": "claude-test", "ON_factory_KEY": "/invented/key",
        "ON_factory_KNOWN_HOSTS": "/invented/known_hosts", "ON_factory_MACHINE": "Factory-Mac"}


class There:
    """A toy project that is a claw, and the other Mac: a home folder, a name and a PATH of its own."""

    def __init__(self, scene, monkeypatch):
        self.scene, self.patch = scene, monkeypatch
        self.pond = Pond(scene, monkeypatch)
        self.project = Project(self.pond, monkeypatch)
        (self.project.top / "lobster.conf").write_text("KIND=code\nSELF=pond\nKEEP_OUTPUT=yes\n")
        self.home = scene.tmp / "there"
        self.home.mkdir()
        here, there = scene.tmp / "bin", scene.tmp / "bin-there"
        there.mkdir()
        (here / "ssh").symlink_to(STUBS / "onmacstub")
        (here / "scutil").symlink_to(STUBS / "onmactools")
        for name in ("scutil", "sw_vers", "pmset", "caffeinate"):
            (there / name).symlink_to(STUBS / "onmactools")
        monkeypatch.setenv("SSHSTUB_DIR", str(scene.stub))
        monkeypatch.setenv("SSHSTUB_HOME", str(self.home))
        monkeypatch.setenv("SSHSTUB_NAME", "Factory-Mac")
        monkeypatch.setenv("SSHSTUB_PATH", "%s:/usr/bin:/bin:/usr/sbin:/sbin" % there)
        monkeypatch.delenv("SSHSTUB_MODE", raising=False)
        monkeypatch.setattr(onmac, "TOOLS", str(STUBS / "preparestub"))
        monkeypatch.setattr(onmac, "this_machine", lambda: "Home-Mac")
        self.conf(CONF)

    def conf(self, settings):
        (self.pond.home / ".lobster-tools.conf").write_text("".join("%s=%s\n" % pair for pair in settings.items()))

    def files(self, commit="2" * 40, **files):
        folder = self.project.top / ".toygit" / "commits" / commit
        for name, text in files.items():
            (folder / name.replace("__", ".").replace("_", "-")).write_text(text)

    def on(self, capfd, *command, flags=()):
        self.pond.by_hand()
        capfd.readouterr()
        code, out, err = self.scene.run("turn", "--as", "pond", "--on", "factory", "--clean", "HEAD", *flags, "--", *command)
        caught = capfd.readouterr()
        return code, out + caught.out, err + caught.err

    def trees(self):
        return self.home / "factory-trees"

    def runs(self):
        folder = self.trees() / "runs"
        return sorted(os.listdir(folder)) if folder.exists() else []

    def calls(self):
        path = self.scene.stub / "calls"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def records(self, queue="factory"):
        return [json.loads(line) for line in (self.pond.turns / queue / "runs.jsonl").read_text().splitlines()]

    def wait_for(self, test):
        limit = time.monotonic() + 10
        while not test():
            assert time.monotonic() < limit, "gave up waiting"
            time.sleep(0.02)


@pytest.fixture
def there(scene, monkeypatch):
    return There(scene, monkeypatch)


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_a_green_run_there_shows_its_output_names_the_place_and_is_recorded(there, capfd):
    code, out, err = there.on(capfd, "/bin/sh", "-c", "cat text; echo to-stderr >&2")
    assert (code, out) == (0, "two")
    assert "to-stderr" in err
    assert "on factory (Factory-Mac, macOS 26.9, Python " in err and "commit %s" % ("2" * 40) in err
    assert "80%" in err and "GB free" in err and "load " in err
    record = there.records()[-1]
    assert (record["on"], record["machine"], record["macos"], record["exit"], record["commit"]) == (
        "factory", "Factory-Mac", "26.9", 0, "2" * 40)
    assert there.runs() == []


def test_the_commands_own_exit_code_comes_back(there, capfd):
    code, _, _ = there.on(capfd, "/bin/sh", "-c", "exit 3")
    assert code == 3
    assert there.records()[-1]["exit"] == 3


def test_ssh_is_given_the_guarded_options_and_no_argument_of_the_command(there, capfd):
    hostile = "it's \"q\" $HOME `x` \\ café\nnext; rm -rf /"
    code, out, _ = there.on(capfd, "/bin/sh", "-c", 'printf %s "$1"', "sh", hostile)
    assert (code, out) == (0, hostile)
    (argv,) = there.calls()
    for pair in (("-F", "none"), ("-i", "/invented/key"), ("-o", "IdentitiesOnly=yes"), ("-o", "IdentityAgent=none"),
                 ("-o", "BatchMode=yes"), ("-o", "ForwardAgent=no"), ("-o", "ForwardX11=no"),
                 ("-o", "ClearAllForwardings=yes"), ("-o", "StrictHostKeyChecking=yes"),
                 ("-o", "UserKnownHostsFile=/invented/known_hosts")):
        assert argv[argv.index(pair[1]) - 1] == pair[0]
    assert "-4" in argv and "-T" in argv and "-R" not in argv and "-L" not in argv
    assert argv[-2] == "claude-test@factory-mac.local"
    assert not any(word in argv[-1] for word in ("café", "rm -rf", "printf"))


def test_only_what_the_commit_holds_is_sent(there, capfd):
    (there.project.top / "env.secret").write_text("invented-value")
    code, out, _ = there.on(capfd, "/bin/sh", "-c", "ls -A")
    assert code == 0 and "text" in out and "env.secret" not in out and ".toygit" not in out


def test_project_is_the_sent_tree_there(there, capfd):
    code, out, _ = there.on(capfd, "/bin/sh", "-c", "cat \"$1\"; pwd", "sh", "{project}/text")
    assert code == 0 and out.startswith("two") and str(there.trees() / "runs") in out


@pytest.mark.parametrize("mode", ["down", "unknown-host"])
def test_a_mac_that_is_not_reached_is_121_and_said(there, capfd, mode):
    there.patch.setenv("SSHSTUB_MODE", mode)
    code, out, err = there.on(capfd, "/bin/sh", "-c", "echo ran")
    assert (code, out) == (121, "")
    assert "no answer from factory: the command did not run there" in err


def test_a_line_that_breaks_is_121_and_the_run_there_ends(there, capfd):
    there.patch.setenv("SSHSTUB_MODE", "cut")
    pid = there.home / "pid"
    code, _, err = there.on(capfd, "/bin/sh", "-c", 'echo $$ > "$HOME/pid"; echo CUTHERE; exec /bin/sleep 30')
    assert code == 121 and "no answer from factory" in err and "may have run" in err
    there.wait_for(lambda: not alive(int(pid.read_text())) and there.runs() == [])


def test_a_machine_that_is_not_the_one_named_is_left_alone(there, capfd):
    there.patch.setenv("SSHSTUB_NAME", "Some-Other-Mac")
    code, out, err = there.on(capfd, "/bin/sh", "-c", "echo ran")
    assert (code, out) == (121, "")
    assert "Some-Other-Mac, not Factory-Mac" in err
    assert not there.trees().exists()


def test_this_macs_own_name_is_refused_before_anything_is_sent(there, capfd):
    there.patch.setattr(onmac, "this_machine", lambda: "Factory-Mac")
    code, _, err = there.on(capfd, "true")
    assert code == 2 and "is this Mac" in err and there.calls() == []


def test_a_name_without_all_its_settings_is_refused(there, capfd):
    there.conf({"ON_factory_HOST": "factory-mac.local"})
    code, _, err = there.on(capfd, "true")
    assert code == 2 and there.calls() == []
    for name in ("ON_factory_USER", "ON_factory_KEY", "ON_factory_KNOWN_HOSTS", "ON_factory_MACHINE"):
        assert name in err


@pytest.mark.parametrize("name", ["a b", "-x", "a/b"])
def test_a_name_that_is_no_plain_word_is_refused(there, capfd, name):
    code, _, _ = there.scene.run("turn", "--on=" + name, "--clean", "HEAD", "--", "true")
    assert code == 2 and there.calls() == []


def test_only_a_claws_commit_is_sent(there, capfd):
    (there.project.top / "lobster.conf").write_text("KIND=desk\n")
    code, _, err = there.on(capfd, "true")
    assert code == 2 and "KIND=code" in err and there.calls() == []


def test_on_needs_clean_and_a_shortened_flag_is_refused(there):
    code, _, err = there.scene.run("turn", "--on", "factory", "--", "true")
    assert code == 2 and "--clean" in err
    assert there.scene.run("turn", "--or", "--", "true")[0] == 2
    assert there.scene.run("turn", "--or-here", "--", "true")[0] == 2
    assert there.scene.run("turn", "--needs", "x", "--", "true")[0] == 2


def test_dry_run_sends_nothing(there, capfd):
    code, out, _ = there.on(capfd, "true", flags=["--dry-run"])
    assert code == 0 and "Would run on factory (claude-test@factory-mac.local), commit %s" % ("2" * 40) in out
    assert there.calls() == [] and not there.pond.turns.exists()


def test_a_second_run_for_that_mac_waits_for_its_turn_there(there):
    there.trees().mkdir()
    held = os.open(there.trees() / "turn.lock", os.O_RDWR | os.O_CREAT)
    fcntl.flock(held, fcntl.LOCK_EX)
    program = subprocess.Popen([sys.executable, COMMAND, "turn", "--on", "factory", "--clean", "HEAD", "--", "cat", "text"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=program_env(there))
    there.scene.runners.append(program)
    line = next(line for line in program.stderr if "waiting for the turn there" in line)
    assert line and program.poll() is None
    os.close(held)
    out, _ = program.communicate(timeout=20)
    assert (program.returncode, out) == (0, "two")


def program_env(there):
    """For `job turn` as a program of its own: what the in-process patches say, as far as the environment can say it."""
    return dict(os.environ, LOBSTER_ON_TOOLS=str(STUBS / "preparestub"))


def test_a_stop_here_ends_the_run_there(there):
    program = subprocess.Popen([sys.executable, COMMAND, "turn", "--on", "factory", "--clean", "HEAD", "--", "/bin/sh", "-c",
                                'echo $$ > "$HOME/pid"; /bin/sleep 30'],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=program_env(there))
    there.scene.runners.append(program)
    pid = there.home / "pid"
    there.wait_for(lambda: pid.exists() and pid.read_text().strip())
    program.send_signal(signal.SIGINT)
    program.communicate(timeout=20)
    assert program.returncode == 128 + signal.SIGINT
    there.wait_for(lambda: not alive(int(pid.read_text())) and there.runs() == [])


def test_a_line_that_falls_silent_ends_the_run_there(there, capfd):
    there.patch.setattr(onmac, "SILENCE", 1)
    there.patch.setattr(onmac, "BEAT", 600)
    code, _, err = there.on(capfd, "/bin/sleep", "30")
    assert code == 121 and "the line fell silent" in err and there.runs() == []


def test_what_a_dead_run_left_is_ended_and_removed_first(there, capfd):
    left = there.trees() / "runs" / "0123456789abcdef"
    left.mkdir(parents=True)
    (left / "junk").write_text("x")
    orphan = subprocess.Popen(["/bin/sleep", "30"], cwd=str(left), start_new_session=True)
    try:
        code, _, err = there.on(capfd, "true")
        assert code == 0 and "left by a run that was cut off" in err and "1 process" in err
        assert orphan.wait(timeout=10) != 0 and there.runs() == []
    finally:
        orphan.kill()


def test_a_program_the_command_leaves_running_is_ended(there, capfd):
    code, _, err = there.on(capfd, "/bin/sh", "-c", '/bin/sleep 30 >/dev/null 2>&1 & echo $! > "$HOME/pid"')
    assert code == 0 and "ended 1 process the command left running" in err
    there.wait_for(lambda: not alive(int((there.home / "pid").read_text())))


def test_the_venv_is_made_once_kept_and_made_anew_when_the_needs_change(there, capfd):
    there.files(requirements_dev__txt="pytest\n")
    made = there.home / "made"
    for _ in range(2):
        code, out, _ = there.on(capfd, "{project}/.venv/bin/pytest")
        assert code == 0 and "stand-in pytest: 3 passed" in out
    assert len(made.read_text().splitlines()) == 1
    there.files(requirements_dev__txt="pytest\nruff\n")
    code, _, err = there.on(capfd, "{project}/.venv/bin/pytest")
    assert code == 0 and "making the environment there" in err
    assert len(made.read_text().splitlines()) == 2


def test_an_environment_that_cannot_be_made_is_121_and_is_tried_again(there, capfd):
    there.files(needs__txt="broken\n")
    for _ in range(2):
        code, out, err = there.on(capfd, "/bin/sh", "-c", "echo ran", flags=["--needs", "needs.txt"])
        assert code == 121 and "ran" not in out and "the environment could not be made" in err and "no such package" in err
    assert len((there.home / "made").read_text().splitlines()) == 2
    assert there.runs() == []


def test_needs_that_the_commit_does_not_hold_is_refused(there, capfd):
    code, _, err = there.on(capfd, "true", flags=["--needs", "nowhere.txt"])
    assert code == 2 and "nowhere.txt is not in commit" in err and there.calls() == []


def test_or_here_runs_it_here_when_that_mac_is_not_there_and_says_so(there, capfd):
    there.patch.setenv("SSHSTUB_MODE", "down")
    code, _, err = there.on(capfd, "/bin/sh", "-c", 'cat text > "$JOBSTUB_DIR/said"', flags=["--or-here"])
    assert code == 0 and there.project.said() == "two"
    assert "running it here instead, as --or-here asks" in err
    assert there.records("default")[-1]["exit"] == 0


def test_or_here_never_runs_it_twice(there, capfd):
    there.patch.setenv("SSHSTUB_MODE", "cut")
    code, _, _ = there.on(capfd, "/bin/sh", "-c", "echo CUTHERE; exec /bin/sleep 30", flags=["--or-here"])
    assert code == 121 and not (there.scene.stub / "said").exists()
    assert not (there.pond.turns / "default").exists()


def test_the_tools_sent_are_the_named_step_and_run_from_where_they_are_unpacked(there, tmp_path):
    there.patch.undo()
    with tarfile.open(fileobj=io.BytesIO(onmac.tools_tar(onmac.TOOLS))) as tar:
        names = tar.getnames()
        tar.extractall(str(tmp_path / "unpacked"))
    assert "prepare-venv" in names and "lobstertools/prepare.py" in names
    assert not any(name.endswith(".pyc") or ".conf" in name for name in names)
    found = subprocess.run([sys.executable, "-B", str(tmp_path / "unpacked" / "prepare-venv"), "--help"], capture_output=True, check=False)
    assert found.returncode == 0


def test_a_tree_with_a_link_that_leads_out_is_refused_there(there, capfd):
    (there.project.top / ".toygit" / "commits" / ("2" * 40) / "way-out").symlink_to("/etc")
    code, _, err = there.on(capfd, "true")
    assert code == 121 and "leads out of the tree" in err and there.runs() == []


def test_the_clean_test_commit_is_still_the_one_named(there, capfd):
    _, out, _ = there.on(capfd, "cat", "text")
    assert out == "two" and ONE != "2" * 40


def test_a_leftover_that_cannot_be_removed_is_not_called_removed(there, capfd):
    left = there.trees() / "runs" / "0123456789abcdef"
    (left / "held").mkdir(parents=True)
    (left / "held" / "file").write_text("x")
    (left / "held").chmod(0o500)
    try:
        code, _, err = there.on(capfd, "true")
        assert code == 0 and "could not remove all of %s" % left in err and "removed %s" % left not in err
    finally:
        (left / "held").chmod(0o700)


def test_the_output_from_there_is_kept_here_where_the_project_asks(there, capfd):
    there.on(capfd, "/bin/sh", "-c", "echo from-there; echo and-errors >&2")
    (kept,) = (there.pond.turns / "factory" / "outputs").iterdir()
    assert "from-there" in kept.read_text() and "and-errors" in kept.read_text()
    assert there.records()[-1]["output"] == str(kept)


# gardener's reading of e7773e6, 30 December: four points before the first use, and two improves

def test_a_line_that_dies_as_the_far_side_is_ready_runs_nothing_there(there, capfd):
    there.patch.setenv("SSHSTUB_MODE", "deaf")
    code, _, err = there.on(capfd, "/bin/sh", "-c", 'echo ran > "$HOME/ran"; /bin/sleep 30')
    assert code == 121 and "did not run there" in err
    there.wait_for(lambda: there.runs() == [])
    assert not (there.home / "ran").exists()


def test_the_environment_is_made_anew_when_a_file_it_names_changes(there, capfd):
    there.files(requirements_dev__txt="-r more.txt\n", more__txt="pytest\n")
    assert there.on(capfd, "{project}/.venv/bin/pytest")[0] == 0
    there.files(more__txt="pytest\nruff\n")
    assert there.on(capfd, "{project}/.venv/bin/pytest")[0] == 0
    assert len((there.home / "made").read_text().splitlines()) == 2


def test_what_runs_there_hears_a_hangup(there, capfd):
    code, out, _ = there.on(capfd, "/bin/sh", "-c", "kill -HUP $$; echo survived")
    assert (code, out) == (128 + signal.SIGHUP, "")


def test_or_here_runs_the_commit_that_was_to_be_sent(there, capfd):
    real = onmac.Remote.run

    def head_moves_meanwhile(self, *args, **kwargs):
        there.project.names(HEAD=ONE)
        return real(self, *args, **kwargs)

    there.patch.setattr(onmac.Remote, "run", head_moves_meanwhile)
    there.patch.setenv("SSHSTUB_MODE", "down")
    code, _, _ = there.on(capfd, "/bin/sh", "-c", 'cat text > "$JOBSTUB_DIR/said"', flags=["--or-here"])
    assert code == 0 and there.project.said() == "two"


def test_processes_that_cannot_be_listed_leave_the_folder_and_say_so(there, capfd):
    (there.scene.tmp / "bin-there" / "ps").symlink_to("/usr/bin/false")
    left = there.trees() / "runs" / "0123456789abcdef"
    left.mkdir(parents=True)
    code, out, err = there.on(capfd, "/bin/sh", "-c", "echo ran")
    assert (code, out) == (121, "") and "the processes cannot be listed" in err
    assert left.is_dir()


def test_an_exit_code_that_is_none_is_no_answer(there):
    for wrong in (256, -1):
        talk = onmac.Talk.__new__(onmac.Talk)
        talk.why, talk.remote = None, type("R", (), {"result": None})()
        assert talk.take(b"R", json.dumps({"exit": wrong}).encode())
        assert talk.remote.result is None and talk.why == "its result cannot be read"


def test_the_key_of_an_environment_is_made_by_the_real_prepare_venvs_own_reader(tmp_path):
    from lobstertools import remote_agent
    tools = str(pathlib.Path(__file__).resolve().parents[2])
    (tmp_path / "needs.txt").write_text("-r more.txt\n")
    (tmp_path / "more.txt").write_text("pytest\n")
    first = remote_agent.key_of(str(tmp_path / "needs.txt"), tools)
    (tmp_path / "prepare-venv.conf").write_text("ALLOW_YOUNGER=pytest==9.0.0 wanted\n")
    second = remote_agent.key_of(str(tmp_path / "needs.txt"), tools)
    assert len(first) == 16 and first != second


def test_or_here_help_says_when_it_runs_it_here(there):
    code, out, _ = there.scene.run("turn", "--help")
    said = " ".join(out.split())
    assert code == 0 and "when there is no answer from there before the command was to start (exit 121), say so and run it here instead" in said


def test_a_program_missing_there_ends_127_and_is_not_run_here(there, capfd):
    code, _, err = there.on(capfd, "no-such-program-161", flags=["--or-here"])
    assert code == 127 and "running it here instead" not in err and not (there.pond.turns / "default").exists()


# What a claw marks export-ignore stays here unless --with names it (cast-tools' report; gardener's answer "B").

def marked(there):
    folder = there.project.top / ".toygit" / "commits" / ("2" * 40)
    (folder / ".gitattributes").write_text("hidden export-ignore\nsecret export-ignore\n")
    (folder / "hidden").mkdir()
    for name, text in (("one", "first\n"), ("two", "second\n"), ("tool", "#!/bin/sh\necho ran\n")):
        (folder / "hidden" / name).write_text(text)
    (folder / "hidden" / "tool").chmod(0o755)
    (folder / "secret").write_text("never\n")


LOOK = ("/bin/sh", "-c", "echo [; ls hidden 2>/dev/null; echo ][; ls; echo ]; hidden/tool 2>/dev/null; true")


def test_with_sends_a_marked_folder_and_says_what_stayed_out(there, capfd):
    marked(there)
    code, out, err = there.on(capfd, *LOOK, flags=["--with", "hidden/"])
    assert code == 0, err
    assert "[\none\ntool\ntwo\n]" in out and "ran\n" in out and "secret" not in out
    assert "left out by its claw's own marks: 1 file under secret (--with PATH sends one)" in err
    assert ", with hidden, exit 0" in err
    assert there.records()[-1]["with"] == ["hidden"]


def test_with_one_file_of_a_marked_folder_sends_nothing_beside_it(there, capfd):
    marked(there)
    code, out, err = there.on(capfd, *LOOK, flags=["--with", "hidden/one"])
    assert code == 0 and "[\none\n]" in out and "ran" not in out
    assert "left out by its claw's own marks: 3 files under hidden/, secret (--with PATH sends one)" in err


def test_without_with_the_marked_stay_out_and_it_is_said(there, capfd):
    marked(there)
    code, out, err = there.on(capfd, *LOOK)
    assert code == 0 and "[\n]" in out and "never" not in out
    assert "left out by its claw's own marks: 4 files under hidden/, secret (--with PATH sends one)" in err
    assert "with" not in there.records()[-1]


@pytest.mark.parametrize("flag, said", [
    ("--with=..", "--with takes a path in the commit"), ("--with=hidden/../text", "--with takes a path in the commit"),
    ("--with=/etc/hosts", "--with takes a path in the commit"), ("--with=-x", "--with takes a path in the commit"),
    ("--with=.", "--with takes a path in the commit"), ("--with=absent", "--with: absent is not in commit"),
    ("--with=text", "--with: text is not left out: it is sent as it is")])
def test_a_wrong_with_is_refused_before_anything_is_sent(there, capfd, flag, said):
    marked(there)
    code, _, err = there.on(capfd, "true", flags=[flag])
    assert code == 2 and said in err and there.calls() == []


def test_with_goes_with_on_only(there):
    code, _, err = there.scene.run("turn", "--with", "x", "--", "true")
    assert code == 2 and "--with go with --on NAME only" in err


def test_a_tree_with_no_marks_says_nothing_of_them(there, capfd):
    code, _, err = there.on(capfd, "true")
    assert code == 0 and "left out" not in err


def test_git_may_list_a_commit_and_read_one_file_of_it_by_its_hash():
    commit = "2" * 40
    good = [["ls-tree", "-r", "-z", commit], ["cat-file", "blob", commit]]
    bad = [["ls-tree", "-r", "-z", "HEAD"], ["cat-file", "blob", "HEAD"], ["cat-file", "blob", commit + ":text"]]
    assert [cleancopy.allowed(args) for args in good + bad] == [True, True, False, False, False]


def as_git_makes_it(path):
    """A tar with what every git archive has: a global header holding the commit's id."""
    with tarfile.open(path, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": "2" * 40}) as tar:
        member = tarfile.TarInfo("text")
        member.size = 4
        tar.addfile(member, io.BytesIO(b"two\n"))


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_with_nothing_to_add_the_tar_is_left_as_git_made_it(tmp_path):
    path = tmp_path / "tree.tar"
    as_git_makes_it(path)
    before = path.read_bytes()
    onmac.put_in(str(path), None, {})
    assert path.read_bytes() == before
    with tarfile.open(path) as tar:
        assert tar.getnames() == ["text"]
