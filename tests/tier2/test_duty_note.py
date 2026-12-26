"""status --waiting-for and a wait that times out say when nobody is on duty at a project waited for
(gardener's Request 86; PLAN.md). Names, times and messages here are invented."""
# ruff: noqa: F811  (the tests take the fixture fake_time by the name it is imported under)
import json
import os

import pytest
from wait_helpers import fake_time  # noqa: F401  (a fixture)

from lobstertools import mail

NOW = "2026-10-10T10:00:00+01:00"      # 09:00:00Z
SET = 'Status for b set by desk at 2026-10-10T09:00:00Z: "waiting for %s: a spoon"\n'
PERSON = "Tell the person you work for once, and go on with other work.\n"


@pytest.fixture
def desk(run, root, two):
    """Mailboxes a and b; b's duty is held by desk."""
    assert run("duty", "take", "--as", "b", "--session", "desk", "--root", str(root))[0] == 0
    return two


@pytest.fixture
def at(monkeypatch):
    return lambda stamp: monkeypatch.setenv("LOBSTER_MAIL_NOW", stamp.replace("Z", "+00:00"))


def waiting(run, root, *names, extra=()):
    argv = ["status", "--as", "b", "--session", "desk", "--root", str(root)]
    for name in names:
        argv += ["--waiting-for", name]
    return run(*argv, "a spoon", *extra)


def on_duty(run, root, name="a"):
    assert run("duty", "take", "--as", name, "--session", "s", "--root", str(root))[0] == 0


def snapshot(folder):
    return sorted((str(p.relative_to(folder)), p.read_bytes() if p.is_file() else None)
                  for p in folder.rglob("*"))


def test_a_project_on_duty_adds_nothing(run, root, desk):
    on_duty(run, root)
    assert waiting(run, root, "a") == (0, SET % "a", "")


def test_nobody_ever_on_duty_is_said_without_a_time(run, root, desk):
    assert waiting(run, root, "a") == (0, SET % "a" + "Nobody is on duty for a\n" + PERSON, "")


def test_the_time_the_duty_was_given_up_and_the_unread_mail_are_said(run, root, desk, at):
    at("2026-10-10T02:00:00Z")
    on_duty(run, root)
    at("2026-10-10T02:42:00Z")
    assert run("duty", "release", "--as", "a", "--session", "s", "--root", str(root))[0] == 0
    at("2026-10-10T08:26:00Z")
    assert run("send", "--as", "b", "--to", "a", "--subject", "x", "--root", str(root),
               str(desk))[0] == 0
    at(NOW)
    before = snapshot(root / "a")
    code, out, err = waiting(run, root, "a")
    assert (code, err) == (0, "")
    assert out == SET % "a" + (
        "Nobody is on duty for a since 2026-10-10T02:42:00Z; 1 message waits unread there, "
        "the oldest of 2026-10-10T08:26:00Z\n") + PERSON
    assert snapshot(root / "a") == before


def test_two_unread_messages_are_counted_from_the_oldest(run, root, desk, at):
    for stamp in ("2026-10-10T08:30:00Z", "2026-10-10T08:26:00Z"):
        at(stamp)
        assert run("send", "--as", "b", "--to", "a", "--subject", "x", "--root", str(root),
                   str(desk))[0] == 0
    at(NOW)
    assert ("; 2 messages wait unread there, the oldest of 2026-10-10T08:26:00Z\n"
            in waiting(run, root, "a")[1])


def test_an_old_beat_is_not_nobody_and_nothing_there_is_moved(run, root, desk, at):
    at("2026-10-10T07:00:00Z")
    on_duty(run, root)
    at(NOW)
    before = snapshot(root / "a")
    assert waiting(run, root, "a") == (0, SET % "a" + (
        "The last beat for a was 2026-10-10T07:00:00Z (120 minutes ago): its session may be "
        "gone or busy\n"), "")
    assert snapshot(root / "a") == before


def test_at_the_relaxed_pace_an_old_beat_says_little(run, root, desk, at):
    assert run("pace", "relaxed", "--as", "a", "--root", str(root))[0] == 0
    at("2026-10-10T07:00:00Z")
    on_duty(run, root)
    at(NOW)
    assert waiting(run, root, "a")[1] == SET % "a" + (
        "The last beat for a was 2026-10-10T07:00:00Z (120 minutes ago); at the relaxed pace a "
        "session runs no watch, so this says little\n")


