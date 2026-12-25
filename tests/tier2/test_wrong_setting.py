"""One wrong line in ~/.lobster-tools.conf stops nobody who does not need the file: a root given by its flag or its variable
is used without reading it."""
import os

import pytest

from lobstertools import mail

WRONG = [b"a stray word\n", b"\xff\xfe\n"]


@pytest.fixture(params=WRONG, ids=["a stray word", "not text"])
def wrong(request, run, two, tmp_path):
    (tmp_path / "home" / ".lobster-tools.conf").write_bytes(request.param)
    return run


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_mail_goes_on_with_the_root_given_by_the_flag(wrong, root):
    at = ("--root", str(root))
    assert wrong("send", *at, "--as", "a", "--to", "b", "--subject", "Hello", "-", stdin="x\n")[0] == 0
    assert wrong("wait", *at, "--as", "b", "--session", "mac", "--timeout", "1")[0] == 0
    code, out, _ = wrong("start", *at, "--as", "b")
    assert code == 0 and "1 new message for b" in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_mail_goes_on_with_the_root_given_by_the_variable(wrong, root, monkeypatch):
    monkeypatch.setenv("LOBSTER_MAIL_ROOT", str(root))
    assert wrong("check", "--as", "b")[0] == 0


def refusal(run):
    code, out, err = run("check", "--as", "b")
    assert (code, out) == (2, "")
    return err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_settings_file_that_is_no_text_is_a_plain_refusal_where_it_is_needed(run, two, tmp_path):
    path = tmp_path / "home" / ".lobster-tools.conf"
    path.write_bytes(b"\xff\n")
    assert refusal(run).startswith("lobster-mail check: %s: 'utf-8' codec can't decode" % path)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_settings_file_that_may_not_be_read_is_a_plain_refusal_where_it_is_needed(run, two, tmp_path):
    path = tmp_path / "home" / ".lobster-tools.conf"
    path.write_text("MAIL_ROOT=/x\n")
    path.chmod(0)
    try:
        assert refusal(run) == "lobster-mail check: %s: Permission denied\n" % path
    finally:
        path.chmod(0o600)


def test_the_flag_wins_over_the_variable_and_the_variable_over_the_file(run, tmp_path, monkeypatch):
    (tmp_path / "home" / ".lobster-tools.conf").write_text("MAIL_ROOT=/file\n")

    class Args:
        root = None

    assert mail.resolve_root(Args) == "/file"
    monkeypatch.setenv("LOBSTER_MAIL_ROOT", "/variable")
    assert mail.resolve_root(Args) == "/variable"
    Args.root = "~/flag"
    assert mail.resolve_root(Args) == os.path.expanduser("~/flag")
