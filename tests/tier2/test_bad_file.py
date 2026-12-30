"""One file that moves or cannot be read ends neither a list nor a watch (gardener's Request 145, mail mends 2 and 4)."""
import json
import os

import pytest
from request_helpers import call, world  # noqa: F401  (the fixture)

from lobstertools import mail, request

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")


def listing(world, *extra):  # noqa: F811
    return call(request, ["list", "--all", "--root", str(world.root), *extra])


def path_of(world, box, folder, id_):  # noqa: F811
    return world.root / box / folder / (id_ + ".md")


def test_a_message_that_cannot_be_read_is_named_and_the_register_still_lists_the_rest(world):  # noqa: F811
    world.send("a", "b", "Request 01: From a")
    bad = world.send("c", "b", "an unreadable one")
    path_of(world, "b", "new", bad).chmod(0)
    code, out, err = listing(world)
    assert code == 0 and "From a" in out
    assert "left out, as it cannot be read: %s" % path_of(world, "b", "new", bad) in err


def test_a_message_moved_while_the_list_is_read_is_passed_over(world, monkeypatch):  # noqa: F811
    world.send("a", "b", "Request 01: From a")
    real = os.listdir
    monkeypatch.setattr(os, "listdir", lambda path: real(path) + (["2026-10-01-0000-a-gone.md"]
                                                                  if str(path).endswith("new") else []))
    code, out, err = listing(world)
    assert (code, err) == (0, "") and "From a" in out


def test_the_recipient_is_not_read_a_second_time(world, monkeypatch):  # noqa: F811
    world.send("a", "b", "Request 01: From a")
    real, seen = mail.parsed_message, []
    monkeypatch.setattr(mail, "parsed_message", lambda path: seen.append(path) or real(path))
    code, out, _ = listing(world)
    assert code == 0 and len(seen) == len(set(seen))


def test_a_date_that_is_no_date_leaves_the_days_out(world):  # noqa: F811
    ident = world.send("a", "b", "Request 01: From a")
    for box, folder in (("b", "new"), ("a", "sent")):
        path = path_of(world, box, folder, ident)
        lines = path.read_bytes().split(b"\n")
        path.write_bytes(b"\n".join(b"Date: yesterday" if line.startswith(b"Date:") else line for line in lines))
    code, out, err = listing(world, "--json")
    assert (code, err) == (0, "")
    assert json.loads(out)["requests"][0]["days"] is None
    assert listing(world)[0] == 0


def test_a_pace_file_that_is_no_text_counts_as_normal(world):  # noqa: F811
    assert call(mail, ["duty", "take", "--as", "b", "--session", "mac", "--root", str(world.root)])[0] == 0
    (world.root / "b" / "pace").write_bytes(b"\xff\xfe\x00")
    code, out, err = call(mail, ["duty", "status", "--all", "--root", str(world.root)])
    assert (code, err) == (0, "") and "b" in out
    code, _, err = call(mail, ["pace", "normal", "--as", "b", "--root", str(world.root)])
    assert (code, err) == (0, "")


def test_a_status_that_may_not_be_read_ends_nothing(world):  # noqa: F811
    code, _, err = call(mail, ["duty", "take", "--as", "b", "--session", "mac", "--root", str(world.root)])
    assert code == 0, err
    code, _, err = call(mail, ["status", "--as", "b", "--session", "mac", "busy", "--root", str(world.root)])
    assert code == 0, err
    (status,) = (world.root / "b" / "duty").glob("status*")
    status.chmod(0)
    code, out, err = call(mail, ["duty", "status", "--all", "--root", str(world.root)])
    status.chmod(0o600)
    assert (code, err) == (0, "") and "a" in out and "c" in out


def test_a_mailbox_that_cannot_be_read_gets_a_line_of_its_own(world):  # noqa: F811
    (world.root / "b" / "new").chmod(0)
    code, out, err = call(mail, ["duty", "status", "--all", "--json", "--root", str(world.root)])
    (world.root / "b" / "new").chmod(0o700)
    assert (code, err) == (0, "")
    found = {entry["mailbox"]: entry for entry in json.loads(out)["mailboxes"]}
    assert "cannot_read" in found["b"] and "cannot_read" not in found["a"] and "cannot_read" not in found["c"]


def test_an_error_at_the_top_of_request_says_read_or_write(world, monkeypatch):  # noqa: F811
    def broken(*_):
        raise OSError(5, "Input/output error")
    monkeypatch.setattr(mail, "thread_entries", broken)
    code, _, err = listing(world)
    assert code != 0 and "could not read or write" in err


