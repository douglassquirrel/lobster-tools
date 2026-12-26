"""status --waiting-for: the status says whom the session waits for, as names, in words and in the
JSON (PLAN.md "`status` records whom a session is waiting for", Request 95)."""
import json

import pytest

SET = "2026-10-10T09:00:00Z"


def take(run, root):
    code, _, err = run("duty", "take", "--as", "b", "--session", "desk", "--root", str(root))
    assert code == 0, err


def a_is_there(run, root):
    """Put a on duty, so that waiting for it has nothing more to say (test_duty_note.py)."""
    code, _, err = run("duty", "take", "--as", "a", "--session", "s", "--root", str(root))
    assert code == 0, err


def status(run, root, *argv):
    return run("status", "--as", "b", "--root", str(root), *argv)


def waiting(run, root, *argv):
    return status(run, root, "--session", "desk", *argv)


def reported(run, root):
    return json.loads(status(run, root, "--json")[1])["reported"]


def duty_files(root):
    folder = root / "b" / "duty"
    return {p.name: p.read_bytes() for p in folder.iterdir()} if folder.exists() else None


@pytest.fixture
def four(run, root, two):
    """Mailboxes a and b (from `two`) and c and d."""
    for name in ("c", "d"):
        code, _, err = run("init", name, "--root", str(root))
        assert code == 0, err


def test_one_project_is_named_in_the_text_and_in_the_list(run, root, two):
    take(run, root)
    a_is_there(run, root)
    code, out, err = waiting(run, root, "--waiting-for", "a", "which spoon")
    assert (code, err) == (0, "")
    assert out == 'Status for b set by desk at %s: "waiting for a: which spoon"\n' % SET
    assert reported(run, root) == {"status": "waiting for a: which spoon", "set": SET,
                                   "until": None, "waiting_for": ["a"]}
    assert status(run, root)[1] == ('Status for b: "waiting for a: which spoon", set by desk at '
                                    '%s\n' % SET)


def test_the_user_and_a_project_together_in_the_order_given(run, root, two):
    take(run, root)
    a_is_there(run, root)
    code, out, _ = waiting(run, root, "--waiting-for", "user", "--waiting-for", "a",
                           "which spoon", "--json")
    assert code == 0
    assert json.loads(out) == {
        "mailbox": "b", "holder": "desk", "action": "set",
        "reported": {"status": "waiting for user and a: which spoon", "set": SET, "until": None,
                     "waiting_for": ["user", "a"]}}
    waiting(run, root, "--waiting-for", "a", "--waiting-for", "user", "which spoon")
    assert reported(run, root)["waiting_for"] == ["a", "user"]
    assert reported(run, root)["status"] == "waiting for a and user: which spoon"


def test_three_names_read_as_a_list_in_words(run, root, four):
    take(run, root)
    waiting(run, root, "--waiting-for", "a", "--waiting-for", "user", "--waiting-for", "d", "x")
    assert reported(run, root)["status"] == "waiting for a, user and d: x"
    assert reported(run, root)["waiting_for"] == ["a", "user", "d"]


def test_the_same_name_twice_counts_once(run, root, two):
    take(run, root)
    waiting(run, root, "--waiting-for", "a", "--waiting-for", "user", "--waiting-for", "a", "x")
    assert reported(run, root)["waiting_for"] == ["a", "user"]
    assert reported(run, root)["status"] == "waiting for a and user: x"


def test_with_until_and_in_the_text_form_of_duty_status(run, root, two):
    take(run, root)
    waiting(run, root, "--waiting-for", "a", "--until", "2026-10-10T10:30:00Z", "which spoon")
    assert reported(run, root)["until"] == "2026-10-10T10:30:00Z"
    _, out, _ = run("duty", "status", "--as", "b", "--root", str(root))
    assert out == ("b: on duty desk since %s; last beat %s (fresh, 0 minutes ago); reporting "
                   '"waiting for a: which spoon" since %s (until 2026-10-10T10:30:00Z)\n'
                   % (SET, SET, SET))


