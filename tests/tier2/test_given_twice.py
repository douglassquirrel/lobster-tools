"""An option that takes one value is refused when given twice, in lobster-mail and request (Request 26;
PLAN.md "An option given twice is refused")."""
import pytest
from request_helpers import call

from lobstertools import request

TO_TWICE = "--to is given twice; one send goes to one mailbox: send once to each"

waiting = pytest.mark.xfail(strict=True, reason="waiting for the code")


def snapshot(root):
    return {str(p.relative_to(root)): (p.read_bytes() if p.is_file() else "folder")
            for p in sorted(root.rglob("*"))}


@pytest.fixture
def three(run, root, two):
    code, _, err = run("init", "c", "--root", str(root))
    assert code == 0, err
    return two


@waiting
@pytest.mark.parametrize("tos", [
    ["--to", "b", "--to", "c"],
    ["--to=b", "--to=c"],
    ["--to", "b", "--to=c"],
    ["--to", "b", "--to", "b"],
])
@pytest.mark.parametrize("extra", [[], ["--dry-run"]])
def test_send_with_a_second_to_is_refused_and_writes_nothing(run, root, three, tos, extra):
    before = snapshot(root)
    code, out, err = run("send", "--as", "a", *tos, "--subject", "Hello", str(three),
                         "--root", str(root), *extra)
    assert (code, out) == (2, "")
    assert err.startswith("usage: lobster-mail send ")
    assert err.endswith("lobster-mail send: error: %s\n" % TO_TWICE)
    assert snapshot(root) == before


@waiting
def test_any_other_option_given_twice_is_refused_by_name(run, root, three):
    code, out, err = run("send", "--as", "a", "--to", "b", "--subject", "One", "--subject", "Two",
                         str(three), "--root", str(root))
    assert (code, out) == (2, "")
    assert err.endswith("lobster-mail send: error: --subject is given twice; give it once\n")
    code, _, err = run("check", "--as", "a", "--as", "b", "--root", str(root))
    assert code == 2 and err.endswith("lobster-mail check: error: --as is given twice; give it once\n")
    code, _, err = run("check", "--as", "a", "--root", str(root), "--root", str(root))
    assert code == 2 and err.endswith("error: --root is given twice; give it once\n")


@waiting
def test_reply_with_a_second_subject_is_refused(run, root, three):
    code, out, err = run("send", "--as", "a", "--to", "b", "--subject", "Hello", "-", "--json",
                         "--root", str(root), stdin="hi\n")
    assert code == 0, err
    id_ = __import__("json").loads(out)["id"]
    before = snapshot(root)
    code, out, err = run("reply", "--as", "b", id_, "-", "--subject", "x", "--subject", "y",
                         "--root", str(root), stdin="ok\n")
    assert (code, out) == (2, "")
    assert err.endswith("lobster-mail reply: error: --subject is given twice; give it once\n")
    assert snapshot(root) == before


@waiting
def test_request_new_with_a_second_to_is_refused_and_writes_nothing(world):
    before = world.requests()
    code, out, err = world.rq("new", "--to", "b", "--to", "c", "--title", "A tool")
    assert (code, out) == (2, "")
    assert err.endswith("request new: error: %s\n" % TO_TWICE)
    assert world.requests() == before


@waiting
def test_request_list_with_a_second_for_is_refused(world):
    code, out, err = call(request, ["list", "--all", "--for", "a", "--for", "b",
                                    "--root", str(world.root)])
    assert (code, out) == (2, "")
    assert err.endswith("request list: error: --for is given twice; give it once\n")


def test_options_meant_to_be_repeated_and_flags_twice_are_as_before(run, root, three):
    code, _, err = run("checkin", "--as", "b", "--session", "desk", "--from", "a", "--from", "c",
                       "--root", str(root))
    assert code == 5 and "No new mail from a or c for b" in err
    code, _, err = run("check", "--as", "b", "--json", "--json", "--root", str(root))
    assert (code, err) == (0, "")


def test_one_to_is_as_before(run, root, three):
    code, out, err = run("send", "--as", "a", "--to", "c", "--subject", "Hello", str(three),
                         "--root", str(root))
    assert (code, err) == (0, "")
    assert out.startswith("Sent ") and " to c\n" in out