@pytest.mark.parametrize("age", ["new", "old"])
def test_a_duty_that_cannot_be_read_is_not_known_and_never_nobody(run, root, desk, age):
    duty = root / "a" / "duty"
    duty.mkdir()
    if age == "old":
        os.utime(str(duty), (0, 0))
    code, out, err = waiting(run, root, "a")
    assert (code, err) == (0, "")
    assert out == SET % "a" + (
        "Whether anybody is on duty for a is not known: its duty could not be read\n")


def test_the_user_is_nobody_to_look_for(run, root, desk):
    assert waiting(run, root, "user") == (0, SET % "user", "")
    assert waiting(run, root, "user", "a")[1] == (
        SET % "user and a" + "Nobody is on duty for a\n" + PERSON)


def test_of_two_projects_only_the_one_with_nobody_is_named(run, root, desk):
    assert run("init", "c", "--root", str(root))[0] == 0
    on_duty(run, root, "c")
    assert waiting(run, root, "c", "a")[1] == SET % "c and a" + "Nobody is on duty for a\n" + PERSON


def test_a_send_only_mailbox_has_no_duty_to_speak_of(run, root, desk):
    assert run("init", "c", "--send-only", "--root", str(root))[0] == 0
    assert waiting(run, root, "c") == (0, SET % "c", "")


def test_where_there_is_a_bernstein_mailbox_the_line_names_it(run, root, desk):
    assert run("init", "bernstein", "--root", str(root))[0] == 0
    assert waiting(run, root, "a")[1].endswith(
        "Nobody is on duty for a\nTell bernstein once, and go on with other work.\n")
    assert waiting(run, root, "bernstein")[1].endswith(PERSON)


def test_json_gets_a_new_name_only_when_there_is_something_to_say(run, root, desk):
    said = json.loads(waiting(run, root, "a", extra=["--json"])[1])
    assert said["duty_notes"] == [
        {"mailbox": "a", "state": "nobody", "line": "Nobody is on duty for a"}]
    on_duty(run, root)
    said = json.loads(waiting(run, root, "a", extra=["--json"])[1])
    assert sorted(said) == ["action", "holder", "mailbox", "reported"]


def wait(run, root):
    return run("wait", "--as", "b", "--session", "desk", "--timeout", "60", "--root", str(root))


def test_a_wait_that_times_out_says_it_beside_run_wait_again(run, root, desk, fake_time):
    plain = wait(run, root)           # its standard output carries times, so only the rest is compared
    assert plain[0] == 5 and plain[2].endswith("run wait again to keep watching\n")
    waiting(run, root, "a")
    code, _, err = wait(run, root)
    assert (code, err) == (5, plain[2] + "Nobody is on duty for a\n" + PERSON)


def test_a_wait_that_times_out_with_the_project_there_is_as_before(run, root, desk, fake_time):
    plain = wait(run, root)
    on_duty(run, root)
    waiting(run, root, "a")
    code, _, err = wait(run, root)
    assert (code, err) == (5, plain[2])


def test_a_mailbox_that_is_gone_is_not_known(run, root, desk, fake_time):
    on_duty(run, root)
    waiting(run, root, "a")
    (root / "a").rename(root.parent / "moved")
    code, _, err = wait(run, root)
    assert code == 5 and err.endswith(
        "Whether anybody is on duty for a is not known: its duty could not be read\n")


def test_unread_mail_that_cannot_be_read_is_counted_without_a_time(run, root, desk):
    (root / "a" / "new" / "2026-10-10-0800-b-x.md").mkdir()    # a folder where a message should be
    assert ("Nobody is on duty for a; 1 message waits unread there\n"
            in waiting(run, root, "a")[1])


def test_a_status_that_cannot_be_read_adds_nothing_to_the_timeout(run, root, desk, fake_time):
    plain = wait(run, root)
    (root / "b" / "duty" / "status").write_text("not a status\n")
    code, _, err = wait(run, root)
    assert (code, err) == (5, plain[2])


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("kind", [ValueError, TypeError])
def test_nonsense_in_the_other_mailbox_is_not_known_and_ends_nothing(run, root, desk, monkeypatch,
                                                                     kind):
    real = mail.duty_state

    def nonsense(box, now, stale_minutes):
        if box.name == "a":
            raise kind("nonsense")
        return real(box, now, stale_minutes)

    monkeypatch.setattr(mail, "duty_state", nonsense)
    try:
        code, out, err = waiting(run, root, "a")
    except (ValueError, TypeError):
        pytest.fail("it ended the command")
    assert (code, err) == (0, "") and out.endswith(
        "Whether anybody is on duty for a is not known: its duty could not be read\n")