def test_a_name_with_no_mailbox_is_refused_and_nothing_changes(run, root, two):
    take(run, root)
    waiting(run, root, "dreaming")
    before = duty_files(root)
    code, out, err = waiting(run, root, "--waiting-for", "a", "--waiting-for", "ghost", "x")
    assert (code, out) == (2, "")
    assert err == ("lobster-mail status: --waiting-for 'ghost' is not a mailbox under %s; name a "
                   "mailbox that exists, or user\n" % root)
    assert duty_files(root) == before


def test_the_mailboxs_own_name_is_refused_and_nothing_changes(run, root, two):
    take(run, root)
    before = duty_files(root)
    code, out, err = waiting(run, root, "--waiting-for", "b", "x")
    assert (code, out) == (2, "")
    assert err == ("lobster-mail status: --waiting-for b is this mailbox itself; name another "
                   "mailbox, or user\n")
    assert duty_files(root) == before


def test_a_name_that_is_not_a_plain_folder_name_is_refused(run, root, two):
    take(run, root)
    before = duty_files(root)
    for name in ("../a", "a/b", ".a", ""):
        code, out, err = waiting(run, root, "--waiting-for", name, "x")
        assert (code, out) == (2, ""), name
        assert "--waiting-for %r is not a plain folder name" % name in err, name
    assert duty_files(root) == before


def test_waiting_for_goes_with_a_status_to_set_not_with_clear_or_nothing(run, root, two):
    take(run, root)
    waiting(run, root, "dreaming")
    before = duty_files(root)
    for argv in (["--waiting-for", "a", "--clear"], ["--waiting-for", "a"]):
        code, out, err = waiting(run, root, *argv)
        assert (code, out) == (2, ""), argv
        assert err == "lobster-mail status: --waiting-for goes with a status to set\n", argv
    code, out, err = waiting(run, root, "--waiting-for", "a", "x", "--clear")
    assert (code, out) == (2, "")
    assert err == "lobster-mail status: give a status or --clear, not both\n"
    assert duty_files(root) == before


def test_the_flag_cannot_be_shortened(run, root, two):
    take(run, root)
    before = duty_files(root)
    code, out, err = waiting(run, root, "--waiting", "a", "x")
    assert (code, out) == (2, "")
    assert "unrecognized arguments" in err
    assert duty_files(root) == before


def test_a_session_not_on_duty_is_refused_as_before(run, root, two):
    code, out, err = waiting(run, root, "--waiting-for", "a", "x")
    assert (code, out) == (3, "")
    assert err == ("lobster-mail status: nobody is on duty for b; only the session on duty may "
                   "set or clear its status\n")
    assert duty_files(root) is None


def test_sixty_characters_in_all_is_allowed_and_sixty_one_refused(run, root, two):
    take(run, root)
    prefix = "waiting for a: "
    assert len(prefix) == 15
    code, _, err = waiting(run, root, "--waiting-for", "a", "x" * 45)
    assert (code, err) == (0, "")
    assert len(reported(run, root)["status"]) == 60
    before = duty_files(root)
    code, out, err = waiting(run, root, "--waiting-for", "a", "x" * 46)
    assert (code, out) == (2, "")
    assert err == ("lobster-mail status: the status must be one line of 1 to 60 characters; this "
                   "one has 61 (the words saying whom it waits for take 15)\n")
    assert duty_files(root) == before


def test_the_old_text_form_reads_as_waiting_for_the_user(run, root, two):
    take(run, root)
    waiting(run, root, "waiting for user: which spoon")
    assert reported(run, root) == {"status": "waiting for user: which spoon", "set": SET,
                                   "until": None, "waiting_for": ["user"]}
    waiting(run, root, "Waiting for user: which spoon")
    assert reported(run, root)["waiting_for"] == []


