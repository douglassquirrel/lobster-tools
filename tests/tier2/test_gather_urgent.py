"""wait --gather and the urgent mark (Request 21; PLAN.md "`wait --gather` and `--urgent`"). Time is turned by hand
(fake_time), and mail is sent at a given minute of the wait."""
import json
import os
import subprocess
import sys
import time

import pytest
from job_helpers import COMMAND

from lobstertools import message

WAITING = pytest.mark.xfail(strict=True, reason="waiting for the code")


@pytest.fixture
def pond(run, root, two, fake_time):
    """Box b, waited on by `wait`; `send` puts a message from a in it, `at` does that at a minute of the wait."""
    class Pond:
        minute = property(lambda self: fake_time["t"] / 60)

        def send(self, subject, *flags, sender="a"):
            code, _, err = run("send", "--root", str(root), "--as", sender, "--to", "b", "--subject", subject, *flags,
                               "-", stdin="text\n")
            assert code == 0, err

        def at(self, minute, *send, **more):
            fake_time["at"][minute] = lambda: self.send(*send, **more)

        def wait(self, *flags):
            return run("wait", "--root", str(root), "--as", "b", "--session", "mac", "--every", "60", *flags)

    return Pond()


def subjects(out):
    return [text.split("Z  ", 1)[1] for text in out.splitlines() if text.startswith("2026-10-10-")]


# --gather

def test_a_gathering_returns_once_with_all_that_came_in_its_time(pond):
    pond.at(5, "First"), pond.at(8, "Second"), pond.at(15.5, "Too late")
    code, out, err = pond.wait("--gather", "10m")
    assert (code, err) == (0, "")
    assert subjects(out) == ["First", "Second"] and pond.minute == 15
    assert "Mail has arrived for b" in out


def test_without_gather_the_first_message_ends_the_wait(pond):
    pond.at(5, "First"), pond.at(8, "Second")
    assert subjects(pond.wait()[1]) == ["First"] and pond.minute == 5


def test_mail_already_there_is_gathered_from_the_first_look(pond):
    pond.send("Early")
    pond.at(3, "Second")
    assert subjects(pond.wait("--gather", "10m")[1]) == ["Early", "Second"] and pond.minute == 10


def test_an_urgent_message_ends_the_gathering_at_once_with_what_is_there(pond):
    pond.at(5, "First"), pond.at(8, "Second", "--urgent")
    assert subjects(pond.wait("--gather", "10m")[1]) == ["First", "URGENT: Second"] and pond.minute == 8


def test_an_urgent_message_that_comes_first_is_returned_at_once(pond):
    pond.at(5, "First", "--urgent")
    assert subjects(pond.wait("--gather", "10m")[1]) == ["URGENT: First"] and pond.minute == 5


def test_with_from_another_senders_mail_neither_starts_nor_ends_a_gathering(pond, run, root):
    assert run("init", "c", "--root", str(root))[0] == 0
    pond.at(2, "Not counted", "--urgent", sender="c")
    pond.at(5, "First")
    pond.at(6, "Nor this", "--urgent", sender="c")
    code, out, _ = pond.wait("--gather", "10m", "--from", "a")
    assert code == 0 and subjects(out) == ["First"] and pond.minute == 15


def test_the_timeout_stays_the_longest_the_wait_lasts_and_gathered_mail_is_not_lost(pond):
    pond.at(5, "First")
    code, out, err = pond.wait("--gather", "10m", "--timeout", "600")
    assert (code, err) == (0, "") and subjects(out) == ["First"] and pond.minute == 10


def test_gathering_with_no_mail_times_out_as_before(pond):
    code, _, err = pond.wait("--gather", "10m", "--timeout", "600")
    assert code == 5 and "No new mail for b after 600 seconds; run wait again" in err


def test_a_pace_changed_while_gathering_returns_the_mail_at_once(pond, run, root, fake_time):
    pond.at(5, "First")
    fake_time["at"][7] = lambda: run("pace", "eager", "--root", str(root), "--as", "b")
    code, out, _ = pond.wait("--gather", "10m")
    assert code == 0 and subjects(out) == ["First"] and pond.minute == 7


def test_mail_claimed_elsewhere_while_gathering_starts_the_time_anew_at_the_next(pond, run, root, fake_time):
    pond.at(5, "First")
    fake_time["at"][7] = lambda: run("ack", "--root", str(root), "--as", "b")
    pond.at(9, "Second")
    assert subjects(pond.wait("--gather", "10m")[1]) == ["Second"] and pond.minute == 19


