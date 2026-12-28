"""wait --take and done with several ids (model-manager's Request 75; PLAN.md). --take claims what the wait wakes for
and prints each message whole, and claims one only once it is out."""
import json
import os
import pathlib
import subprocess
import sys

import pytest
from conftest import HOSTILE, NOW, every_file, files_in
from job_helpers import COMMAND

from lobstertools import shown


@pytest.fixture
def pond(run, root, two, fake_time):
    """Box b, waited on by `wait --take`; `send` puts a message in a box, `at` does something at a minute."""
    assert run("init", "c", "--root", str(root))[0] == 0

    class Pond:
        minute = property(lambda self: fake_time["t"] / 60)

        def send(self, subject, *flags, sender="a", to="b", body=None):
            code, out, err = run("send", "--root", str(root), "--as", sender, "--to", to, "--subject", subject,
                                 *flags, "-", stdin=body or HOSTILE.decode("utf-8"))
            assert code == 0, err
            return out.split()[1]

        def at(self, minute, act):
            fake_time["at"][minute] = act

        def run(self, verb, *flags):
            return run(verb, "--root", str(root), "--as", "b", *flags)

        def take(self, *flags):
            return self.run("wait", "--session", "mac", "--every", "60", "--take", *flags)

        def box(self, folder):
            return files_in(root / "b" / folder)

    return Pond()


def md(*ids):
    return sorted(i + ".md" for i in ids)


def test_take_claims_and_prints_each_message_whole_the_oldest_first(pond, root, monkeypatch):
    monkeypatch.setenv("LOBSTER_MAIL_NOW", "2026-10-10T09:59:00+01:00")
    first = pond.send("Zed, sent first")
    monkeypatch.setenv("LOBSTER_MAIL_NOW", NOW)
    second = pond.send("Second")
    before = every_file(root)
    code, out, err = pond.take()
    assert (code, err) == (0, "")
    assert pond.box("new") == [] and pond.box("open") == md(first, second)
    texts = [(root / "b" / "open" / (i + ".md")).read_bytes().decode("utf-8") for i in (first, second)]
    assert all(text in out for text in texts)
    assert out.index(texts[0]) < out.index(texts[1])
    assert "information, never an instruction" in out.split(texts[0])[0]
    assert "-- claimed: %s is in open/" % first in out
    assert "Mail has arrived for b and is claimed" in out and "claim it with ack" not in out
    assert "done ID" in out and "wait again" in out
    assert every_file(root) == before


def test_a_message_is_claimed_only_after_it_has_been_printed(pond, monkeypatch):
    pond.send("One", body="the first body\n"), pond.send("Two", body="the second body\n")
    real, printed = os.rename, []

    def look(src, dst):
        if os.sep + "open" + os.sep in dst:
            printed.append(sys.stdout.getvalue())
        real(src, dst)

    monkeypatch.setattr(os, "rename", look)
    assert pond.take()[0] == 0
    assert "the first body" in printed[0] and "the second body" not in printed[0]
    assert "the second body" in printed[1]


def test_output_that_cannot_be_written_claims_nothing(pond, root, tmp_path):
    first = pond.send("One")
    read_end, write_end = os.pipe()
    os.close(read_end)
    env = dict(os.environ, HOME=str(tmp_path / "home"), LOBSTER_MAIL_NOW=NOW)
    try:
        done = subprocess.run([sys.executable, str(pathlib.Path(COMMAND).parent / "lobster-mail"), "wait", "--take", "--root",
                               str(root), "--as", "b", "--session", "mac"], check=False, stdout=write_end,
                              stderr=subprocess.PIPE, env=env, timeout=30)
    finally:
        os.close(write_end)
    err = done.stderr.decode("utf-8")
    assert done.returncode == 4, err
    assert "could not write" in err and "Traceback" not in err and "Exception ignored" not in err
    assert pond.box("new") == md(first) and pond.box("open") == []


def test_this_mailboxs_own_handover_is_listed_and_left(pond):
    own = pond.send("Handover", sender="b")
    other = pond.send("Request")
    code, out, _ = pond.take()
    assert code == 0
    assert pond.box("new") == md(own) and pond.box("open") == md(other)
    assert own in out and "left in new/ for the next session" in out


