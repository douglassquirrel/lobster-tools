"""ack without an id leaves this mailbox's own handover, and start names one left claimed (gardener's Request 145, mail
mend 3)."""
import pytest

from lobstertools import mail

XFAIL = pytest.mark.xfail(strict=True, reason="waiting for the code")
HID = "2026-10-10-0900-b-handover-2026-10-10-09-00z"


def hand_over(run, root):
    assert run("handover", "--root", str(root), "--as", "b", "-", stdin="Stopped.\n")[0] == 0


def b(run, root, *argv, **more):
    return run(*argv, "--root", str(root), "--as", "b", **more)


@XFAIL
def test_ack_without_an_id_passes_by_the_handover_for_a_letter(run, root, two, monkeypatch):
    hand_over(run, root)
    monkeypatch.setenv("LOBSTER_MAIL_NOW", "2026-10-10T11:00:00+01:00")     # so the handover is the older
    assert run("send", "--root", str(root), "--as", "a", "--to", "b", "--subject", "Later", str(two))[0] == 0
    code, out, err = b(run, root, "ack")
    assert (code, err) == (0, "") and "Subject: Later" in out and "Stopped." not in out
    assert (root / "b" / "new" / (HID + ".md")).exists()


@XFAIL
def test_ack_with_only_the_handover_waiting_claims_nothing_and_says_so(run, root, two):
    hand_over(run, root)
    code, out, err = b(run, root, "ack")
    assert (code, out) == (6, "")
    assert err == ("lobster-mail ack: no new mail for b from others; nothing to claim. This mailbox's own handover waits "
                   "for the next session: ack %s claims it all the same\n" % HID)
    assert (root / "b" / "new" / (HID + ".md")).exists()
    assert b(run, root, "ack", HID)[0] == 0


@XFAIL
def test_start_names_a_handover_that_was_claimed_and_not_closed(run, root, two):
    hand_over(run, root)
    assert b(run, root, "ack", HID)[0] == 0
    code, out, _ = b(run, root, "start")
    assert code == 0
    assert ("-- A handover was claimed and not closed; read it if you have not, then close it with done: %s\n"
            % (root / "b" / "open" / (HID + ".md"))) in out


@XFAIL
def test_an_ack_that_cannot_show_what_it_claimed_says_that_it_is_claimed(run, root, two, monkeypatch):
    assert run("send", "--root", str(root), "--as", "a", "--to", "b", "--subject", "Hi", str(two))[0] == 0

    def broken(path):
        raise OSError(32, "Broken pipe")

    monkeypatch.setattr(mail, "print_file", broken)
    code, _out, err = b(run, root, "ack")
    path = root / "b" / "open" / "2026-10-10-0900-a-hi.md"
    assert code == 4 and path.exists()
    assert "claimed, but it could not be shown: Broken pipe; read it in %s" % path in err
