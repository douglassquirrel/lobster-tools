"""session-check compacted, as Claude Code's SessionStart hook with the matcher "compact" runs it
(Request 49; PLAN.md "`session-check compacted`"). Invented transcripts in a scratch home; no line of a
real transcript is here."""
import contextlib
import hashlib
import io
import json
import os
import pathlib
import subprocess
import sys

import pytest

from lobstertools import check, compacted

ID = "11111111-2222-3333-4444-555555555555"
PRIVATE = "PRIVATE WORDS said in the session"
COMMAND = pathlib.Path(__file__).resolve().parents[2] / "session-check"
FROM_DATA = object()
WHEN = "Compacted at 09:53Z on 4 December 2026, automatically, from 606,632 tokens."


def boundary(timestamp="2026-12-04T09:53:21.923Z", pre=606632):
    return {"parentUuid": None, "isSidechain": False, "type": "system",
            "subtype": "compact_boundary", "content": PRIVATE, "timestamp": timestamp,
            "sessionId": ID,
            "compactMetadata": {"trigger": "auto", "preTokens": pre, "postTokens": 19675}}


def said(text):
    return {"type": "user", "sessionId": ID, "message": {"role": "user", "content": text}}


def expected(when=None):
    return compacted.MESSAGE.format(when=when + "\n" if when else "") + "\n"


class Terminal(io.StringIO):
    """Standard input left at a terminal: never to be read."""

    def isatty(self):
        return True

    def read(self, *args):
        raise AssertionError("standard input at a terminal was read")


class Desk:
    def __init__(self, tmp, home, project, mail_root):
        self.tmp, self.home, self.project, self.mail_root = tmp, home, project, mail_root
        self.folder = home / ".claude" / "projects" / "-invented-garden"

    def transcript(self, *lines, data=None):
        path = self.folder / (ID + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(json.dumps(x) + "\n" for x in lines).encode("utf-8")
        path.write_bytes(text if data is None else data)
        return path

    def hook(self, path):
        return json.dumps({"session_id": ID, "transcript_path": str(path),
                           "cwd": str(self.project), "hook_event_name": "SessionStart",
                           "source": "compact"}).encode("utf-8")

    def run(self, data=None, *argv, stdin=FROM_DATA):
        if stdin is FROM_DATA:
            stdin = io.TextIOWrapper(io.BytesIO(b"" if data is None else data), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        old = sys.stdin
        sys.stdin = stdin
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = check.main(["compacted"] + list(argv))
                except SystemExit as exit_:
                    code = exit_.code if isinstance(exit_.code, int) else 1
        finally:
            sys.stdin = old
        return code, out.getvalue(), err.getvalue()

    def files(self):
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.tmp.rglob("*")) if p.is_file()}