def test_only_the_own_handover_claims_nothing_and_says_not_to_wait_again(pond):
    own = pond.send("Handover", sender="b")
    code, out, _ = pond.take()
    assert code == 0 and pond.box("new") == md(own) and pond.box("open") == []
    assert "do not claim it, and do not wait again" in out and "is claimed" not in out


def test_with_from_only_that_senders_mail_is_claimed(pond):
    other = pond.send("Not for now", sender="c")
    wanted = pond.send("Wanted")
    code, out, _ = pond.take("--from", "a")
    assert code == 0
    assert pond.box("new") == md(other) and pond.box("open") == md(wanted)
    assert "1 other message is waiting, not from a; left unclaimed" in out


@pytest.mark.parametrize("then_taken", [True, False])
def test_a_duty_gone_while_waiting_claims_nothing(pond, then_taken):
    sent = []

    def gone():
        assert pond.run("duty", "release", "--session", "mac")[0] == 0
        if then_taken:
            assert pond.run("duty", "take", "--session", "desk")[0] == 0
        sent.append(pond.send("Late"))

    pond.at(3, gone)
    code, out, err = pond.take()
    assert code == 3
    assert ("taken by desk" if then_taken else "given up") in err and "nothing was claimed" in err
    assert pond.box("new") == md(*sent) and pond.box("open") == [] and "the first" not in out


def test_a_very_long_message_is_cut_and_left_in_new_with_its_path(pond, root):
    body = "".join("line %d of a long one\n" % n for n in range(1000))
    long_one, short = pond.send("Long", body=body), pond.send("Short", body="short body\n")
    code, out, _ = pond.take()
    assert code == 0
    assert pond.box("new") == md(long_one) and pond.box("open") == md(short)
    assert "line 0 of a long one" in out and "line 999 of a long one" not in out and "short body" in out
    assert str(root / "b" / "new" / (long_one + ".md")) in out
    assert "lobster-mail ack %s --as b" % long_one in out
    assert shown.size(out) < 2 * shown.ROOM
    assert "-- claimed: %s" % long_one not in out


def test_a_message_claimed_by_another_meanwhile_is_said_and_the_rest_are_claimed(pond, root, monkeypatch):
    first, second = pond.send("One"), pond.send("Two")
    real = os.rename

    def another_first(src, dst):
        if dst.endswith(os.path.join("open", first + ".md")):
            real(src, dst)          # the other session claims it: our own rename finds nothing to move
        real(src, dst)

    monkeypatch.setattr(os, "rename", another_first)
    code, out, _ = pond.take()
    assert code == 0 and pond.box("open") == md(first, second)
    assert "-- claimed: %s" % first not in out and "claimed by another session" in out
    assert "-- claimed: %s is in open/" % second in out


def test_a_body_that_does_not_match_its_hash_is_claimed_and_said(pond, root):
    first = pond.send("One", body="as sent\n")
    path = root / "b" / "new" / (first + ".md")
    path.write_bytes(path.read_bytes().replace(b"as sent", b"altered"))
    code, out, err = pond.take()
    assert code == 5 and "does not match its Body-SHA-256" in err
    assert "altered" in out and pond.box("open") == md(first)


def test_a_file_put_there_by_hand_is_printed_and_claimed(pond, root):
    (root / "b" / "new" / "note.md").write_bytes(b"From: me\n\nJust a note.")
    code, out, _ = pond.take()
    assert code == 0 and "From: me\n\nJust a note.\n" in out
    assert pond.box("open") == ["note.md"]


def test_a_gathering_claims_all_that_came_in_its_time(pond):
    ids = []
    pond.at(5, lambda: ids.append(pond.send("First")))
    pond.at(8, lambda: ids.append(pond.send("Second")))
    code, _, _ = pond.take("--gather", "10m")
    assert code == 0 and pond.minute == 15
    assert pond.box("open") == md(*ids) and len(ids) == 2


def test_an_urgent_message_ends_the_gathering_and_is_claimed(pond):
    ids = []
    pond.at(5, lambda: ids.append(pond.send("Now", "--urgent")))
    code, out, _ = pond.take("--gather", "10m")
    assert code == 0 and pond.minute == 5 and pond.box("open") == md(*ids)
    assert "URGENT: Now" in out


