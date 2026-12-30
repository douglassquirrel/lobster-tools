"""session-check: one surprise does not lose the report, news is recorded only once shown, a worktree's history is not
"0 bytes", and both forms of the pytest import are a mark's (gardener's Request 145, piece four)."""
import builtins

import pytest
from test_session_check import env, facts, gitstub_is_never_written_over, tell  # noqa: F401  (the fixtures)
from test_session_check_claws import yard  # noqa: F401

from lobstertools import check, marks, order

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")


def test_a_part_that_fails_is_told_and_the_others_go_on(env, monkeypatch):  # noqa: F811
    def broken(*_):
        raise PermissionError(13, "Permission denied", "DIARY.md")

    monkeypatch.setattr(check.Check, "diary", broken)
    code, out, err = env.run("start")
    assert code == 1 and err == "" and any("cannot look at the diary: " in line for line in tell(out))
    assert any(line.startswith("disk:") for line in facts(out))


def test_the_news_of_a_claw_is_recorded_only_once_it_has_been_printed(yard, monkeypatch):  # noqa: F811
    yard.claw("a-tools", "a-tools", "News.\n", 1_000_000)
    real = builtins.print

    def closed(*words, **how):
        if words and "News." in str(words[0]):
            raise BrokenPipeError()
        real(*words, **how)

    monkeypatch.setattr(builtins, "print", closed)
    with pytest.raises(BrokenPipeError):
        yard.start()
    assert not (yard.project / "claws-seen" / "a-tools.md").exists()


def test_the_history_of_a_worktree_is_not_said_to_be_nothing(env):  # noqa: F811
    inner = env.project / "garden-tools"
    (inner / ".git").rmdir()
    (inner / ".git").write_text("gitdir: /invented\n")
    _, out, _ = env.run("start")
    said = "git, garden-tools-code/garden-tools: a worktree, its history counted in the repository it belongs to"
    assert said in facts(out) and not any("garden-tools/garden-tools: history" in line for line in facts(out))


def test_the_marks_own_import_line_is_no_change_to_a_test():
    assert order.marks_only([marks.IMPORT, "import pytest", ""])
