"""secrets after gardener's Request 145 (read whole, 29 December 2026): mends 1-3, 5 and 8 of the first piece."""
import contextlib
import fcntl
import os

import pytest
from secrets_helpers import mode

from lobstertools import secrets

XFAIL = pytest.mark.xfail(strict=True, reason="waiting for the code")
SET = "export G_ID='keep-me'\nexport G_TOKEN=''\n"


@XFAIL
@pytest.mark.parametrize("verb", ["check", "run"])
def test_need_given_twice_looks_at_both(vault, capfd, verb):
    vault.make("one", "export A=''\nexport B='value-of-b'\n")
    tail = ("--", "/bin/echo", "ran") if verb == "run" else ()
    code, out, err = vault.run(verb, "one", "--need", "A", "--need", "B", *vault.r, *tail)
    assert code == (125 if verb == "run" else 1)
    assert "A" in out + err and "empty" in out + err
    assert "ran" not in capfd.readouterr().out


@XFAIL
@pytest.mark.parametrize("argv", [("check", "one", "--root", "x", "--root", "y"),
                                  ("set", "one", "A", "--min-length", "1", "--min-length", "2")])
def test_an_option_of_one_value_given_twice_is_refused(vault, argv):
    code, _out, err = vault.run(*argv)
    assert code == 2 and "is given twice" in err


@XFAIL
def test_a_shortened_flag_is_refused(vault, capfd):
    vault.make("one", "export A='value-of-a'\n")
    code, _out, err = vault.run("run", "one", "--no-m", *vault.r, "--", "/bin/echo", "ran")
    assert code == 125 and "--no-m" in err
    assert "ran" not in capfd.readouterr().out


@XFAIL
def test_set_keeps_a_key_that_was_set_while_the_question_was_open(vault):
    folder = vault.make("google", SET)

    def ask(_prompt):
        assert vault.run("set", "google", "G_ID", "--stdin", *vault.r, stdin=b"signed-in-meanwhile")[0] == 0
        return "typed-value"

    code, _out, err = vault.run("set", "google", "G_TOKEN", *vault.r, tty=True, ask=ask)
    assert (code, err) == (0, "")
    assert (folder / "env.sh").read_text() == (secrets.env_line("G_ID", "signed-in-meanwhile")
                                               + secrets.env_line("G_TOKEN", "typed-value"))


@XFAIL
def test_set_says_what_the_value_was_just_before_it_wrote(vault):
    folder = vault.make("google", SET)

    def ask(_prompt):
        (folder / "env.sh").write_text("export G_ID='keep-me'\nexport G_TOKEN='abc'\n")
        return "typed-value"

    out = vault.run("set", "google", "G_TOKEN", *vault.r, tty=True, ask=ask)[1]
    assert out == "G_TOKEN set in google (replaced, 11 characters; was 3)\n"


@XFAIL
def test_set_holds_a_lock_on_the_sets_folder_while_it_writes(vault, monkeypatch):
    folder = vault.make("google", SET)
    real, seen = secrets.write_env, []

    def write(target, text):
        other = os.open(folder, os.O_RDONLY)
        try:
            with contextlib.suppress(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                seen.append("free")
        finally:
            os.close(other)
        real(target, text)
        seen.append("written")

    monkeypatch.setattr(secrets, "write_env", write)
    assert vault.run("set", "google", "G_ID", "--stdin", *vault.r, stdin=b"v")[0] == 0
    assert seen == ["written"]


@XFAIL
@pytest.mark.parametrize("linked", ["folder", "file"])
def test_a_set_that_is_a_link_into_a_git_tree_is_unsafe(vault, linked):
    repo = vault.tmp / "repo"
    (repo / ".git").mkdir(parents=True)
    real = vault.make("kept", "export A='value-of-a'\n")
    if linked == "folder":
        os.rename(real, repo / "bank")
        os.symlink(repo / "bank", vault.root / "bank")
    else:
        os.rename(real / "env.sh", repo / "env.sh")
        os.symlink(repo / "env.sh", real / "env.sh")
    name = "bank" if linked == "folder" else "kept"
    code, out, _err = vault.run("check", name, *vault.r)
    assert code == 6
    assert "inside the git working tree %s" % os.path.realpath(repo) in out


LONG = (b"12345678", b"12345678:abcdef")


@pytest.mark.parametrize("text, shown", [
    pytest.param(b"key=12345678:abcdef end", b"key=[secret] end", marks=XFAIL),
    (b"id=12345678 end", b"id=[secret] end"),
    (b"id=12345678:abcx", b"id=[secret]:abcx"),
    pytest.param(b"12345678:abcdef12345678", b"[secret][secret]", marks=XFAIL)])
def test_a_secret_that_begins_another_never_shows_its_end(text, shown):
    for cut in range(len(text) + 1):
        masker = secrets.Masker(LONG)
        assert masker.feed(text[:cut]) + masker.feed(text[cut:]) + masker.flush() == shown, cut
    masker = secrets.Masker(LONG)
    assert b"".join(masker.feed(bytes([b])) for b in text) + masker.flush() == shown


@XFAIL
def test_two_secrets_that_overlap_are_masked_whole():
    masker = secrets.Masker((b"abcdefgh", b"efghijklmnop"))
    assert masker.feed(b"<abcdefghijklmnop>") + masker.flush() == b"<[secret]>"


BREAKS = ["\x0c", "\x0b", "\x85", "\u2028", "\u2029", "\x1c"]


@XFAIL
@pytest.mark.parametrize("odd", BREAKS)
def test_a_value_with_a_character_only_python_calls_a_line_break_leaves_the_set_readable(vault, odd):
    folder = vault.make("google", SET)
    assert vault.run("set", "google", "G_ID", "--stdin", *vault.r, stdin=("a%sb" % odd).encode())[0] == 0
    assert vault.run("check", "google", "--need", "G_ID", *vault.r)[0] == 0
    assert {e.name: e.value for e in secrets.parse_env((folder / "env.sh").read_bytes().decode())}["G_ID"] == "a%sb" % odd


@XFAIL
def test_set_reads_the_new_text_back_before_it_replaces_the_file(vault, monkeypatch):
    folder = vault.make("google", SET)
    monkeypatch.setattr(secrets, "env_line", lambda name, value: "not a line\n")
    code, _out, err = vault.run("set", "google", "G_ID", "--stdin", *vault.r, stdin=b"v")
    assert code == 3 and "nothing changed" in err
    assert (folder / "env.sh").read_text() == SET and mode(folder / "env.sh") == 0o600