@pytest.fixture
def desk(tmp_path, monkeypatch):
    home, project, mail_root = tmp_path / "home", tmp_path / "garden", tmp_path / "mail"
    for folder in (home / ".claude" / "projects", project, mail_root / "garden" / "new"):
        folder.mkdir(parents=True)
    (project / "lobster.conf").write_text("# invented\nSELF=garden\nMODEL=opus\nEFFORT=high\n",
                                          encoding="utf-8")
    (project / "DIARY.md").write_text("# invented diary\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("LOBSTER_MAIL_ROOT", str(mail_root))
    monkeypatch.chdir(project)
    return Desk(tmp_path, home, project, mail_root)


# What it prints

def test_the_hook_input_naming_a_transcript_with_a_compaction_gives_the_message_and_the_line(desk):
    path = desk.transcript(said("hello"), boundary(), said("after"))
    assert desk.run(desk.hook(path)) == (0, expected(WHEN), "")


def test_the_newest_of_two_compactions_is_described(desk):
    path = desk.transcript(boundary(), said("more"),
                           boundary(timestamp="2026-12-04T21:07:00Z", pre=890001))
    assert desk.run(desk.hook(path)) == (
        0, expected("Compacted at 21:07Z on 4 December 2026, automatically, from 890,001 tokens."),
        "")


def test_a_run_by_hand_at_a_terminal_gives_the_message_alone(desk):
    assert desk.run(stdin=Terminal()) == (0, expected(), "")


def test_no_standard_input_at_all_gives_the_message_alone(desk):
    assert desk.run(stdin=None) == (0, expected(), "")


def test_an_empty_standard_input_gives_the_message_alone(desk):
    code, out, err = desk.run(stdin=io.TextIOWrapper(io.BytesIO(b"")))
    assert (code, out, err) == (0, expected(), "")


@pytest.mark.parametrize("data, fault", [
    (b"not json at all", "the hook's input is not JSON"),
    (b"[1, 2, 3]", "the hook's input is not a JSON object"),
    (b'{"source": "compact"}', "the hook's input names no transcript"),
])
def test_input_that_names_no_transcript_gives_the_message_and_says_why_on_stderr(desk, data, fault):
    assert desk.run(data) == (0, expected(), "session-check compacted: %s\n" % fault)


def test_a_missing_transcript_gives_the_message_and_says_so(desk):
    path = desk.folder / "nowhere.jsonl"
    code, out, err = desk.run(desk.hook(path))
    assert (code, out) == (0, expected())
    assert err.startswith("session-check compacted: the transcript %s cannot be read (" % path)
    assert err.count("\n") == 1


def test_a_folder_named_as_the_transcript_gives_the_message_and_says_so(desk):
    desk.folder.mkdir(parents=True)
    code, out, err = desk.run(desk.hook(desk.folder))
    assert (code, out) == (0, expected())
    assert err.startswith("session-check compacted: the transcript %s cannot be read (" % desk.folder)


def test_a_transcript_with_no_compaction_record_gives_the_message_and_says_so(desk):
    path = desk.transcript(said("hello"), said("compact_boundary, said in passing"))
    assert desk.run(desk.hook(path)) == (
        0, expected(), "session-check compacted: the transcript holds no compaction record\n")


def test_a_damaged_line_is_passed_over_and_counted(desk):
    good = (json.dumps(boundary()) + "\n").encode("utf-8")
    path = desk.transcript(data=good + b'{"subtype": "compact_boundary", oops\n')
    assert desk.run(desk.hook(path)) == (0, expected(WHEN), (
        "session-check compacted: 1 line of the transcript that mentions a compaction is not "
        "JSON; passed over\n"))


def test_anything_unforeseen_still_gives_the_message_and_exit_0(desk, monkeypatch):
    def broken(lines):
        raise RuntimeError("an invented fault")
    monkeypatch.setattr(compacted, "newest_boundary", broken)
    path = desk.transcript(boundary())
    assert desk.run(desk.hook(path)) == (
        0, expected(), "session-check compacted: something went wrong: an invented fault\n")


def test_the_options_of_the_other_verbs_are_ignored(desk):
    path = desk.transcript(boundary())
    assert desk.run(desk.hook(path), "--session", "mac", "--project", "/nowhere",
                    "--conf", "/nowhere/lobster.conf", "--root", "/nowhere", "--as", "x") == (
        0, expected(WHEN), "")


# What it never does

def test_it_writes_nothing(desk):
    path = desk.transcript(said("hello"), boundary())
    before = desk.files()
    desk.run(desk.hook(path))
    desk.run(b"not json")
    desk.run(stdin=Terminal())
    assert desk.files() == before


def test_the_message_names_no_project_model_or_path(desk):
    path = desk.transcript(boundary())
    _, out, _ = desk.run(desk.hook(path))
    for word in ("garden", "opus", "high", ID, str(desk.tmp), PRIVATE, "lobster-tools", "/"):
        assert word not in out


def test_hostile_text_in_the_hook_input_is_never_printed_on_stdout(desk):
    data = json.dumps({"transcript_path": "/x/$HOME/`id`/\"'\\\n</script>/é.jsonl"}).encode("utf-8")
    code, out, err = desk.run(data)
    assert (code, out) == (0, expected())
    assert "</script>" not in out and "$HOME" not in out
    assert "cannot be read" in err


# The command line

def test_the_help_names_the_verb(desk):
    code, out, _ = desk.run(None, "--help")
    assert code == 0
    assert "{start,end,model,compacted,context}" in out
    flat = " ".join(out.split())
    assert "compacted: the message for a session whose conversation has just been compacted" in flat
    assert "For compacted, always 0" in flat


def test_the_file_itself_runs_with_the_hook_input_piped_in(desk):
    path = desk.transcript(boundary())
    done = subprocess.run([sys.executable, str(COMMAND), "compacted"], input=desk.hook(path),
                          check=False, env=dict(os.environ), capture_output=True, timeout=30)
    assert (done.returncode, done.stdout.decode("utf-8"), done.stderr) == (0, expected(WHEN), b"")
