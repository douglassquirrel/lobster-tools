"""A letter delivered without its copy in sent/ still counts as sent (gardener's Request 145, mail mend 1)."""
import os
import signal

import pytest
from conftest import HOSTILE, files_in

from lobstertools import check, mail, message

XFAIL = pytest.mark.xfail(strict=True, reason="waiting for the code")
HI = "2026-10-10-0900-a-hi"


def send_hi(run, root, two):
    return run("send", "--root", str(root), "--as", "a", "--to", "b", "--subject", "Hi", str(two))


def refuse_rename_into(monkeypatch, folder):
    real = os.rename

    def refuse(src, dst):
        if os.path.dirname(dst) == str(folder):
            raise OSError(28, "No space left on device")
        real(src, dst)

    monkeypatch.setattr(os, "rename", refuse)


@XFAIL
def test_a_full_disk_at_our_own_copy_is_met_before_anything_is_delivered(run, root, two, monkeypatch):
    real = mail.write_new_file

    def full_for_a(path, data):
        if path.startswith(str(root / "a")):
            raise OSError(28, "No space left on device")
        real(path, data)

    monkeypatch.setattr(mail, "write_new_file", full_for_a)
    code, out, err = send_hi(run, root, two)
    assert (code, out) == (4, "")
    assert files_in(root / "b" / "new") == [] and files_in(root / "a" / "sent") == []
    assert str(root / "b" / "tmp" / (HI + ".md")) in err and "nothing was delivered" in err


@XFAIL
def test_a_stop_between_the_two_copies_waits_until_both_are_in_place(run, root, two, monkeypatch):
    real, held = os.rename, []

    def stop_after_the_first(src, dst):
        real(src, dst)
        if os.path.dirname(dst) == str(root / "b" / "new"):
            held.append(signal.pthread_sigmask(signal.SIG_BLOCK, []))
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(os, "rename", stop_after_the_first)
    with pytest.raises(KeyboardInterrupt):
        send_hi(run, root, two)
    assert {signal.SIGINT, signal.SIGTERM, signal.SIGHUP} <= held[0]
    assert files_in(root / "a" / "sent") == [HI + ".md"]
    assert not {signal.SIGINT, signal.SIGTERM} & signal.pthread_sigmask(signal.SIG_BLOCK, [])


@XFAIL
def test_both_copies_are_on_the_disk_before_either_is_delivered(run, root, two, monkeypatch):
    real_sync, real_rename, seen = os.fsync, os.rename, []
    monkeypatch.setattr(os, "fsync", lambda fd: (seen.append("flush"), real_sync(fd)))
    monkeypatch.setattr(os, "rename", lambda a, b: (seen.append("rename"), real_rename(a, b)))
    assert send_hi(run, root, two)[0] == 0
    assert seen == ["flush", "flush", "rename", "rename"]


@XFAIL
def test_a_delivered_copy_left_in_tmp_is_read_as_sent(run, root, two, monkeypatch):
    refuse_rename_into(monkeypatch, root / "a" / "sent")
    assert send_hi(run, root, two)[0] == 7
    box = mail.Mailbox(str(root), "a")
    found = mail.thread_entries(box, ["sent"])
    assert found[HI]["box"] == "sent" and found[HI]["path"] == str(root / "a" / "tmp" / (HI + ".md"))
    assert message.parse((root / "a" / "tmp" / (HI + ".md")).read_bytes()).body == HOSTILE


def test_an_undelivered_copy_left_in_tmp_is_not_read_as_sent(run, root, two, monkeypatch):
    refuse_rename_into(monkeypatch, root / "b" / "new")
    assert send_hi(run, root, two)[0] == 4
    assert mail.thread_entries(mail.Mailbox(str(root), "a"), ["sent"]) == {}


@XFAIL
def test_a_request_whose_own_copy_failed_is_not_sent_twice(world, monkeypatch):
    world.rq("new", "--to", "b", "--title", "Once")
    world.fill("01", "A need.\n")
    with monkeypatch.context() as broken:
        refuse_rename_into(broken, world.root / "a" / "sent")
        assert world.rq("send", "01")[0] == 7
    code, _out, err = world.rq("send", "01")
    assert code != 0 and "sent already" in err
    assert len(files_in(world.root / "b" / "new")) == 1
    code, out, err = world.rq("list")
    assert (code, err) == (0, "") and "sent" in out and "drafted" not in out
    assert world.rq("show", "01")[0] == 0


@XFAIL
def test_a_handover_whose_copy_failed_gives_up_the_duty_and_is_the_last_handover(run, root, two, monkeypatch):
    assert run("duty", "take", "--root", str(root), "--as", "a", "--session", "mac")[0] == 0
    with monkeypatch.context() as broken:
        refuse_rename_into(broken, root / "a" / "sent")
        code, out, err = run("handover", "--root", str(root), "--as", "a", "--session", "mac", "-",
                             stdin="Stopped.\n")
    assert code == 7 and "do not send it again" in err and "released" in out
    assert not (root / "a" / "duty").exists()
    assert check.last_handover(str(root), "a").body == b"Stopped.\n"
