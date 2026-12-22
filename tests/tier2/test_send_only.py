"""A send-only mailbox (PLAN.md "A send-only mailbox"): mail goes from it, never to it, and it holds
no duty."""
import json

import pytest

from lobstertools import mail

NOBODY = "do-not-reply"
NEVER_TO = ("do-not-reply is a send-only mailbox: it is never read, so no mail goes to it; nothing "
            "was sent")
NO_DUTY = ("do-not-reply is a send-only mailbox: nobody reads it, so no session watches it or holds "
           "its duty")

waiting = pytest.mark.xfail(strict=True, reason="waiting for the code")


def snapshot(root):
    """Every folder and file under the root, files with their bytes."""
    return {str(p.relative_to(root)): (p.read_bytes() if p.is_file() else "folder")
            for p in sorted(root.rglob("*"))}


def made(run, root):
    """Mailbox a and the send-only mailbox."""
    code, _, err = run("init", "a", "--root", str(root))
    assert code == 0, err
    code, out, err = run("init", NOBODY, "--send-only", "--root", str(root))
    assert (code, err) == (0, ""), err
    return out


def sent_from_it(run, root):
    code, out, err = run("send", "--as", NOBODY, "--to", "a", "--subject", "Chase: x / y", "-",
                         "--json", "--root", str(root), stdin="Chase it.\n")
    assert (code, err) == (0, "")
    return json.loads(out)["id"]


@waiting
def test_init_send_only_makes_the_five_folders_and_the_marker(run, root):
    out = made(run, root)
    for folder in ["tmp", "new", "open", "done", "sent"]:
        assert (root / NOBODY / folder).is_dir(), folder
    assert (root / NOBODY / "send-only").is_file()
    assert "  %s/send-only" % NOBODY in out
    assert not (root / "a" / "send-only").exists()


@waiting
def test_init_send_only_dry_run_names_the_marker_and_writes_nothing(run, root):
    code, out, err = run("init", NOBODY, "--send-only", "--dry-run", "--root", str(root))
    assert (code, err) == (0, "")
    assert "Would make mailbox %s in %s:" % (NOBODY, root) in out
    assert "  %s/send-only" % NOBODY in out
    assert not root.exists()


@waiting
def test_mail_from_it_lands_as_any_mail_does_and_its_copy_is_listed(run, root):
    made(run, root)
    id_ = sent_from_it(run, root)
    data = (root / "a" / "new" / (id_ + ".md")).read_text("utf-8")
    assert data.startswith("From: do-not-reply\nTo: a\n")
    assert (root / NOBODY / "sent" / (id_ + ".md")).is_file()
    code, out, err = run("list", "--as", NOBODY, "--sent", "--root", str(root))
    assert (code, err) == (0, "")
    assert id_ in out


@waiting
@pytest.mark.parametrize("extra", [[], ["--dry-run"], ["--json"]])
def test_send_to_it_is_refused_with_exit_3_and_writes_nothing(run, root, extra):
    made(run, root)
    before = snapshot(root)
    code, out, err = run("send", "--as", "a", "--to", NOBODY, "--subject", "Hello", "-",
                         "--root", str(root), *extra, stdin="hi\n")
    assert (code, out) == (3, "")
    assert err == "lobster-mail send: %s\n" % NEVER_TO
    assert snapshot(root) == before


@waiting
def test_it_cannot_send_to_itself(run, root):
    made(run, root)
    before = snapshot(root)
    code, _, err = run("send", "--as", NOBODY, "--to", NOBODY, "--subject", "Hello", "-",
                       "--root", str(root), stdin="hi\n")
    assert code == 3 and NEVER_TO in err
    assert snapshot(root) == before


@waiting
@pytest.mark.parametrize("extra", [[], ["--dry-run"]])
def test_a_reply_to_mail_from_it_is_refused_and_writes_nothing(run, root, extra):
    made(run, root)
    id_ = sent_from_it(run, root)
    before = snapshot(root)
    code, out, err = run("reply", "--as", "a", id_, "-", "--root", str(root), *extra,
                         stdin="On it.\n")
    assert (code, out) == (3, "")
    assert err == "lobster-mail reply: %s\n" % NEVER_TO
    assert snapshot(root) == before