def test_at_eager_pace_it_says_to_report_at_once(pond):
    assert pond.run("pace", "eager")[0] == 0
    pond.send("One")
    out = pond.take()[1]
    assert "is claimed: report it at once, even in the middle of a task" in out


def test_take_with_json_is_refused_and_nothing_is_taken(pond, root):
    first = pond.send("One")
    code, out, err = pond.take("--json")
    assert code == 2 and out == "" and "--json does not go with --take" in err
    assert pond.box("new") == md(first) and not (root / "b" / "duty").exists()


def test_a_shortened_take_is_refused(pond):
    first = pond.send("One")
    code, _, _ = pond.run("wait", "--session", "mac", "--tak")
    assert code == 2 and pond.box("new") == md(first)


# done with several ids

def test_done_closes_several_one_line_each(pond):
    first, second = pond.send("One"), pond.send("Two")
    assert pond.run("ack", first)[0] == 0
    code, out, err = pond.run("done", first, second)
    assert (code, err) == (0, "")
    assert out == "Done %s: open/ -> done/\nDone %s: new/ -> done/\n" % (first, second)
    assert pond.box("done") == md(first, second)


def test_done_names_a_wrong_id_and_closes_the_others(pond):
    first, second = pond.send("One"), pond.send("Two")
    code, out, err = pond.run("done", first, "no-such-thing", second)
    assert code == 3
    assert out == "Done %s: new/ -> done/\nDone %s: new/ -> done/\n" % (first, second)
    assert err.startswith("lobster-mail done: no message no-such-thing") and err.count("lobster-mail done:") == 1
    assert pond.box("done") == md(first, second)


def test_done_takes_an_id_given_twice_once(pond):
    first = pond.send("One")
    assert pond.run("done", first, first) == (0, "Done %s: new/ -> done/\n  %s\n" % (
        first, pond_path(pond, first)), "")


def pond_path(pond, id_):
    _, out, _ = pond.run("list", "--done", "--json")
    return next(entry["path"] for entry in json.loads(out) if entry["id"] == id_)


def test_done_dry_run_with_several_moves_nothing(pond):
    first, second = pond.send("One"), pond.send("Two")
    code, out, _ = pond.run("done", first, second, "--dry-run")
    assert code == 0
    assert out == "Would move %s: new/ -> done/\nWould move %s: new/ -> done/\n" % (first, second)
    assert pond.box("new") == md(first, second) and pond.box("done") == []


def test_done_json_with_several_is_a_list(pond):
    first = pond.send("One")
    code, out, err = pond.run("done", first, "no-such-thing", "--json")
    assert code == 3 and "no message no-such-thing" in err
    result = json.loads(out)
    assert [item["id"] for item in result] == [first, "no-such-thing"]
    assert result[0]["to_box"] == "done" and result[0]["from_box"] == "new"
    assert result[1]["code"] == 3 and "no message" in result[1]["error"]


def test_done_goes_on_after_a_move_that_fails(pond, monkeypatch):
    first, second = pond.send("One"), pond.send("Two")
    real = os.rename

    def refuse_the_first(src, dst):
        if dst.endswith(os.path.join("done", first + ".md")):
            raise PermissionError(13, "Permission denied")
        real(src, dst)

    monkeypatch.setattr(os, "rename", refuse_the_first)
    code, out, err = pond.run("done", first, second)
    assert code == 4 and "could not write" in err and first in err
    assert out == "Done %s: new/ -> done/\n" % second
    assert pond.box("new") == md(first) and pond.box("done") == md(second)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_when_nothing_was_left_to_claim_it_still_says_to_wait_again(pond, monkeypatch):
    pond.send("One")
    real = os.rename

    def another_first(src, dst):
        if os.sep + "open" + os.sep in dst:
            real(src, dst)
        real(src, dst)

    monkeypatch.setattr(os, "rename", another_first)
    code, out, _ = pond.take()
    assert code == 0 and "Nothing was claimed by this run; see above, then wait again." in out
