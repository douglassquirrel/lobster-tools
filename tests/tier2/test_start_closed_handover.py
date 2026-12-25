"""lobster-mail start names the last handover when it is closed already and no session has been on duty since: another start
may have closed it, whose output nobody was shown (it happened, 25 December 2026)."""
import pytest
from conftest import files_in

HID = "2026-10-10-0900-b-handover-2026-10-10-09-00z"
NONE = "-- No handover message from the previous session.\n"


@pytest.fixture
def b(run, root, two, monkeypatch):
    class Box:
        path = root / "b"

        def run(self, *argv, **more):
            return run(*argv, "--root", str(root), "--as", "b", **more)

        def at(self, time):
            """The clock from now on. A file is closed at the real time, months after the tests' usual clock."""
            monkeypatch.setenv("LOBSTER_MAIL_NOW", time)

        def session(self, text):
            """A session that takes the duty and gives it up with a handover."""
            assert self.run("duty", "take", "--session", "desk-1")[0] == 0
            assert self.run("handover", "--session", "desk-1", "-", stdin=text)[0] == 0

        def start(self):
            code, out, _ = self.run("start")
            assert code == 0
            return out

    return Box()


def named(out, name=HID):
    return [text for text in out.splitlines() if text.startswith("-- A handover was closed at ") and text.endswith(
        "Z and no session has been on duty since; read it if you have not: %s" % name)]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_second_start_names_the_handover_the_first_closed(b):
    b.session("Stopped at step 4.\n")
    first = b.start()
    assert "Stopped at step 4." in first and "-- A handover was closed" not in first
    second = b.start()
    assert "Stopped at step 4." not in second
    assert len(named(second, b.path / "done" / (HID + ".md"))) == 1
    assert second.index(NONE) < second.index("-- A handover was closed") < second.index("-- Waiting in new/")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_closed_by_hand_is_named_too_since_nothing_tells_who_closed_it(b):
    b.session("Stopped at step 4.\n")
    assert b.run("done", HID)[0] == 0
    assert len(named(b.start(), b.path / "done" / (HID + ".md"))) == 1


def test_nothing_is_said_once_a_session_is_on_duty(b):
    b.session("Stopped at step 4.\n")
    b.start()
    assert b.run("duty", "take", "--session", "desk-2")[0] == 0
    assert "-- A handover was closed" not in b.start()


def test_after_a_session_that_gave_up_the_duty_only_its_own_handover_is_shown(b):
    b.session("Stopped at step 4.\n")
    b.start()
    b.at("2100-01-01T10:00:00+00:00")       # after the first was closed, by the real clock
    b.session("Stopped at step 9.\n")
    out = b.start()
    assert "Stopped at step 9." in out and "-- A handover was closed" not in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_only_the_newest_is_named(b):
    b.session("Stopped at step 4.\n")
    b.at("2026-10-10T10:00:00+00:00")
    assert b.run("handover", "-", stdin="Stopped at step 5.\n")[0] == 0
    b.start()
    assert len(files_in(b.path / "done")) == 2
    out = b.start()
    assert out.count("-- A handover was closed") == 1
    assert "2026-10-10-1000-b-handover" in out


def test_a_mailbox_nobody_was_ever_on_duty_for_is_told_nothing(b):
    b.run("handover", "-", stdin="Stopped at step 4.\n")
    b.start()
    assert "-- A handover was closed" not in b.start()


def test_mail_from_others_closed_since_is_no_handover(b, run, root):
    b.session("Stopped at step 4.\n")
    b.at("2026-10-10T10:00:00+00:00")
    run("send", "--root", str(root), "--as", "a", "--to", "b", "--subject", "Hello", "-", stdin="x\n")
    b.run("done", "2026-10-10-1000-a-hello")
    assert "a-hello" not in b.start()


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_duty_log_that_cannot_be_read_is_told_and_the_rest_follows(b):
    b.session("Stopped at step 4.\n")
    b.start()
    log = b.path / "duty-log"
    log.chmod(0)
    try:
        out = b.start()
    finally:
        log.chmod(0o755)
    assert "-- Could not read whether a handover was closed unseen: [Errno 13] Permission denied: " in out
    assert "== What to do now ==" in out
