"""session-check end's part on the order of tests and code (Request 60; PLAN.md "`session-check
end` lists code committed before its tests"; "Settled" 93), through check.main on an invented
project, with the stub git of test_session_check answering `git log` from an invented history. No
real git, no network; nothing is written."""
# ruff: noqa: F811  (every test takes the fixture env by the name it is imported under)
import json
import os
import pathlib
import shutil
import subprocess
import sys

import pytest
from test_session_check import STAMP, branch, env, facts, tell, tree  # noqa: F401  (env: fixture)

from lobstertools import check

COMMAND = pathlib.Path(__file__).resolve().parents[2] / "session-check"
FORMAT = "--format=%x01%H%x01%P%x01%s"
SINCE_HANDOVER = "since the last handover (%s)" % STAMP
NOT_TOLD = "(session-check end --since REF looks from REF)"


def entry(sha, subject, files, parents=None, patch=True):
    """One commit as git log prints it with the part's arguments. FILES: (path, mode, removed,
    added) for each file; PARENTS: hashes, one by default; PATCH: False for the history before
    the run, which is read without one."""
    parents = ["0" * 40] if parents is None else parents
    text = "\x01%s\x01%s\x01%s\n\n" % (sha * 40, " ".join(p * 40 for p in parents), subject)
    text += "".join(":%s %s 1111111 2222222 M\t%s\n" % (mode, mode, path)
                    for path, mode, _, _ in files)
    if not patch:
        return text
    text += "\n"
    for path, _, removed, added in files:
        text += ("diff --git a/%s b/%s\nindex 1111111..2222222 100644\n--- a/%s\n+++ b/%s\n"
                 "@@ -1,%d +1,%d @@\n" % (path, path, path, path, len(removed), len(added)))
        text += "".join("-%s\n" % line for line in removed)
        text += "".join("+%s\n" % line for line in added)
    return text


MARK = '@pytest.mark.xfail(strict=True, reason="waiting for the code")'
TESTS = ("tests/tier1/test_kiln.py", "100644", [], [MARK, "def test_kiln():", "    assert hot()"])
TAKE_OFF = ("tests/tier1/test_kiln.py", "100644", [MARK], [])
CODE = ("garden/kiln.py", "100644", [], ["def hot():", "    return True"])
NEW_TEST = ("tests/tier1/test_wheel.py", "100644", [], ["def test_wheel():", "    pass"])


def history(env, text, repo=None, key="history"):
    env.spec["repos"][str(repo or env.project / "garden-tools")][key] = text


def order_calls(env):
    return [c["args"] for c in env.calls() if c["args"][2] == "log" and FORMAT in c["args"]]


# In order, and out of order

def test_code_after_its_tests_is_counted_in_order_and_nothing_is_told(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("a", "Tests: the kiln (waiting for the code)", [TESTS])
            + entry("b", "The kiln", [CODE, TAKE_OFF], parents=["a"]))
    code, out, _ = env.run("end")
    assert code == 0 and tell(out) == []
    assert ("git, garden-tools-code/garden-tools: 1 code commit in order " + SINCE_HANDOVER) \
        in facts(out)


def test_code_with_its_test_in_one_commit_is_told_but_the_exit_code_is_unchanged(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("a", "Tests: the kiln", [TESTS])
            + entry("b", "The kiln and the wheel", [CODE, TAKE_OFF, NEW_TEST], parents=["a"])
            + entry("c", "The kiln again", [CODE], parents=["b"]))
    code, out, _ = env.run("end")
    assert code == 0
    assert "-- To tell the person you work for (2):" in out.splitlines()
    assert tell(out) == [
        ("git, garden-tools-code/garden-tools: code committed before its tests (tests added in "
         "the same commit): bbbbbbb The kiln and the wheel"),
        ("git, garden-tools-code/garden-tools: code committed before its tests (no test commit "
         "before it): ccccccc The kiln again")]
    assert ("git, garden-tools-code/garden-tools: 0 code commits in order " + SINCE_HANDOVER) \
        in facts(out)


def test_with_something_else_to_tell_the_exit_code_is_what_that_makes_it(env):
    env.spec["repos"][str(env.project / "garden-tools")]["status"] = branch(paths=["x"])
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("b", "The kiln", [CODE]))
    code, out, _ = env.run("end")
    assert code == 1
    assert tell(out) == [
        "git, garden-tools-code/garden-tools: 1 file uncommitted",
        ("git, garden-tools-code/garden-tools: code committed before its tests (no test commit "
         "before it): bbbbbbb The kiln")]