def test_a_plain_status_after_a_waiting_one_drops_the_names(run, root, two):
    take(run, root)
    waiting(run, root, "--waiting-for", "a", "which spoon")
    waiting(run, root, "dreaming")
    assert reported(run, root) == {"status": "dreaming", "set": SET, "until": None,
                                   "waiting_for": []}


def test_clearing_leaves_no_names(run, root, two):
    take(run, root)
    waiting(run, root, "--waiting-for", "a", "which spoon")
    code, out, _ = waiting(run, root, "--clear", "--json")
    assert code == 0 and json.loads(out)["reported"] is None
    assert reported(run, root) is None


def test_a_status_file_written_before_this_change_reads_as_an_empty_list(run, root, two):
    take(run, root)
    (root / "b" / "duty" / "status").write_text(
        json.dumps({"status": "dreaming", "set": SET, "until": None}) + "\n")
    assert reported(run, root) == {"status": "dreaming", "set": SET, "until": None,
                                   "waiting_for": []}
    (root / "b" / "duty" / "status").write_text(
        json.dumps({"status": "waiting for user: x", "set": SET, "until": None}) + "\n")
    assert reported(run, root)["waiting_for"] == ["user"]


def test_a_stored_list_that_is_not_a_list_of_names_is_not_a_status(run, root, two):
    take(run, root)
    for bad in ("a", [1], {"a": 1}, None):
        (root / "b" / "duty" / "status").write_text(
            json.dumps({"status": "x", "set": SET, "until": None, "waiting_for": bad}) + "\n")
        code, _, err = status(run, root)
        assert code == 5, bad
        assert "is not a status" in err, bad


def test_duty_status_all_json_with_a_mixture(run, root, four):
    for name, session in (("a", "one"), ("c", "two")):
        code, _, err = run("duty", "take", "--as", name, "--session", session, "--root",
                           str(root))
        assert code == 0, err
    take(run, root)
    run("status", "--as", "a", "--session", "one", "--waiting-for", "user", "--waiting-for", "b",
        "--root", str(root), "x")
    run("status", "--as", "c", "--session", "two", "--root", str(root), "plain")
    waiting(run, root, "waiting for user: old")
    code, out, _ = run("duty", "status", "--all", "--json", "--root", str(root))
    assert code == 0
    got = {e["mailbox"]: e["reported"] for e in json.loads(out)["mailboxes"]}
    assert got["a"]["waiting_for"] == ["user", "b"]
    assert got["b"]["waiting_for"] == ["user"]
    assert got["c"]["waiting_for"] == []
    assert got["d"] is None


def test_a_session_taking_up_the_duty_is_told_the_status_with_the_names(run, root, two):
    code, _, _ = run("duty", "take", "--as", "b", "--session", "mac", "--root", str(root))
    assert code == 0
    run("status", "--as", "b", "--session", "mac", "--waiting-for", "user", "--waiting-for", "a",
        "--root", str(root), "which spoon")
    code, out, _ = run("duty", "take", "--as", "b", "--session", "mac", "--json", "--root",
                       str(root))
    assert code == 0
    assert json.loads(out)["reported"]["waiting_for"] == ["user", "a"]
    _, out, _ = run("duty", "take", "--as", "b", "--session", "mac", "--root", str(root))
    assert 'It carries the status "waiting for user and a: which spoon"' in out


def test_hostile_text_with_names_is_stored_as_given(run, root, two):
    take(run, root)
    text = "q \"x\" $(y) `z` \\ é 日"
    waiting(run, root, "--waiting-for", "a", text)
    assert reported(run, root)["status"] == "waiting for a: " + text
    assert reported(run, root)["waiting_for"] == ["a"]


def test_no_verb_takes_a_shortened_flag(run, root, two):
    for argv in (["check", "--as", "a", "--jso"], ["pace", "--as", "a", "--js"],
                 ["duty", "status", "--as", "a", "--js"]):
        code, out, err = run(*argv, "--root", str(root))
        assert (code, out) == (2, ""), argv
        assert "unrecognized arguments" in err, argv
