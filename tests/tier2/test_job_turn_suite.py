"""job turn --suite, job passed, and session-check end going by them (gardener's Request 125): of which commit a whole
suite's pass is, and whether what was pushed is one that passed. git is a stand-in; every name is invented."""
import json
import pathlib

import pytest
from job_helpers import scene  # noqa: F401  (a fixture)
from test_job_turn import Pond
from test_session_check import LEVEL, env, tell  # noqa: F401  (a fixture)

from lobstertools import cleancopy

HEAD, NEXT = "1" * 40, "2" * 40
STUB = pathlib.Path(__file__).resolve().parents[1] / "stubs" / "suitegit"
NOW = "2026-10-10T12:00:00+00:00"

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")


@pytest.fixture
def pond(scene, monkeypatch):  # noqa: F811
    made = Pond(scene, monkeypatch)
    bin_ = scene.tmp / "bin"
    bin_.mkdir()
    (bin_ / "git").symlink_to(STUB)
    monkeypatch.setenv("PATH", "%s:/usr/bin:/bin" % bin_)
    made.state = scene.tmp / "git.json"
    monkeypatch.setenv("SUITEGIT", str(made.state))
    monkeypatch.setenv("LOBSTER_JOB_NOW", NOW)
    git(made, head=HEAD)
    return made


def git(pond, **told):
    pond.state.write_text(json.dumps(told), encoding="utf-8")


def becomes(pond, **told):
    """A command that changes, as it runs, what git will answer."""
    return ["/bin/sh", "-c", "printf '%%s' '%s' > '%s'" % (json.dumps(told), pond.state)]


def passed(pond):
    return pond.scene.run("passed", "--as", "pond")


NONE = (1, "", "job passed: no whole suite is known to have passed at any commit of pond\n")


def test_a_suite_that_passes_on_a_clean_commit_is_kept_as_a_pass_at_it(pond):
    code, _, err = pond.turn("--suite", "--", "/usr/bin/true")
    assert code == 0 and "job turn: suite: passed at %s\n" % HEAD[:12] in err, err
    assert passed(pond) == (0, "pond: the whole suite passed at %s, %s\n" % (HEAD[:12], NOW), "")


@pytest.mark.parametrize("status,files", [([" M code.py"], "1 file"), (["?? new.py", " M code.py"], "2 files")])
def test_with_files_uncommitted_the_pass_is_of_the_folder_alone(pond, status, files):
    git(pond, head=HEAD, status=status)
    code, _, err = pond.turn("--suite", "--", "/usr/bin/true")
    assert code == 0 and ("job turn: suite: passed in the folder, with %s uncommitted: this says nothing of a commit\n" % files) in err, err
    assert passed(pond) == NONE


def test_a_commit_made_while_the_suite_runs_leaves_the_line_kept_before(pond):
    pond.turn("--suite", "--", "/usr/bin/true")
    code, _, err = pond.turn("--suite", "--", *becomes(pond, head=NEXT))
    assert code == 0 and "job turn: suite: passed, but the commit changed during the run: this says nothing of a commit\n" in err, err
    assert HEAD[:12] in passed(pond)[1]


def test_a_file_left_behind_by_the_run_is_uncommitted_too(pond):
    code, _, err = pond.turn("--suite", "--", *becomes(pond, head=HEAD, status=["?? left"]))
    assert code == 0 and "with 1 file uncommitted" in err and passed(pond) == NONE


def test_where_git_cannot_say_it_is_not_known_and_the_suite_ends_as_it_did(pond):
    git(pond, none=True)
    code, _, err = pond.turn("--suite", "--", "/usr/bin/true")
    assert code == 0 and "job turn: suite: passed, but whether that is of a commit is not known: fatal: not a git repository\n" in err, err
    assert passed(pond) == NONE


def test_a_suite_that_fails_says_nothing_and_keeps_nothing(pond):
    code, _, err = pond.turn("--suite", "--", "/usr/bin/false")
    assert code == 1 and "suite:" not in err and passed(pond) == NONE


def test_without_the_flag_nothing_is_said_or_kept(pond):
    code, _, err = pond.turn("--", "/usr/bin/true")
    assert code == 0 and "suite:" not in err and passed(pond) == NONE


def test_inside_a_turn_already_it_is_kept_too(pond):
    pond.patch.setenv("LOBSTER_JOB_TURN", str(pond.turns / "default"))
    code, _, err = pond.turn("--suite", "--", "/usr/bin/true")
    assert code == 0 and "suite: passed at %s" % HEAD[:12] in err and passed(pond)[0] == 0, err


def test_a_line_that_cannot_be_written_leaves_the_suite_its_own_end(pond):
    (pond.home / ".lobster-tools").mkdir()
    (pond.home / ".lobster-tools" / "passes").write_text("in the way")
    code, _, err = pond.turn("--suite", "--", "/usr/bin/true")
    assert code == 0 and "job turn: suite: passed at %s, but that could not be kept: " % HEAD[:12] in err, err


def test_a_dry_run_keeps_nothing(pond):
    assert pond.turn("--suite", "--dry-run", "--", "/usr/bin/true")[0] == 0 and passed(pond) == NONE


def test_job_turns_git_takes_the_one_question_more_and_no_other():
    assert cleancopy.allowed(["--no-optional-locks", "status", "--porcelain", "--untracked-files=normal"])
    assert not cleancopy.allowed(["status"]) and not cleancopy.allowed(["--no-optional-locks", "status"])


# session-check end

PUSHED = "3" * 40


def kept(env, commit=HEAD, text=None):  # noqa: F811
    folder = env.home / ".lobster-tools" / "passes"
    folder.mkdir(parents=True)
    (folder / "garden-tools.json").write_text(text or json.dumps({"project": "garden-tools", "commit": commit, "time": NOW}))


def warnings_of(out):
    return [line for line in tell(out) if "whole suite" in line]


def pushed(env, later):  # noqa: F811
    env.spec["repos"][str(env.project / "garden-tools")] = dict(LEVEL, past_pass=later, upstream_short="3333333")


def test_a_commit_pushed_after_the_last_pass_is_warned_of_at_the_end(env):  # noqa: F811
    kept(env)
    pushed(env, "2\n")
    code, _out, _ = env.run("end")
    assert code == 1


@pytest.mark.parametrize("later", ["0\n", None])
def test_nothing_is_said_of_what_passed_or_of_a_repository_that_lacks_the_commit(env, later):  # noqa: F811
    kept(env)
    pushed(env, later)
    assert warnings_of(env.run("end")[1]) == []
    assert any("--count" in call["args"] for call in env.calls()), "the pushed commit was not asked about"


def test_a_project_that_never_had_a_pass_is_told_nothing_and_at_the_start_nothing_is(env):  # noqa: F811
    pushed(env, "2\n")
    assert warnings_of(env.run("end")[1]) == []
    kept(env)
    assert warnings_of(env.run("start")[1]) == [] and warnings_of(env.run("end")[1])


def test_a_line_that_cannot_be_read_is_said_to_be_not_known(env):  # noqa: F811
    kept(env, text="{broken")
    pushed(env, "2\n")
    assert "whether what is pushed passed its whole suite cannot be told" in env.run("end")[1]
