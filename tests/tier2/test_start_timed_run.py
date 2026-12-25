"""`start --project`, the form a SessionStart hook runs, in a run that a timer of the desktop app
started: the mailbox is left for the project's next session."""
import os

import pytest

MARKER = "CLAUDE_CODE_HOST_SCHEDULED_RUN"
HANDOVER = "2026-10-10-0900-b-handover-2026-10-10-08-50z"
LEFT_ALONE = ("lobster-mail start: a timer started this run, so the mailbox of b was left as it is: "
              "no handover or mail claimed, no duty taken.\n")


@pytest.fixture
def handover_for_b(run, root, mail_for_b):
    code, _, err = run("send", "--root", str(root), "--as", "b", "--to", "b", "--subject",
                       "Handover 2026-10-10 08:50Z", "-", stdin="Stopped at step 4; next: step 5.\n")
    assert code == 0, err


@pytest.fixture
def hook(run, root, monkeypatch):
    """The hook's own command, with the marker as given (None: not set)."""
    def _hook(marker):
        if marker is None:
            monkeypatch.delenv(MARKER, raising=False)
        else:
            monkeypatch.setenv(MARKER, marker)
        return run("start", "--project", "/somewhere/b-code", "--root", str(root))
    return _hook


def everything(root):
    """Every folder and file under the root, with each file's bytes and time of change."""
    found = {}
    for folder, _, names in os.walk(str(root)):
        found[folder] = None
        for name in names:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                found[path] = (handle.read(), os.stat(path).st_mtime_ns)
    return found


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_in_a_timed_run_the_handover_still_waits_and_one_line_says_so(hook, root, handover_for_b):
    before = everything(root)
    assert hook("1") == (0, LEFT_ALONE, "")
    assert everything(root) == before
    assert (root / "b" / "new" / (HANDOVER + ".md")).exists()


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("now", ["2026-10-10T10:00:00+01:00", "2026-10-10T14:00:00+01:00"],
                         ids=["fresh", "stale"])
def test_in_a_timed_run_another_sessions_duty_and_status_are_left(hook, run, root, mail_for_b, monkeypatch, now):
    for argv in (["duty", "take"], ["status", "building the count tool"]):
        code, _, err = run(*argv, "--as", "b", "--session", "desk-1", "--root", str(root))
        assert code == 0, err
    before = everything(root)
    monkeypatch.setenv("LOBSTER_MAIL_NOW", now)
    assert hook("1") == (0, LEFT_ALONE, "")
    assert everything(root) == before


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_in_a_timed_run_an_empty_mailbox_gives_the_same_line(hook, two):
    assert hook("1") == (0, LEFT_ALONE, "")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_in_a_timed_run_a_missing_mail_root_is_not_looked_for(hook):
    assert hook("1") == (0, LEFT_ALONE, "")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_start_after_a_timed_one_gets_the_handover(hook, root, handover_for_b):
    assert hook("1")[1] == LEFT_ALONE
    code, out, err = hook(None)
    assert (code, err) == (0, "")
    assert "-- Handover left by the previous session (%s), claimed and closed now:\n" % HANDOVER in out
    assert (root / "b" / "done" / (HANDOVER + ".md")).exists()


@pytest.mark.parametrize("marker", [None, "", "0"])
def test_with_no_marker_or_an_empty_or_0_one_the_handover_is_claimed(hook, root, handover_for_b, marker):
    code, out, err = hook(marker)
    assert (code, err) == (0, "")
    assert "claimed and closed now:" in out and "== What to do now ==" in out
    assert (root / "b" / "done" / (HANDOVER + ".md")).exists()


def test_start_as_typed_in_a_timed_runs_own_shell_is_unchanged(run, root, handover_for_b, monkeypatch):
    monkeypatch.setenv(MARKER, "1")
    code, out, err = run("start", "--as", "b", "--root", str(root))
    assert (code, err) == (0, "")
    assert "claimed and closed now:" in out and "== What to do now ==" in out
    assert (root / "b" / "done" / (HANDOVER + ".md")).exists()
