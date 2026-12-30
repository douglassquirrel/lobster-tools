"""A message's id is its file's name, and a draft that could not be written is named (gardener's Request 145, mail mends 6 and 9)."""
import json

import pytest
from request_helpers import call, world  # noqa: F401  (the fixture)

from lobstertools import mail

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")


def lm(world, *argv, stdin=""):  # noqa: F811
    return call(mail, [*argv, "--root", str(world.root)], stdin=stdin)


def renamed(world):  # noqa: F811
    ident = world.send("a", "b", "Hello")
    new = world.root / "b" / "new"
    (new / (ident + ".md")).rename(new / (ident + "-2.md"))
    return ident


def test_a_renamed_message_is_listed_by_its_files_name_and_can_be_claimed(world):  # noqa: F811
    ident = renamed(world)
    code, out, _ = lm(world, "list", "--as", "b", "--new", "--json")
    assert code == 0 and [entry["id"] for entry in json.loads(out)] == [ident + "-2"]
    code, _, err = lm(world, "ack", "--as", "b")
    assert (code, err) == (0, "")
    assert (world.root / "b" / "open" / (ident + "-2.md")).is_file()


def test_a_reply_to_a_renamed_message_still_follows_its_id_line(world):  # noqa: F811
    ident = renamed(world)
    code, _, err = lm(world, "reply", "--as", "b", ident + "-2", "-", stdin="Yes.\n")
    assert code == 0, err
    (sent,) = (world.root / "a" / "new").iterdir()
    assert ("In-Reply-To: %s\n" % ident).encode() in sent.read_bytes()


def test_a_request_file_that_could_not_be_written_is_named(world, monkeypatch):  # noqa: F811
    def full(path, data):
        open(path, "xb").close()
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(mail, "write_new_file", full)
    code, _, err = world.rq("new", "--to", "b", "--title", "A thing")
    (left,) = (world.project / "requests").iterdir()
    assert code == 4 and str(left) in err and "No space left on device" in err and "remove it" in err