def test_commits_that_change_neither_code_nor_tests_are_not_counted(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("a", "README only", [("README.md", "100644", [], ["x"])])
            + entry("b", "PLAN only", [("PLAN.md", "100644", ["y"], [])], parents=["a"]))
    code, out, _ = env.run("end")
    assert code == 0 and tell(out) == []
    assert ("git, garden-tools-code/garden-tools: no code commits " + SINCE_HANDOVER) in facts(out)


# Where it looks, and from when

def test_the_log_is_read_in_the_checkout_from_the_second_after_the_last_handover(env):
    """Not from the handover's own second: git log --since keeps a commit made in it, and the
    last session's last commits can share that second (seen with real git, 10 December 2026)."""
    env.handover("DIARY.md is 10 lines.\n")
    code, out, _ = env.run("end")
    assert code == 0
    assert order_calls(env) == [[
        "-C", str(env.project / "garden-tools"), "log", "--since=2026-10-10T09:00:01Z",
        "--reverse", FORMAT,
        "--raw", "-p", "--no-renames", "--no-color", "--no-ext-diff", "-U0", "--"]]
    assert facts(out)[-2:] == [
        "git, garden-tools-code/garden-tools: no code commits " + SINCE_HANDOVER,
        "for the handover: DIARY.md is 10 lines (lobster-mail handover --diary DIARY.md records it)"]


def test_a_project_whose_own_folder_is_its_repository_is_looked_at_there(env):
    shutil.rmtree(str(env.project / "garden-tools"))
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("b", "The kiln", [CODE]), repo=env.project)
    code, out, _ = env.run("end")
    assert code == 0
    assert [c[1] for c in order_calls(env)] == [str(env.project), str(env.project)]
    assert tell(out) == [("git, garden-tools-code: code committed before its tests (no test commit "
                          "before it): bbbbbbb The kiln")]


def test_code_first_in_the_run_looks_back_for_a_test_commit_before_the_run(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("b", "The kiln", [CODE, TAKE_OFF], parents=["a"]))
    history(env, entry("r", "README", [("README.md", "100644", [], [])], patch=False)
            + entry("a", "Tests: the kiln", [TESTS], patch=False), key="earlier")
    code, out, _ = env.run("end")
    assert code == 0 and tell(out) == []
    assert order_calls(env)[1][2:] == ["log", FORMAT, "--raw", "--no-renames", "--no-color", "-n",
                                       "200", "b" * 40 + "^", "--"]


def test_code_first_in_the_run_after_code_before_it_has_no_test_commit_before_it(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("b", "The kiln", [CODE], parents=["a"]))
    history(env, entry("a", "The wheel", [CODE], patch=False)
            + entry("9", "Tests: the wheel", [TESTS], patch=False), key="earlier")
    _, out, _ = env.run("end")
    assert tell(out) == [("git, garden-tools-code/garden-tools: code committed before its tests "
                          "(no test commit before it): bbbbbbb The kiln")]


def test_a_first_commit_with_no_parent_is_judged_without_looking_back(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("b", "The kiln", [CODE], parents=[]))
    _, out, _ = env.run("end")
    assert len(order_calls(env)) == 1
    assert tell(out) == [("git, garden-tools-code/garden-tools: code committed before its tests "
                          "(no test commit before it): bbbbbbb The kiln")]


def test_tests_first_in_the_run_need_no_look_back(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("a", "Tests: the kiln", [TESTS], parents=["9"])
            + entry("b", "The kiln", [CODE, TAKE_OFF], parents=["a"]))
    env.run("end")
    assert len(order_calls(env)) == 1


def test_with_no_handover_where_the_session_began_cannot_be_told_and_since_is_named(env):
    history(env, entry("b", "The kiln", [CODE]))
    code, out, _ = env.run("end")
    assert code == 0 and tell(out) == []
    assert ("the order of tests and code cannot be told: no handover in the mailbox to start "
            "from " + NOT_TOLD) in facts(out)
    assert order_calls(env) == []


