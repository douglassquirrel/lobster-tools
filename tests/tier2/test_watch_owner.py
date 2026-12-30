"""Which newer watch ends an older plain `wait` (gardener's Request 145, mail mend 5, as bernstein asked on 30 December,
on Squirrel's yes): another conversation's always, the same one's only when it is a second `wait`."""
import pytest
from test_wait_take import pond  # noqa: F401  (the fixture)
from wait_helpers import fake_time  # noqa: F401

from lobstertools import mail

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")
ONE, TWO = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
ENDED = "another watch was started for b since; not watching. If this session is still on duty, start wait again"


def is_(monkeypatch, conversation):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", conversation)


def wait(pond):  # noqa: F811
    return pond.run("wait", "--session", "mac", "--every", "60")


def later(pond, monkeypatch, conversation, *verb):  # noqa: F811
    """At minute 3 CONVERSATION runs VERB, and at minute 5 a letter comes."""
    def act():
        is_(monkeypatch, conversation)
        pond.run(*verb)
        is_(monkeypatch, ONE)

    pond.at(3, act)
    pond.at(5, lambda: pond.send("Late"))


@pytest.mark.parametrize("verb", [("checkin", "--session", "mac"), ("start",)])
def test_another_conversations_watch_or_start_ends_the_older_wait(pond, monkeypatch, verb):  # noqa: F811
    is_(monkeypatch, ONE)
    later(pond, monkeypatch, TWO, *verb)
    code, out, err = wait(pond)
    assert code == 3 and ENDED in err and "Late" not in out


@pytest.mark.parametrize("verb", [("checkin", "--session", "mac"), ("start",)])
def test_the_same_conversations_checkin_or_start_leaves_its_wait_alone(pond, monkeypatch, verb):  # noqa: F811
    is_(monkeypatch, ONE)
    later(pond, monkeypatch, ONE, *verb)
    code, out, err = wait(pond)
    assert (code, err) == (0, "") and "Late" in out


def test_the_same_conversations_second_wait_ends_its_first_also_after_a_checkin(pond, monkeypatch, root):  # noqa: F811
    is_(monkeypatch, ONE)

    def a_second_wait_and_then_a_checkin():
        mail.leave_mark(mail.Mailbox(str(root), "b"), "wait")
        pond.run("checkin", "--session", "mac")

    pond.at(3, a_second_wait_and_then_a_checkin)
    pond.at(5, lambda: pond.send("Late"))
    code, _, err = wait(pond)
    assert code == 3 and ENDED in err


def test_where_it_cannot_be_told_whose_it_is_the_older_wait_ends_and_says_so(pond, monkeypatch):  # noqa: F811
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    pond.at(3, lambda: pond.run("checkin", "--session", "mac"))
    pond.at(5, lambda: pond.send("Late"))
    code, _, err = wait(pond)
    assert code == 3 and ENDED in err


def test_a_timed_runs_start_ends_nothing(pond, monkeypatch, tmp_path):  # noqa: F811
    is_(monkeypatch, ONE)

    def a_timer():
        is_(monkeypatch, TWO)
        monkeypatch.setenv("CLAUDE_CODE_HOST_SCHEDULED_RUN", "1")
        pond.run("start", "--project", str(tmp_path))
        is_(monkeypatch, ONE)

    pond.at(3, a_timer)
    pond.at(5, lambda: pond.send("Late"))
    code, out, _ = wait(pond)
    assert code == 0 and "Late" in out