@pytest.mark.parametrize("text", ["10x", "", "-5m", "0m", "10"])
def test_a_wrong_time_is_refused_before_the_wait_begins(pond, root, text):
    code, out, err = pond.wait("--gather=" + text)
    assert (code, out) == (2, "")
    assert "argument --gather: %r is not a length of time: give a number above 0 and s, m or h" % text in err
    assert not (root / "b" / "duty").exists()


# --urgent

def only(folder):
    (path,) = folder.iterdir()
    return path.read_bytes()


def test_urgent_is_a_header_and_nothing_else_of_the_message_changes(run, root, two):
    argv = ("send", "--root", str(root), "--as", "a", "--to", "b", "--subject", "Stuck")
    assert "Urgent: yes" in run(*argv, "--urgent", "--dry-run", str(two))[1]
    assert run(*argv, "--urgent", str(two))[0] == 0
    marked = only(root / "b" / "new")
    assert b"\nSubject: Stuck\nId: 2026-10-10-0900-a-stuck\nUrgent: yes\nBody-SHA-256: " in marked
    assert message.parse(marked).body == two.read_bytes()
    assert only(root / "a" / "sent") == marked


def test_a_message_with_no_mark_has_no_such_header(run, root, two):
    assert run("send", "--root", str(root), "--as", "a", "--to", "b", "--subject", "Calm", str(two))[0] == 0
    assert b"Urgent" not in only(root / "b" / "new").partition(b"\n\n")[0]


def test_reply_and_handover_take_the_mark_too(run, root, two, pond):
    pond.send("Ask")
    assert run("reply", "--root", str(root), "--as", "b", "--urgent", "2026-10-10-0900-a-ask", str(two))[0] == 0
    assert message.parse(only(root / "a" / "new")).headers["Urgent"] == "yes"
    assert run("handover", "--root", str(root), "--as", "a", "--urgent", "--diary", str(two), str(two))[0] == 0
    marked = [message.parse(p.read_bytes()).headers for p in (root / "a" / "new").iterdir()]
    assert [(h["Urgent"], "Diary-Lines" in h) for h in marked if h["From"] == "a"] == [("yes", True)]


@pytest.mark.parametrize("verb", [("start",), ("checkin", "--session", "mac"), ("wait", "--session", "mac"),
                                  ("check",), ("list", "--new"), ("watch",)])
def test_every_listing_shows_an_urgent_message_as_such_and_no_other(run, root, pond, verb):
    pond.send("Calm"), pond.send("Stuck", "--urgent")
    out = run(*verb, "--root", str(root), "--as", "b")[1]
    assert "  2026-10-10T09:00:00Z  URGENT: Stuck\n" in out and "  2026-10-10T09:00:00Z  Calm\n" in out


def test_the_json_of_a_listing_says_urgent_true_or_false(run, root, pond):
    pond.send("Calm"), pond.send("Stuck", "--urgent")
    (root / "b" / "new" / "note.md").write_text("dropped by hand\n")
    found = json.loads(run("check", "--json", "--root", str(root), "--as", "b")[1])
    assert {entry["subject"]: entry["urgent"] for entry in found} == {"Calm": False, "Stuck": True, "note.md": False}


def test_a_mark_that_is_not_yes_is_not_urgent(run, root, pond):
    pond.send("Calm", "--urgent")
    (path,) = (root / "b" / "new").iterdir()
    path.write_bytes(path.read_bytes().replace(b"Urgent: yes", b"Urgent: no"))
    assert "URGENT" not in run("check", "--root", str(root), "--as", "b")[1]


def test_a_thread_shows_an_urgent_message_as_such(run, root, pond):
    pond.send("Stuck", "--urgent")
    flags = ("--root", str(root), "--as", "b", "2026-10-10-0900-a-stuck")
    assert "new/   2026-10-10-0900-a-stuck  a  2026-10-10T09:00:00Z  URGENT: Stuck\n" in run("thread", *flags)[1]
    assert [entry["urgent"] for entry in json.loads(run("thread", "--json", *flags)[1])] == [True]


# What start says of both