def test_since_reads_from_the_commit_given_and_looks_back_from_it(env):
    history(env, entry("b", "The kiln", [CODE], parents=["a"]))
    history(env, entry("a", "Tests: the kiln", [TESTS], patch=False), key="earlier")
    code, out, _ = env.run("end", "--since", "v1.0")
    calls = order_calls(env)
    assert calls[0][3:5] == ["v1.0..HEAD", "--reverse"]
    assert calls[1][-2:] == ["v1.0", "--"]
    assert code == 0
    assert "git, garden-tools-code/garden-tools: 1 code commit in order since v1.0" in facts(out)


def test_since_that_is_not_a_commit_is_told_and_the_rest_is_printed(env):
    env.spec["repos"][str(env.project / "garden-tools")]["history_fails"] = True
    code, out, _ = env.run("end", "--since", "nothere")
    assert code == 0
    assert tell(out) == [("git, garden-tools-code/garden-tools: the order of tests and code cannot "
                          "be told: git log failed: fatal: bad revision 'nothere..HEAD'")]
    assert facts(out)[-1].startswith("for the handover: DIARY.md is 10 lines")


def test_a_look_back_that_fails_is_told(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("b", "The kiln", [CODE], parents=["a"]))
    env.spec["repos"][str(env.project / "garden-tools")]["earlier_fails"] = True
    code, out, _ = env.run("end")
    assert code == 0
    assert tell(out) == [("git, garden-tools-code/garden-tools: the order of tests and code cannot "
                          "be told: git log failed: fatal: bad revision 'nothere..HEAD'")]


def test_a_log_that_gives_no_answer_is_told(env, monkeypatch):
    real = check.run_git

    def silent_log(repo, args):
        if args[0] == "log" and FORMAT in args:
            raise check.GitSilent()
        return real(repo, args)

    monkeypatch.setattr(check, "run_git", silent_log)
    env.handover("DIARY.md is 10 lines.\n")
    code, out, _ = env.run("end")
    assert code == 0
    assert tell(out) == [("git, garden-tools-code/garden-tools: the order of tests and code cannot "
                          "be told: git log gave no answer in 60 seconds")]


# Only at the end, only in a tools project. These two pin what must not happen, and passed before
# the part was written: they are not marked as waiting.

@pytest.mark.parametrize("conf", ["KIND=non-code\nSELF=garden-tools\n", "SELF=garden-tools\n",
                                  "KIND=conductor\nSELF=garden-tools\n"])
def test_a_project_that_is_not_a_tools_project_has_no_such_part(env, conf):
    (env.project / "lobster.conf").write_text(conf, encoding="utf-8")
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("b", "The kiln", [CODE]))
    code, out, _ = env.run("end")
    assert order_calls(env) == []
    assert not any("code commit" in line or "order of tests" in line for line in out.splitlines())
    assert code == 0


def test_since_in_a_project_that_is_not_a_tools_project_says_nothing_is_looked_at(env):
    (env.project / "lobster.conf").write_text("KIND=non-code\nSELF=garden-tools\n",
                                              encoding="utf-8")
    code, out, _ = env.run("end", "--since", "v1.0")
    assert code == 0 and order_calls(env) == []
    assert ("--since: lobster.conf does not say KIND=code, so the order of tests and code is not "
            "looked at") in facts(out)


def test_the_start_has_no_such_part(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("b", "The kiln", [CODE]))
    _, out, _ = env.run("start")
    assert order_calls(env) == []
    assert not any("code commit" in line for line in out.splitlines())


def test_since_is_refused_at_the_start(env, capsys):
    with pytest.raises(SystemExit) as exit_:
        check.main(["start", "--session", "mac", "--root", str(env.root), "--project",
                    str(env.project), "--since", "v1.0"])
    assert exit_.value.code == 2
    assert "--since is for session-check end only" in capsys.readouterr().err


@pytest.mark.parametrize("ref", ["-p", "--output=/tmp/x", ""])
def test_a_since_that_begins_with_a_dash_or_is_empty_is_refused(env, ref, capsys):
    with pytest.raises(SystemExit) as exit_:
        check.main(["end", "--session", "mac", "--root", str(env.root), "--project",
                    str(env.project), "--since=" + ref])
    assert exit_.value.code == 2
    assert "--since takes a commit" in capsys.readouterr().err
    assert order_calls(env) == []


