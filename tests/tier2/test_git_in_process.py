"""The stand-in git says the same in the test's own process as when it is started as a program: every kind of question
that session-check and move-history ask, through check.run_git both ways."""
import json

import pytest
from git_in_process import InProcess
from test_session_check import env  # noqa: F401  (fixture)

from lobstertools import check

SPEC = {"status": "# branch.oid 1\0? caf\u00e9 \udce9.md\0", "remote": "origin\n", "log": "abc\0One: caf\u00e9\0",
        "status_of": {"A.md": "1 .M A.md\0"}, "untracked": ["B.md"], "objects": "b1 blob 9\n", "ls_files": "x\0",
        "rev_list": "b1 big.bin\n", "found": {"b1": "abc"}, "history": "h", "earlier": "e", "earlier_lines": "l",
        "ignored": ["__pycache__"], "stashes": [["stash@{0}", "2026-11-02", "WIP"]]}
FAILS = {"objects_fails": True, "history_fails": True, "stash_fails": True}
ASKED = [["status", "--porcelain=v2"], ["status", "--", ":(literal)A.md"], ["remote"], ["log", "-1"],
         ["log", "--find-object=b1"], ["log", "--format=%x01%H"], ["log", "--format=%x01%H", "-n", "9"],
         ["log", "--format=%x01%H", "-n", "9", "-p"], ["ls-files"], ["ls-files", "--", ":(literal)B.md"],
         ["ls-files", "--", ":(literal)A.md"], ["rev-list", "--objects"], ["cat-file", "--batch-check"],
         ["check-ignore", "-q", "__pycache__"], ["check-ignore", "-q", "src"], ["stash", "list"]]
REFUSED = [["cat-file", "--batch-check"], ["log", "--format=%x01%H"], ["stash", "list"], ["log", "-1"], ["count-objects"]]


@pytest.mark.git_program
def test_the_stand_in_answers_alike_in_the_tests_process_and_as_a_program(env, monkeypatch):  # noqa: F811
    env.spec = {"repos": {"/full": SPEC, "/fails": FAILS}}
    (env.tmp / "git-spec.json").write_text(json.dumps(env.spec), "utf-8")
    asked = ([("/full", args) for args in ASKED] + [("/fails", args) for args in REFUSED] + [("/none", ["status"])])
    as_program = [check.run_git(repo, args) for repo, args in asked]
    recorded = env.calls()
    monkeypatch.setattr(check, "subprocess", InProcess)
    assert [check.run_git(repo, args) for repo, args in asked] == as_program
    assert env.calls() == recorded + recorded and len(recorded) == len(asked)
    assert {code for code, _, _ in as_program} == {0, 1, 2, 128}
