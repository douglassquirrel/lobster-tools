"""session-check start and a diary move-history made shorter (Request 92; "Settled" 101): the lines it
moved since the last handover count, once they are checked against the history file. On the invented
project of test_session_check, whose handovers are dated 2026-10-10T09:00:00Z."""
# ruff: noqa: F811  (every test takes the fixture env by the name it is imported under)
import pytest
from test_session_check import env, facts, tell  # noqa: F401  (env: fixture)

AFTER = "2026-10-10T09:30:00Z"
MOVED = [b"### %d March 2026\n" % day for day in range(1, 21)]
TELL_HIM = " Tell the person before writing anything in it."


def shorten(env, when=AFTER, kept=10, path="old/D.md", held=None):
    """The diary as move-history leaves it: KEPT lines, the line left behind and a blank one."""
    from lobstertools import history
    target = env.project / path
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(b"".join(MOVED) if held is None else held)
    (env.project / "DIARY.md").write_bytes(
        b"## Log\n" + history.note(when, MOVED, 1, path, [], {}) + b"\n" + b"line\n" * (kept - 1))


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_lines_moved_since_the_handover_and_still_held_are_no_loss(env):
    env.handover("DIARY.md is 30 lines.\n")
    shorten(env)
    _, out, _ = env.run("start")
    assert tell(out) == []
    assert ("DIARY.md: 12 lines; the last handover gave 30; move-history moved 20 since then to "
            "old/D.md, and they are all there") in facts(out)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_line_lost_beside_the_move_is_still_told(env):
    env.handover("DIARY.md is 31 lines.\n")
    shorten(env)
    code, out, _ = env.run("start")
    assert code == 1
    assert tell(out)[0] == ("DIARY.md is shorter than the last handover said: 12 lines now, 31 then, "
                            "even with the 20 move-history moved since then to old/D.md." + TELL_HIM)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("held", [b"", b"".join(MOVED[:-1]), b"".join(MOVED).replace(b"7", b"8")])
def test_a_history_that_no_longer_holds_them_is_told_first(env, held):
    env.handover("DIARY.md is 30 lines.\n")
    shorten(env, held=held)
    code, out, _ = env.run("start")
    assert code == 1
    assert tell(out)[0] == ("DIARY.md is shorter than the last handover said: 12 lines now, 30 then, "
                            "and old/D.md no longer holds the 20 lines move-history moved there."
                            + TELL_HIM)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_missing_history_and_one_outside_the_project_hold_nothing(env):
    env.handover("DIARY.md is 30 lines.\n")
    shorten(env)
    (env.project / "old" / "D.md").rename(env.project / "old" / "E.md")
    assert "and old/D.md no longer holds the 20 lines" in tell(env.run("start")[1])[0]
    shorten(env, path="../D.md")
    assert "and ../D.md no longer holds the 20 lines" in tell(env.run("start")[1])[0]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_lines_moved_before_the_handover_do_not_hide_a_loss(env):
    env.handover("DIARY.md is 30 lines.\n")
    shorten(env, when="2026-10-10T08:59:59Z")
    _, out, _ = env.run("start")
    assert tell(out)[0] == ("DIARY.md is shorter than the last handover said: 12 lines now, 30 then."
                            + TELL_HIM)