def test_the_part_reads_only_and_writes_nothing(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("b", "The kiln", [CODE], parents=["a"]))
    history(env, entry("a", "Tests: the kiln", [TESTS], patch=False), key="earlier")
    before = (tree(env.project), tree(env.root))
    env.run("end")
    env.run("end", "--since", "v1.0")
    assert (tree(env.project), tree(env.root)) == before
    assert len(order_calls(env)) == 4           # each run read the run and looked back
    assert {c["args"][2] for c in env.calls()} <= {"status", "remote", "log", "check-ignore",
                                                   "stash"}


def test_help_names_since(capsys):
    with pytest.raises(SystemExit):
        check.main(["--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "--since REF" in out and "code committed before its tests" in out


def test_the_command_run_as_a_program_lists_a_commit_out_of_order(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("b", "The kiln", [CODE], parents=[]))
    (env.tmp / "git-spec.json").write_text(json.dumps(env.spec), encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(COMMAND), "end", "--session", "mac", "--root", str(env.root),
         "--project", str(env.project)], check=False, capture_output=True, text=True,
        env=dict(os.environ), timeout=60)
    assert (done.returncode, done.stderr) == (0, "")
    assert ("git, garden-tools-code/garden-tools: code committed before its tests (no test commit "
            "before it): bbbbbbb The kiln") in done.stdout


# Written after the code (10 December 2026): three paths the first tests left out. The first is
# characterised (each seen to fail against code broken on purpose); the other two change the line.

def test_without_git_the_order_is_not_looked_at_and_git_missing_is_said_once(env, monkeypatch):
    empty = env.tmp / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    env.handover("DIARY.md is 10 lines.\n")
    code, out, _ = env.run("end")
    assert code == 3
    assert tell(out) == ["git was not found on PATH, so nothing about commits can be told"]
    assert not any("code commit" in line or "order of tests" in line for line in out.splitlines())


def test_with_no_mail_root_where_the_session_began_cannot_be_told(env, capsys):
    (env.tmp / "git-spec.json").write_text(json.dumps(env.spec), encoding="utf-8")
    code = check.main(["end", "--session", "mac", "--project", str(env.project)])
    assert code == 3
    assert ("the order of tests and code cannot be told: the mailbox garden-tools could not be "
            "read " + NOT_TOLD) in facts(capsys.readouterr().out)


def test_with_a_mailbox_that_is_not_there_where_the_session_began_cannot_be_told(env):
    code, out, _ = env.run("end", "--as", "nosuch")
    assert code == 3
    assert ("the order of tests and code cannot be told: the mailbox nosuch could not be read "
            + NOT_TOLD) in facts(out)


def test_a_project_folder_that_is_not_a_repository_with_no_checkout_is_not_looked_at(env):
    """Written after the code, and seen to fail against it broken on purpose."""
    shutil.rmtree(str(env.project / "garden-tools"))
    shutil.rmtree(str(env.project / ".git"))
    env.handover("DIARY.md is 10 lines.\n")
    code, out, _ = env.run("end")
    assert code == 3
    assert order_calls(env) == []
    assert not any("code commit" in line or "order of tests" in line for line in out.splitlines())


# Request 62 ("Settled" 94): a code commit that only takes off marks put on by earlier tests-only
# commits is in order, however many code commits lie between.

def waiting_tests(name):
    return ("tests/tier1/test_%s.py" % name, "100644", [],
            [MARK, "def test_%s():" % name, "    assert %s()" % name])


def off(name):
    return ("tests/tier1/test_%s.py" % name, "100644", [MARK], [])


def code(name):
    return ("garden/%s.py" % name, "100644", [], ["def %s():" % name, "    return True"])


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_three_test_commits_then_four_code_commits_taking_their_marks_off_are_all_in_order(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("1", "Tests: kiln and glaze (waiting for the code)",
                       [waiting_tests("kiln"), waiting_tests("glaze")])
            + entry("2", "Tests: the wheel (waiting for the code)", [waiting_tests("wheel")],
                    parents=["1"])
            + entry("3", "Tests: the clay (waiting for the code)", [waiting_tests("clay")],
                    parents=["2"])
            + entry("a", "The kiln", [code("kiln"), off("kiln")], parents=["3"])
            + entry("b", "The glaze", [code("glaze"), off("glaze")], parents=["a"])
            + entry("c", "The wheel", [code("wheel"), off("wheel")], parents=["b"])
            + entry("d", "The clay", [code("clay"), off("clay")], parents=["c"]))
    code_, out, _ = env.run("end")
    assert code_ == 0 and tell(out) == []
    assert ("git, garden-tools-code/garden-tools: 4 code commits in order " + SINCE_HANDOVER) \
        in facts(out)
    assert len(order_calls(env)) == 1


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_marks_put_on_before_the_handover_and_taken_off_after_it_are_in_order(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("a", "The kiln", [code("kiln"), off("kiln")], parents=["1"])
            + entry("b", "The wheel", [code("wheel"), off("wheel")], parents=["a"]))
    put_on = entry("1", "Tests: kiln and wheel", [waiting_tests("kiln"), waiting_tests("wheel")],
                   parents=["0"], patch=False)
    history(env, put_on, key="earlier")
    history(env, entry("1", "Tests: kiln and wheel", [waiting_tests("kiln"), waiting_tests("wheel")],
                       parents=["0"]), key="earlier_lines")
    code_, out, _ = env.run("end")
    assert code_ == 0 and tell(out) == []
    assert ("git, garden-tools-code/garden-tools: 2 code commits in order " + SINCE_HANDOVER) \
        in facts(out)
    calls = order_calls(env)
    assert len(calls) == 3
    assert calls[2][2:] == ["log", FORMAT, "--raw", "-p", "--no-renames", "--no-color",
                            "--no-ext-diff", "-U0", "-n", "200", "a" * 40 + "^", "--"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_since_looks_for_marks_before_the_commit_given(env):
    history(env, entry("a", "The kiln", [code("kiln")], parents=["1"])
            + entry("b", "The wheel", [code("wheel"), off("wheel")], parents=["a"]))
    history(env, entry("1", "Tests: the wheel", [waiting_tests("wheel")], patch=False), key="earlier")
    history(env, entry("1", "Tests: the wheel", [waiting_tests("wheel")]), key="earlier_lines")
    code_, out, _ = env.run("end", "--since", "v1.0")
    assert code_ == 0 and tell(out) == []
    assert order_calls(env)[2][-2:] == ["v1.0", "--"]
    assert "git, garden-tools-code/garden-tools: 2 code commits in order since v1.0" in facts(out)


# Guard: passed before the code (today's rule gives the same answer), so not marked as waiting.
def test_a_mark_that_came_in_with_code_is_still_listed(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("a", "Tests: the wheel", [waiting_tests("wheel")], parents=["0"])
            + entry("b", "The kiln, with its test", [code("kiln"), waiting_tests("kiln")],
                    parents=["a"])
            + entry("c", "The kiln's mark off", [code("kiln"), off("kiln")], parents=["b"]))
    history(env, "", key="earlier_lines")
    _, out, _ = env.run("end")
    assert tell(out) == [
        ("git, garden-tools-code/garden-tools: code committed before its tests (tests added in "
         "the same commit): bbbbbbb The kiln, with its test"),
        ("git, garden-tools-code/garden-tools: code committed before its tests (no test commit "
         "before it): ccccccc The kiln's mark off")]


# Guard: passed before the code, so not marked as waiting.
def test_code_after_code_that_takes_no_mark_off_does_not_read_the_lines_before_the_run(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("a", "Tests: the kiln", [waiting_tests("kiln")], parents=["0"])
            + entry("b", "The kiln", [code("kiln"), off("kiln")], parents=["a"])
            + entry("c", "The kiln again", [code("kiln")], parents=["b"]))
    _, out, _ = env.run("end")
    assert tell(out) == [("git, garden-tools-code/garden-tools: code committed before its tests "
                          "(no test commit before it): ccccccc The kiln again")]
    assert not any("-p" in c and "-n" in c for c in order_calls(env))
    assert len(order_calls(env)) == 1


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_look_back_for_marks_that_fails_is_told(env):
    env.handover("DIARY.md is 10 lines.\n")
    history(env, entry("a", "The kiln", [code("kiln"), off("kiln")], parents=["1"]))
    history(env, entry("1", "README", [("README.md", "100644", [], [])], patch=False),
            key="earlier")
    env.spec["repos"][str(env.project / "garden-tools")]["earlier_lines_fails"] = True
    code_, out, _ = env.run("end")
    assert code_ == 0
    assert tell(out) == [("git, garden-tools-code/garden-tools: the order of tests and code cannot "
                          "be told: git log failed: fatal: bad revision 'nothere..HEAD'")]