@waiting
def test_request_send_to_it_is_refused_but_the_draft_may_be_made(world):
    code, _, err = world.lm("init", NOBODY, "--send-only")
    assert code == 0, err
    code, _, err = world.rq("new", "--to", NOBODY, "--title", "A tool")
    assert code == 0, err
    world.fill("01")
    before = world.files()
    code, out, err = world.rq("send", "01")
    assert (code, out) == (3, "")
    assert err == "request send: %s\n" % NEVER_TO
    assert world.files() == before


@waiting
def test_request_answer_to_it_is_refused_and_writes_nothing(world):
    code, _, err = world.lm("init", NOBODY, "--send-only")
    assert code == 0, err
    world.send(NOBODY, "a", "Request 03: From the page")
    before = world.files()
    code, out, err = world.rq("answer", NOBODY, "03", "-", stdin="Done.\n")
    assert (code, out) == (3, "")
    assert err == "request answer: %s\n" % NEVER_TO
    assert world.files() == before


@waiting
def test_start_says_why_on_standard_error_but_keeps_its_exit_0(run, root):
    """start never breaks a session's start (PLAN.md): a mailbox it cannot serve is said, exit 0."""
    made(run, root)
    sent_from_it(run, root)
    before = snapshot(root)
    code, out, err = run("start", "--as", NOBODY, "--root", str(root))
    assert code == 0
    assert err == "lobster-mail start: %s\n" % NO_DUTY
    assert out.startswith("== Mail for %s ==\nThe mailbox could not be read" % NOBODY)
    assert snapshot(root) == before


DUTY_VERBS = [
    ("wait", ["wait", "--as", NOBODY, "--session", "desk", "--timeout", "60"]),
    ("checkin", ["checkin", "--as", NOBODY, "--session", "desk"]),
    ("duty", ["duty", "take", "--as", NOBODY, "--session", "desk"]),
    ("duty", ["duty", "beat", "--as", NOBODY, "--session", "desk"]),
    ("duty", ["duty", "release", "--as", NOBODY, "--session", "desk"]),
    ("duty", ["duty", "status", "--as", NOBODY]),
    ("handover", ["handover", "--as", NOBODY, "--session", "desk", "-"]),
    ("status", ["status", "--as", NOBODY, "--session", "desk", "busy"]),
]


@waiting
@pytest.mark.parametrize("verb,argv", DUTY_VERBS, ids=[" ".join(a[:2]) for _, a in DUTY_VERBS])
def test_the_duty_verbs_refuse_it_with_exit_3_and_write_nothing(run, root, monkeypatch, verb,
                                                                argv):
    made(run, root)
    sent_from_it(run, root)

    def no_sleep(seconds):
        raise AssertionError("waited")

    monkeypatch.setattr(mail.time, "sleep", no_sleep)
    before = snapshot(root)
    code, out, err = run(*argv, "--root", str(root), stdin="Stopped.\n")
    assert (code, out) == (3, "")
    assert err == "lobster-mail %s: %s\n" % (verb, NO_DUTY)
    assert snapshot(root) == before


@waiting
def test_duty_status_all_shows_it_as_send_only_without_counts(run, root):
    made(run, root)
    sent_from_it(run, root)
    code, out, err = run("duty", "status", "--all", "--root", str(root))
    assert (code, err) == (0, "")
    assert out == ("a".ljust(12) + "  nobody on duty  new 1  open 0  handover no  pace normal\n"
                   + NOBODY + "  send-only (never read)\n")


@waiting
def test_duty_status_all_json_marks_only_the_send_only_entry(run, root):
    made(run, root)
    code, out, err = run("duty", "status", "--all", "--json", "--root", str(root))
    assert (code, err) == (0, "")
    entries = json.loads(out)["mailboxes"]
    assert entries == [
        {"mailbox": "a", "duty": None, "duty_changing": False, "new": 0, "open": 0,
         "handover_waiting": False, "pace": "normal", "reported": None},
        {"mailbox": NOBODY, "duty": None, "duty_changing": False, "new": 0, "open": 0,
         "handover_waiting": False, "pace": "normal", "reported": None, "send_only": True},
    ]
