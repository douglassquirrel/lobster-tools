"""request list --all: every request under the mail root, with both sides' state, read only
(PLAN.md "`request list --all`")."""
import json

import pytest
from request_helpers import call

from lobstertools import message, request

waiting = pytest.mark.xfail(strict=True, reason="waiting for the code")


def listing(world, *extra):
    return call(request, ["list", "--all", "--root", str(world.root), *extra])


def as_json(world, *extra):
    code, out, err = listing(world, "--json", *extra)
    assert (code, err) == (0, "")
    return json.loads(out)


def factory(world):
    """a asks b Request 01, b asks c Request 01, c asks a Request 02; b claims a's, answers it and
    marks it done, and a closes the answer; c never claims b's; a claims c's and does not answer;
    c sends an update that names a request but is not one. Listed on 10 October."""
    world.at("2026-10-01T10:00:00+00:00")
    a1 = world.send("a", "b", "Request 01: From a")
    world.at("2026-10-02T10:00:00+00:00")
    b1 = world.send("b", "c", "Request 01: From b")
    world.at("2026-10-03T10:00:00+00:00")
    c2 = world.send("c", "a", "Request 02: From c")
    world.at("2026-10-04T10:00:00+00:00")
    world.move("ack", "b", a1)
    answer = world.reply("b", a1)
    world.move("done", "b", a1)
    world.move("done", "a", answer)
    world.at("2026-10-05T10:00:00+00:00")
    update = world.send("c", "a", "Update on Request 2: more")
    world.move("ack", "a", c2)
    world.at("2026-10-10T10:00:00+00:00")
    return {"a1": a1, "b1": b1, "c2": c2, "answer": answer, "update": update}


@waiting
def test_text_lists_every_request_with_both_sides_and_the_not_counted(world):
    ids = factory(world)
    code, out, err = listing(world)
    assert (code, err) == (0, "")
    assert out == (
        "Requests under %s (3):\n" % world.root
        + "  a  01  to b  2026-10-01  asked: done      asker: closed    -        From a\n"
        + "  b  01  to c  2026-10-02  asked: waiting   asker: sent      8 days   From b\n"
        + "  c  02  to a  2026-10-03  asked: claimed   asker: sent      7 days   From c\n"
        + 'Not counted, named as requests but not "Request N: TITLE" (1):\n'
        + "  %s  from c to a  Update on Request 2: more\n" % ids["update"])


@waiting
def test_json_holds_the_same_items_with_ids_dates_and_replies(world):
    ids = factory(world)
    found = as_json(world)
    assert found["root"] == str(world.root) and found["for"] is None and found["skipped"] == []
    rows = [(r["asker"], r["number"], r["to"], r["title"], r["id"], r["asked"], r["asker_state"],
             r["days"]) for r in found["requests"]]
    assert rows == [
        ("a", 1, "b", "From a", ids["a1"], "done", "closed", None),
        ("b", 1, "c", "From b", ids["b1"], "waiting", "sent", 8),
        ("c", 2, "a", "From c", ids["c2"], "claimed", "sent", 7),
    ]
    first = found["requests"][0]
    assert (first["date"], first["last"]) == ("2026-10-01T10:00:00Z", "2026-10-04T10:00:00Z")
    assert first["replies"] == [{"id": ids["answer"], "from": "b", "date": "2026-10-04T10:00:00Z"}]
    assert found["not_counted"] == [{"id": ids["update"], "from": "c", "to": "a",
                                     "subject": "Update on Request 2: more"}]


@waiting
def test_open_leaves_out_what_is_closed_on_both_sides_and_the_not_counted(world):
    factory(world)
    found = as_json(world, "--open")
    assert [(r["asker"], r["number"]) for r in found["requests"]] == [("b", 1), ("c", 2)]
    assert found["not_counted"] == []
    code, out, _ = listing(world, "--open")
    assert code == 0 and "From a" not in out and "Not counted" not in out


@waiting
def test_for_gives_only_what_one_project_asked_or_was_asked(world):
    ids = factory(world)
    found = as_json(world, "--for", "b")
    assert found["for"] == "b"
    assert [(r["asker"], r["to"]) for r in found["requests"]] == [("a", "b"), ("b", "c")]
    assert found["not_counted"] == []
    found = as_json(world, "--for", "c")
    assert [(r["asker"], r["to"]) for r in found["requests"]] == [("b", "c"), ("c", "a")]
    assert [e["id"] for e in found["not_counted"]] == [ids["update"]]


