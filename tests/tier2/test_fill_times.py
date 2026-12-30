"""{now} and {today} in a letter are filled in from the clock as it is sent (gardener's Request 142)."""
import hashlib

import pytest

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")

CODE = b'{"a": "{nowhere}", "b": "{ now }"}\n$(date) `x` {Now} {TODAY}\n'


def sent(root, box="b"):
    (path,) = (root / box / "new").iterdir()
    head, _, body = path.read_bytes().partition(b"\n\n")
    return dict(line.split(b": ", 1) for line in head.splitlines()), body


def send(run, root, body, subject="Hi", *more):
    return run("send", "--root", str(root), "--as", "a", "--to", "b", "--subject", subject, *more, "-", stdin=body)


def test_now_and_today_become_the_letters_own_time(run, root, two, monkeypatch):
    monkeypatch.setenv("LOBSTER_MAIL_NOW", "2026-10-11T00:30:00+01:00")     # 23:30Z of the day before
    code, _, err = send(run, root, "at {now} and {now}, on {today}\n", "Since {now}")
    assert code == 0, err
    head, body = sent(root)
    assert body == b"at 23:30Z and 23:30Z, on 2026-10-10\n"
    assert head[b"Subject"] == b"Since 23:30Z" and head[b"Date"].startswith(b"2026-10-10T23:30")
    assert head[b"Body-SHA-256"] == hashlib.sha256(body).hexdigest().encode()


def test_doubled_braces_give_the_word_itself_and_all_else_stays(run, root, two):
    code, _, err = send(run, root, "{{now}} {{today}}\n" + CODE.decode())
    assert code == 0, err
    assert sent(root)[1] == b"{now} {today}\n" + CODE


def test_a_dry_run_shows_the_subject_as_it_would_go(run, root, two):
    code, out, _ = send(run, root, "x\n", "At {now}", "--dry-run")
    assert code == 0 and "At 09:00Z" in out


def test_a_reply_and_a_handover_are_filled_and_what_is_answered_is_not(run, root, two):
    assert send(run, root, "Q\n", "{{now}}")[0] == 0
    ident = next((root / "b" / "new").iterdir()).stem
    code, _, err = run("reply", "--root", str(root), "--as", "b", ident, "-", stdin="at {now}\n")
    assert code == 0, err
    head, body = sent(root, "a")
    assert body == b"at 09:00Z\n" and head[b"Subject"] == b"Re: {now}"
    code, _, err = run("handover", "--root", str(root), "--as", "a", "--session", "mac", "-", stdin="until {now}\n")
    assert code == 0, err
    assert any(b"until 09:00Z\n" in path.read_bytes() for path in (root / "a" / "new").iterdir())
