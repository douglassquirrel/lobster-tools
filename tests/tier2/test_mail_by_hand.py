"""Files put into a mailbox by hand, and a duty folder half made: nothing is written over, closed unread or held for ever."""
import os

import pytest
from conftest import files_in


@pytest.fixture
def b(run, root, two):
    """Mailbox b, to put files into by hand, and lobster-mail run for it."""
    class Box:
        path = root / "b"

        def put(self, folder, name, text):
            (self.path / folder / name).write_text(text)

        def read(self, folder, name):
            return (self.path / folder / name).read_text()

        def run(self, *argv):
            return run(*argv, "--root", str(root), "--as", "b")

    return Box()


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_ack_never_writes_over_a_file_of_the_same_name(b):
    b.put("open", "note.md", "first\n")
    b.put("new", "note.md", "second\n")
    for more in ((), ("--dry-run",)):
        code, out, err = b.run("ack", "note", *more)
        assert (code, out) == (3, "")
        assert err == ("lobster-mail ack: open/ holds another note.md already, so nothing was moved: "
                       "rename the one in new/\n")
    assert (b.read("open", "note.md"), b.read("new", "note.md")) == ("first\n", "second\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_done_asks_which_when_two_folders_hold_the_name(b):
    b.put("open", "note.md", "read\n")
    b.put("new", "note.md", "unread\n")
    for more in ((), ("--dry-run",)):
        code, out, err = b.run("done", "note", *more)
        assert (code, out) == (3, "")
        assert err == ("lobster-mail done: note is in new/ and in open/, so nothing was moved: rename the one in new/, "
                       "then say which\n")
    assert files_in(b.path / "done") == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_done_never_writes_over_a_file_of_the_same_name(b):
    b.put("done", "note.md", "first\n")
    b.put("open", "note.md", "second\n")
    code, _, err = b.run("done", "note")
    assert code == 3
    assert "done/ holds another note.md already, so nothing was moved: rename the one in open/" in err
    assert b.read("done", "note.md") == "first\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_of_another_kind_is_claimed_and_closed_by_the_name_it_is_listed_under(b):
    b.put("new", "note.txt", "hello\n")
    assert "note.txt  (no headers)" in b.run("check")[1]
    code, out, err = b.run("ack", "note.txt")
    assert (code, out, err) == (0, "hello\n", "")
    assert files_in(b.path / "open") == ["note.txt"]
    assert b.run("done", "note.txt")[0] == 0
    assert files_in(b.path / "done") == ["note.txt"]


# A duty/ half made: by an older version, or a disk that filled up

def half_made(b, age):
    from datetime import datetime
    duty = b.path / "duty"
    duty.mkdir()
    (duty / "holder").write_text("")
    then = datetime.fromisoformat("2026-10-10T10:00:00+01:00").timestamp() - age
    os.utime(duty, (then, then))
    return duty


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_duty_half_made_over_a_minute_ago_is_nobodys_and_can_be_taken(b):
    duty = half_made(b, 61)
    assert b.run("duty", "status")[:2] == (0, "Nobody is on duty for b\n")
    code, out, _ = b.run("duty", "take", "--session", "desk-1")
    assert code == 0
    assert out.startswith("Duty for b taken by desk-1 at 2026-10-10T09:00:00Z\na duty folder left half made is now ")
    assert (duty / "holder").read_text().startswith("desk-1\n")
    assert files_in(b.path / "duty-log") == ["2026-10-10T09-00-00-half-made"]


def test_a_duty_half_made_just_now_is_still_being_taken(b):
    half_made(b, 59)
    code, _, err = b.run("duty", "take", "--session", "desk-1")
    assert code == 3 and "being taken or given up right now" in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_duty_whose_files_cannot_be_written_is_never_seen_half_made(b, monkeypatch):
    from lobstertools import mail
    write = mail.write_new_file

    def full(path, data):
        if os.path.basename(path) == "heartbeat":
            raise OSError(28, "No space left on device", path)
        write(path, data)

    monkeypatch.setattr(mail, "write_new_file", full)
    assert b.run("duty", "take", "--session", "desk-1")[0] == 4
    assert not (b.path / "duty").exists()


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_of_two_that_take_the_duty_at_once_one_is_told_to_run_again(b, monkeypatch):
    from lobstertools import mail
    rename = os.rename

    def another_first(src, dst):
        if dst == str(b.path / "duty"):
            os.mkdir(dst)
            (b.path / "duty" / "holder").write_text("desk-2\n2026-10-10T09:00:00Z\n")
        rename(src, dst)

    monkeypatch.setattr(mail.os, "rename", another_first)
    code, out, err = b.run("duty", "take", "--session", "desk-1")
    assert (code, out) == (3, "")
    assert err == "lobster-mail duty: the duty of b is being taken or given up right now; run again\n"
    assert (b.path / "duty" / "holder").read_text().startswith("desk-2\n")