@waiting
def test_an_answer_not_yet_closed_shows_answered_on_both_sides(world):
    world.at("2026-10-01T10:00:00+00:00")
    asked = world.send("a", "b", "Request 03: Pending")
    world.move("ack", "b", asked)
    world.at("2026-10-06T10:00:00+00:00")
    world.reply("b", asked)
    world.at("2026-10-10T10:00:00+00:00")
    (row,) = as_json(world)["requests"]
    assert (row["asked"], row["asker_state"], row["days"], row["last"]) == (
        "answered", "answered", 4, "2026-10-06T10:00:00Z")


@waiting
def test_done_without_a_reply_stays_open_for_the_asker(world):
    world.at("2026-10-01T10:00:00+00:00")
    asked = world.send("a", "b", "Request 04: Refused in chat")
    world.move("done", "b", asked)
    world.at("2026-10-10T10:00:00+00:00")
    (row,) = as_json(world, "--open")["requests"]
    assert (row["asked"], row["asker_state"], row["days"]) == ("done", "sent", 9)


@waiting
def test_a_request_the_asked_mailbox_holds_no_copy_of_is_missing_there(world):
    headers = {"From": "a", "To": "c", "Date": "2026-10-01T10:00:00Z",
               "Subject": "Request 06: Never delivered", "Id": "2026-10-01-1000-a-request-06",
               "Body-SHA-256": message.body_hash(b"x\n")}
    (world.root / "a" / "sent" / "2026-10-01-1000-a-request-06.md").write_bytes(
        message.render(headers, b"x\n"))
    world.at("2026-10-10T10:00:00+00:00")
    (row,) = as_json(world)["requests"]
    assert (row["asker"], row["to"], row["asked"], row["asker_state"]) == ("a", "c", "missing",
                                                                           "sent")


@waiting
def test_it_changes_nothing_under_the_root(world):
    factory(world)
    (world.root / "half" / "new").mkdir(parents=True)
    before = {str(p.relative_to(world.root)): (p.read_bytes() if p.is_file() else "folder")
              for p in sorted(world.root.rglob("*"))}
    assert listing(world)[0] == 0 and listing(world, "--json", "--open")[0] == 0
    after = {str(p.relative_to(world.root)): (p.read_bytes() if p.is_file() else "folder")
             for p in sorted(world.root.rglob("*"))}
    assert after == before


@waiting
def test_a_folder_that_is_not_a_mailbox_is_skipped_and_named(world):
    (world.root / "half" / "new").mkdir(parents=True)
    (world.root / ".hidden").mkdir()
    assert as_json(world)["skipped"] == ["half"]
    code, out, err = listing(world)
    assert (code, err) == (0, "")
    assert out == "No requests under %s\nNot mailboxes, skipped: half\n" % world.root


@waiting
def test_nothing_found_is_said_for_open_and_for_one_project(world):
    assert listing(world, "--open")[1] == "No open requests under %s\n" % world.root
    assert listing(world, "--for", "b")[1] == "No requests asked by or of b under %s\n" % world.root


@waiting
def test_for_a_name_with_no_mailbox_is_refused_with_exit_3(world):
    code, out, err = listing(world, "--for", "nobody")
    assert (code, out) == (3, "")
    assert err == "request list: no mailbox nobody in %s (lobster-mail init nobody makes one)\n" % (
        world.root)


@waiting
@pytest.mark.parametrize("extra", [["--as", "a"], ["--project", "."], ["--folder", "."]])
def test_all_with_one_projects_options_is_refused_with_exit_2(world, extra):
    code, out, err = listing(world, *extra)
    assert (code, out) == (2, "")
    assert err == ("request list: --all reads every mailbox under the root, so it takes no --as, "
                   "--project or --folder\n")


@waiting
def test_for_without_all_is_refused_with_exit_2(world):
    code, out, err = world.rq("list", "--for", "b")
    assert (code, out) == (2, "")
    assert err == "request list: --for goes with --all\n"


@waiting
def test_a_missing_root_is_refused_with_exit_3(world, tmp_path):
    code, out, err = call(request, ["list", "--all", "--root", str(tmp_path / "none")])
    assert (code, out) == (3, "")
    assert err == ("request list: the mail root %s does not exist (lobster-mail init NAME makes it "
                   "and a first mailbox)\n" % (tmp_path / "none"))


@waiting
def test_a_shortened_flag_is_refused_with_exit_2(world):
    code, out, err = world.rq("list", "--ope")
    assert (code, out) == (2, "")
    assert "unrecognized arguments: --ope" in err
