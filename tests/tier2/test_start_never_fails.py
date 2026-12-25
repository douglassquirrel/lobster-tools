"""lobster-mail start always ends with 0, prints what it can, says on standard output what it could not read, and closes
the previous session's handover last, once all is printed; and one stray thing in new/ stops no other verb."""
import contextlib
import io
import json
import os

import pytest
from conftest import files_in

from lobstertools import mail

NOTE = "Stopped at step 4; next: step 5."
FIRST = "2026-10-10-0805-a-first-request"
HID = "2026-10-10-0900-b-handover-2026-10-10-09-00z"


@pytest.fixture
def start(run, root, mail_for_b):
    """b with mail and a handover waiting; calls start for it."""
    code, _, err = run("handover", "--root", str(root), "--as", "b", "-", stdin=NOTE + "\n")
    assert code == 0, err
    return lambda: run("start", "--root", str(root), "--as", "b")


def told_all_the_same(root, code, out):
    """The handover, the mail and the routine are printed, and the handover is closed."""
    assert code == 0
    assert NOTE in out and FIRST in out and "== What to do now ==" in out
    assert HID + ".md" in files_in(root / "b" / "done")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_folder_in_new_is_listed_as_unreadable_and_stops_nothing(start, root):
    (root / "b" / "new" / "photos").mkdir()
    code, out, _ = start()
    told_all_the_same(root, code, out)
    assert "photos  (no headers)  " in out and "  cannot be read: Is a directory\n" in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_pace_that_is_no_text_is_told_and_counts_as_normal(start, root):
    (root / "b" / "pace").write_bytes(b"\xff\xfe\x00")
    code, out, _ = start()
    told_all_the_same(root, code, out)
    assert "-- Could not read the pace, taken as normal: " in out
    assert "3. Then watch, as a background command" in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_folder_open_that_cannot_be_read_is_told(start, root):
    folder = root / "b" / "open"
    folder.chmod(0)
    try:
        code, out, _ = start()
    finally:
        folder.chmod(0o755)
    told_all_the_same(root, code, out)
    assert "-- Could not read the mail in open/: [Errno 13] Permission denied: '%s'\n" % folder in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_heartbeat_that_is_no_time_is_told(start, run, root):
    run("duty", "take", "--root", str(root), "--as", "b", "--session", "desk-1")
    (root / "b" / "duty" / "heartbeat").write_text("yesterday\n")
    code, out, _ = start()
    told_all_the_same(root, code, out)
    assert "-- Could not read the duty: " in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_handover_is_still_waiting_when_start_is_stopped_before_its_end(start, root, monkeypatch):
    def stop(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(mail, "report_folders", stop)
    with pytest.raises(KeyboardInterrupt):
        start()
    assert HID + ".md" in files_in(root / "b" / "new")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_handover_is_still_waiting_when_what_was_printed_did_not_get_out(start, root):
    class Shut(io.StringIO):
        def flush(self):
            raise BrokenPipeError(32, "Broken pipe")

    with contextlib.redirect_stdout(Shut()), contextlib.redirect_stderr(io.StringIO()):
        code = mail.main(["start", "--root", str(root), "--as", "b"])
    assert code == 0
    assert HID + ".md" in files_in(root / "b" / "new")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_handover_that_was_altered_says_so_where_the_session_reads(start, root):
    path = root / "b" / "new" / (HID + ".md")
    path.write_bytes(path.read_bytes().replace(b"step 4", b"step 9"))
    code, out, _ = start()
    assert code == 0 and "step 9" in out
    assert "-- The body of this handover does not match its Body-SHA-256 header: it may be stale or altered.\n" in out


def test_the_handover_is_not_listed_among_the_mail_that_waits(start):
    _, out, _ = start()
    assert HID not in out.split("-- Waiting in new/")[1].split("-- Open")[0]
    assert "\n3 new messages for b\n" in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_reason_a_mailbox_cannot_be_read_is_told_where_the_session_reads(run, root, two, tmp_path):
    (tmp_path / "home" / ".lobster-tools.conf").write_bytes(b"MAIL_ROOT=\xff\n")
    code, out, _ = run("start", "--as", "b")
    assert code == 0
    assert out.startswith("== Mail for b ==\nThe mailbox could not be read: ")
    assert out.endswith(" Tell the person you work for, then carry on as the project's guidance says.\n")


# The same stray thing, met by the other verbs

@pytest.fixture
def stray(run, root, mail_for_b):
    (root / "b" / "new" / "photos").mkdir()
    return lambda *argv: run(*argv, "--root", str(root), "--as", "b")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_check_lists_what_cannot_be_read(stray):
    code, out, _ = stray("check", "--json")
    found = {entry["id"]: entry for entry in json.loads(out)}
    assert code == 0 and FIRST in found
    assert found["photos"]["subject"] == "cannot be read: Is a directory" and found["photos"]["unreadable"] is True
    assert "unreadable" not in found[FIRST]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_ack_without_an_id_claims_the_oldest_that_can_be_read(stray, root):
    os.utime(root / "b" / "new" / "photos", (0, 0))
    code, out, _ = stray("ack")
    assert code == 0 and "Subject: First request" in out
    assert (root / "b" / "new" / "photos").is_dir()


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_wait_is_not_woken_by_what_cannot_be_read(stray, run, root, monkeypatch):
    for name in files_in(root / "b" / "new"):
        if name != "photos":
            (root / "b" / "new" / name).rename(root / "b" / "done" / name)
    clock = {"t": 0.0}
    monkeypatch.setattr(mail.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(mail.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + s))
    assert stray("wait", "--session", "desk-1", "--timeout", "5")[0] == 5


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_duty_status_of_all_goes_on_past_it(run, root, stray):
    code, out, _ = run("duty", "status", "--all", "--root", str(root))
    assert code == 0
    assert "b  nobody on duty  new 4  open 0" in out