@pytest.mark.parametrize("pace, gather", [("normal", True), ("eager", False), ("relaxed", False)])
def test_start_says_when_to_gather_and_when_to_mark_urgent(run, root, two, pace, gather):
    assert run("pace", pace, "--root", str(root), "--as", "b")[0] == 0
    out = run("start", "--root", str(root), "--as", "b")[1]
    assert ("add --gather 10m to wait" in out) is gather
    assert "--urgent only when somebody stands idle until it is read" in out


# A watch that gathers says so in the duty record

@pytest.fixture
def duty(run, root, fake_time):
    """`duty status --json` for b, asked at a minute of the wait: seen[minute] is its gathering_until, or None."""
    seen = {}

    def ask():
        state = json.loads(run("duty", "status", "--json", "--root", str(root), "--as", "b")[1])
        return state.get("gathering_until")

    def at(minute):
        fake_time["at"][minute] = lambda: seen.__setitem__(minute, ask())

    at.seen, at.ask = seen, ask
    return at


@WAITING
def test_while_it_gathers_the_duty_says_until_when_and_neither_before_nor_after(pond, duty):
    pond.at(5, "First"), duty(4), duty(6), duty(14)
    assert pond.wait("--gather", "10m")[0] == 0
    assert duty.seen == {4: None, 6: "2026-10-10T09:15:00Z", 14: "2026-10-10T09:15:00Z"} and duty.ask() is None


@WAITING
def test_the_time_said_is_the_timeouts_when_that_comes_first(pond, duty):
    pond.at(5, "First"), duty(6)
    pond.wait("--gather", "10m", "--timeout", "600")
    assert duty.seen == {6: "2026-10-10T09:10:00Z"}


@WAITING
def test_the_sign_goes_when_the_mail_is_claimed_elsewhere_and_comes_back_with_the_next(pond, run, root, duty, fake_time):
    pond.at(5, "First"), duty(6), duty(8), duty(10)
    fake_time["at"][7] = lambda: run("ack", "--root", str(root), "--as", "b")
    pond.at(9, "Second")
    pond.wait("--gather", "10m")
    assert duty.seen == {6: "2026-10-10T09:15:00Z", 8: None, 10: "2026-10-10T09:19:00Z"}


@WAITING
def test_the_status_of_one_and_of_all_shows_it_in_words(pond, run, root, fake_time):
    said = []
    pond.at(5, "First")
    fake_time["at"][6] = lambda: said.extend(
        run("duty", "status", *which, "--root", str(root))[1] for which in (("--as", "b"), ("--all",)))
    pond.wait("--gather", "10m")
    assert said[0].endswith(" minutes ago); gathering mail until 2026-10-10T09:15:00Z\n")
    assert " minutes ago); gathering mail until 2026-10-10T09:15:00Z  new 1  open 0" in said[1]


def test_a_watch_that_does_not_gather_leaves_no_sign(pond, root):
    pond.at(5, "First")
    pond.wait()
    assert not (root / "b" / "duty" / "gathering").exists()


def test_a_sign_that_cannot_be_written_does_not_stop_the_gathering(pond, root, fake_time):
    pond.at(5, "First"), pond.at(8, "Second")
    fake_time["at"][2] = lambda: (root / "b" / "duty" / "gathering").mkdir()
    code, out, err = pond.wait("--gather", "10m")
    assert (code, err) == (0, "") and subjects(out) == ["First", "Second"]


@WAITING
def test_the_sign_of_a_watch_that_was_killed_is_gone(run, root, two):       # on the real clock
    def sign():
        state = json.loads(run("duty", "status", "--json", "--root", str(root), "--as", "b")[1])
        return state and state.get("gathering_until")

    assert run("send", "--root", str(root), "--as", "a", "--to", "b", "--subject", "First", str(two))[0] == 0
    program = os.path.join(os.path.dirname(COMMAND), "lobster-mail")
    watch = subprocess.Popen([sys.executable, program, "wait", "--root", str(root), "--as", "b", "--session", "mac",
                              "--every", "0.05", "--gather", "1h"], stdout=subprocess.DEVNULL)
    try:
        limit = time.monotonic() + 20
        while not (root / "b" / "duty" / "heartbeat").exists() or sign() is None:
            assert time.monotonic() < limit and watch.poll() is None, "the sign never came"
            time.sleep(0.01)
    finally:
        watch.kill()
        watch.wait()
    assert sign() is None
