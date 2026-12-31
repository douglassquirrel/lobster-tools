"""gardener's three small ones from its reading of Request 145: what secrets' pump says and holds when it leaves a pipe, and a letter
that says what was filled in."""
import os
import time

import pytest

from lobstertools import secrets

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")
LEFT = "secrets: something the command left running still has the output open: what it writes from now on goes nowhere\n"


def pumped(written, values, closed):
    """What pump passes on of WRITTEN, ten seconds and more after the command has ended."""
    source, sink = os.pipe(), os.pipe()
    os.write(source[1], written)
    if closed:
        os.close(source[1])
    with os.fdopen(source[0], "rb", buffering=0) as stream:
        secrets.pump(stream, sink[1], secrets.Masker(values), ended=[time.monotonic() - 100])
    os.close(sink[1])
    if not closed:
        os.close(source[1])
    with os.fdopen(sink[0], "rb") as got:
        return got.read()


def test_the_beginning_of_a_value_held_back_when_a_pipe_is_left_goes_out_as_the_mask(capsys):
    assert pumped(b"key is abcdefgh and abcd", [b"abcdefgh"], closed=False) == b"key is [secret] and [secret]"
    assert capsys.readouterr().err == LEFT


def test_nothing_is_said_to_be_left_running_when_the_pipe_is_at_its_end(capsys):
    assert pumped(b"the last of it\n", [], closed=True) == b"the last of it\n"
    assert capsys.readouterr().err == ""


def send(run, root, body, *more, subject="Hi"):
    return run("send", "--root", str(root), "--as", "a", "--to", "b", "--subject", subject, *more, "-", stdin=body)


@pytest.mark.parametrize("more", [(), ("--dry-run",)], ids=["sent", "dry run"])
def test_send_says_in_how_many_places_it_filled_in(run, root, two, more):
    code, out, err = send(run, root, "at {now} on {today}, not {{now}}\n", *more, subject="Since {now}")
    assert code == 0, err
    assert "  filled in: the time or date, 3 places\n" in out


def test_a_letter_with_nothing_to_fill_in_says_nothing_of_it_and_one_place_is_one(run, root, two):
    assert "filled in" not in send(run, root, "{{now}}\n")[1]
    assert "  filled in: the time or date, 1 place\n" in send(run, root, "{now}\n")[1]


def test_reply_and_handover_say_it_too_and_json_counts(run, root, two):
    assert send(run, root, "Q\n", subject="q")[0] == 0
    ident = next((root / "b" / "new").iterdir()).stem
    assert "filled in: the time or date, 1 place\n" in run("reply", "--root", str(root), "--as", "b", ident, "-", stdin="{now}\n")[1]
    out = run("handover", "--root", str(root), "--as", "a", "--session", "mac", "-", stdin="until {now}\n")[1]
    assert "filled in: the time or date, 1 place\n" in out
    assert '"filled_in": 1' in send(run, root, "{today}\n", "--json")[1]
