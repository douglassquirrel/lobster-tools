"""session-check model against invented transcripts in a scratch home (Request 44; PLAN.md
"`session-check model`"). No line of a real transcript is here."""
import contextlib
import hashlib
import io
import json
import os
import pathlib
import subprocess
import sys

import pytest

from lobstertools import check

ID = "11111111-2222-3333-4444-555555555555"
PRIVATE = "PRIVATE WORDS said in the session"
COMMAND = pathlib.Path(__file__).resolve().parents[2] / "session-check"


def reply(name="claude-opus-5-5", effort="high", side=False, session=ID):
    return {"type": "assistant", "isSidechain": side, "sessionId": session, "effort": effort,
            "message": {"model": name, "content": PRIVATE}}


def jsonl(*lines):
    return "".join(json.dumps(x) + "\n" for x in lines).encode("utf-8")


class Desk:
    def __init__(self, tmp, home, project):
        self.tmp, self.home, self.project = tmp, home, project
        self.projects = home / ".claude" / "projects"

    def transcript(self, *lines, folder="-invented-garden", session=ID, data=None):
        path = self.projects / folder / (session + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(jsonl(*lines) if data is None else data)
        return path

    def conf(self, text):
        (self.project / "lobster.conf").write_text(text, encoding="utf-8")

    def run(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = check.main(["model"] + (list(argv) or ["--project", str(self.project)]))
            except SystemExit as exit_:
                code = exit_.code if isinstance(exit_.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def files(self):
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.tmp.rglob("*")) if p.is_file()}


@pytest.fixture
def desk(tmp_path, monkeypatch):
    home, project = tmp_path / "home", tmp_path / "garden"
    (home / ".claude" / "projects").mkdir(parents=True)
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", ID)
    for name in ("LOBSTER_MAIL_ROOT", "LOBSTER_MAIL_AS", "LOBSTER_MAIL_SESSION"):
        monkeypatch.delenv(name, raising=False)
    d = Desk(tmp_path, home, project)
    d.conf("# invented\nKIND=code\nMODEL=opus\nEFFORT=high\n")
    return d


def shows(name, effort, ends, asks="opus at high"):
    return "The transcript shows %s at %s; lobster.conf asks for %s: %s.\n" % (
        name, effort, asks, ends)


def test_the_model_and_effort_asked_for_pass(desk):
    desk.transcript(reply())
    assert desk.run() == (0, shows("claude-opus-5-5", "high", "passes"), "")


def test_a_better_model_and_effort_pass(desk):
    desk.transcript(reply("claude-fable-5-2", "max"))
    assert desk.run() == (0, shows("claude-fable-5-2", "max", "passes"), "")


def test_a_lower_model_is_lower(desk):
    desk.transcript(reply("claude-sonnet-5-5", "max"))
    assert desk.run() == (1, shows("claude-sonnet-5-5", "max", "lower"), "")


def test_a_lower_effort_is_lower(desk):
    desk.transcript(reply("claude-fable-5-2", "medium"))
    assert desk.run() == (1, shows("claude-fable-5-2", "medium", "lower"), "")


def test_a_sidechain_reply_newest_does_not_count(desk):
    desk.transcript(reply(), reply("claude-haiku-5-5", "low", side=True))
    assert desk.run() == (0, shows("claude-opus-5-5", "high", "passes"), "")


def test_a_made_up_model_newest_does_not_count(desk):
    desk.transcript(reply(), reply("<synthetic>"))
    assert desk.run() == (0, shows("claude-opus-5-5", "high", "passes"), "")


def test_a_model_changed_in_mid_session_the_newest_counts(desk):
    desk.transcript(reply("claude-opus-5-5"), reply("claude-haiku-5-5"))
    assert desk.run() == (1, shows("claude-haiku-5-5", "high", "lower"), "")


def test_the_transcript_is_found_in_whichever_folder_holds_it(desk):
    (desk.projects / "-another").mkdir()
    (desk.projects / "a file, not a folder").write_text("x", encoding="utf-8")
    desk.transcript(reply(), folder="-somewhere élse entirely")
    assert desk.run()[0] == 0


def test_a_better_transcript_of_another_session_is_never_read(desk):
    desk.transcript(reply(session="other"), session="99999999-aaaa")
    code, out, err = desk.run()
    assert (code, err) == (3, "")
    assert out == "Cannot tell: no transcript of this session was found in %s.\n" % desk.projects


def test_a_bracketed_ending_in_lobster_conf_is_allowed_for(desk):
    desk.conf("MODEL=opus[1m]\nEFFORT=high\n")
    desk.transcript(reply("claude-opus-5-5[1m]"))
    assert desk.run() == (0, shows("claude-opus-5-5[1m]", "high", "passes", "opus[1m] at high"), "")


def test_conf_names_another_file(desk, tmp_path):
    other = tmp_path / "other conf ✓"
    other.write_text("MODEL=fable\nEFFORT=high\n", encoding="utf-8")
    desk.transcript(reply())
    assert desk.run("--conf", str(other)) == (
        1, shows("claude-opus-5-5", "high", "lower", "fable at high"), "")


def test_the_project_is_the_working_folder_when_not_named(desk, monkeypatch):
    desk.transcript(reply())
    monkeypatch.chdir(desk.project)
    with contextlib.redirect_stdout(io.StringIO()) as out:
        assert check.main(["model"]) == 0
    assert out.getvalue() == shows("claude-opus-5-5", "high", "passes")


def cannot(desk, reason):
    code, out, err = desk.run()
    assert (code, out, err) == (3, "Cannot tell: %s.\n" % reason, "")


def test_no_session_id_in_the_environment(desk, monkeypatch):
    desk.transcript(reply())
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    cannot(desk, "CLAUDE_CODE_SESSION_ID is not set, so this session's transcript cannot be found")


@pytest.mark.parametrize("session", ["../../other", "a/b", "*", "a b", "a\nb", "-x", ".", "é"])
def test_a_session_id_of_another_form_is_refused_before_any_path_is_made(
        desk, monkeypatch, session):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", session)
    cannot(desk, "CLAUDE_CODE_SESSION_ID is not of the form this command knows")


def test_an_empty_session_id_is_not_set(desk, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "")
    cannot(desk, "CLAUDE_CODE_SESSION_ID is not set, so this session's transcript cannot be found")


def test_an_id_with_no_transcript(desk):
    cannot(desk, "no transcript of this session was found in %s" % desk.projects)


def test_no_projects_folder_at_all(desk, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "empty"))
    cannot(desk, "no transcript of this session was found in %s"
           % (tmp_path / "empty" / ".claude" / "projects"))


def test_two_transcripts_of_one_id(desk):
    desk.transcript(reply(), folder="-one")
    desk.transcript(reply(), folder="-two")
    cannot(desk, "2 transcripts of this session were found in %s" % desk.projects)


def test_a_transcript_that_cannot_be_read(desk):
    path = desk.transcript(reply())
    path.chmod(0)
    try:
        cannot(desk, "the transcript could not be read (Permission denied)")
    finally:
        path.chmod(0o600)


def test_an_empty_transcript(desk):
    desk.transcript(data=b"")
    cannot(desk, "the transcript is empty")


def test_no_reply_yet(desk):
    desk.transcript({"type": "user", "sessionId": ID, "message": {"content": PRIVATE}})
    cannot(desk, "the transcript has no reply of the main conversation yet")


def test_a_last_line_cut_short(desk):
    desk.transcript(data=jsonl(reply(), reply())[:-20])
    cannot(desk, "line 2 of the transcript is not JSON")


def test_a_reply_with_no_effort(desk):
    desk.transcript(reply(effort=None))
    cannot(desk, "the newest reply in the transcript is in a form this command does not know "
                 "(no effort)")


def test_a_reply_of_another_session_inside_the_file(desk):
    desk.transcript(reply(session="other"))
    cannot(desk, "the newest reply is of another session")


def test_a_model_with_none_of_the_words(desk):
    desk.transcript(reply("claude-5"))
    cannot(desk, "the transcript's model, claude-5, is not one this command can rank")


def test_a_model_of_odd_characters_is_not_printed(desk):
    desk.transcript(reply("opus " + PRIVATE))
    cannot(desk, "the transcript's model is not one this command can rank")


def test_an_unknown_effort(desk):
    desk.transcript(reply(effort="enormous"))
    cannot(desk, "the transcript's effort, enormous, is not one this command can rank")


def test_an_effort_of_odd_characters_is_not_printed(desk):
    desk.transcript(reply(effort=PRIVATE))
    cannot(desk, "the transcript's effort is not one this command can rank")


def test_no_lobster_conf(desk):
    desk.transcript(reply())
    (desk.project / "lobster.conf").unlink()
    cannot(desk, "there is no %s" % (desk.project / "lobster.conf"))


@pytest.mark.parametrize("text, missing", [
    ("EFFORT=high\n", "MODEL"), ("MODEL=opus\n", "EFFORT"), ("MODEL=\nEFFORT=high\n", "MODEL"),
    ("", "MODEL"), ("#MODEL=opus\nEFFORT=high\n", "MODEL")])
def test_a_lobster_conf_with_no_model_or_no_effort(desk, text, missing):
    desk.transcript(reply())
    desk.conf(text)
    cannot(desk, "%s has no %s line" % (desk.project / "lobster.conf", missing))


@pytest.mark.parametrize("text, reason", [
    ("MODEL=gpt\nEFFORT=high\n", "MODEL, gpt, is not one this command can rank"),
    ("MODEL=opus\nEFFORT=huge\n", "EFFORT, huge, is not one this command can rank")])
def test_a_lobster_conf_whose_model_or_effort_cannot_be_ranked(desk, text, reason):
    desk.transcript(reply())
    desk.conf(text)
    cannot(desk, "%s: %s" % (desk.project / "lobster.conf", reason))


def test_a_quoted_value_in_lobster_conf(desk):
    desk.transcript(reply())
    desk.conf('MODEL="opus"\nEFFORT=\'high\'\n')
    assert desk.run()[0] == 0


def test_a_lobster_conf_that_is_not_key_value_or_not_text(desk):
    desk.transcript(reply())
    desk.conf("MODEL opus\n")
    cannot(desk, "%s could not be read (line 1 of the config file is not KEY=value: 'MODEL opus')"
           % (desk.project / "lobster.conf"))
    (desk.project / "lobster.conf").write_bytes(b"MODEL=\xff\n")
    code, out, err = desk.run()
    assert (code, err) == (3, "")
    assert out.startswith("Cannot tell: %s could not be read (" % (desk.project / "lobster.conf"))


def test_nothing_of_what_was_said_is_printed_and_nothing_is_written(desk):
    desk.transcript(reply(), {"type": "user", "message": {"content": PRIVATE}})
    before = desk.files()
    outcomes = [desk.run(), desk.run("--conf", str(desk.tmp / "missing")), desk.run("--help")]
    desk.transcript(data=jsonl(reply())[:-9])
    outcomes.append(desk.run())
    for code, out, err in outcomes:
        assert PRIVATE not in out + err and "PRIVATE" not in out + err
    desk.transcript(reply(), {"type": "user", "message": {"content": PRIVATE}})
    assert desk.files() == before


def test_a_project_folder_that_does_not_exist_is_a_wrong_argument(desk):
    desk.transcript(reply())
    assert desk.run("--project", str(desk.tmp / "no such")) == (
        2, "", "session-check: the project folder %s does not exist\n" % (desk.tmp / "no such"))


def test_conf_is_for_model_only(desk):
    with contextlib.redirect_stderr(io.StringIO()) as err, pytest.raises(SystemExit) as exit_:
        check.main(["start", "--session", "mac", "--conf", "x"])
    assert exit_.value.code == 2
    assert "--conf is for session-check model only" in err.getvalue()


def test_the_help_names_the_verb_and_its_exit_codes(desk):
    code, out, _ = desk.run("--help")
    assert code == 0
    assert "{start,end,model,compacted,context}" in out
    assert "--conf FILE" in out
    flat = " ".join(out.split())
    assert "0: passes; 1: lower; 3: cannot tell" in flat


def test_the_file_itself_runs(desk):
    desk.transcript(reply("claude-sonnet-5-5"))
    done = subprocess.run([sys.executable, str(COMMAND), "model", "--project", str(desk.project)],
                          check=False, env=dict(os.environ), capture_output=True, text=True,
                          timeout=30)
    assert (done.returncode, done.stdout, done.stderr) == (
        1, shows("claude-sonnet-5-5", "high", "lower"), "")


# CLAUDE_CONFIG_DIR: a second account's own folder (bernstein's Request 154)

def second_account(desk, monkeypatch):
    """The desk's transcripts from now on go to another account's folder, which the variable names."""
    folder = desk.tmp / "second-account"
    (folder / "projects").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
    desk.projects = folder / "projects"
    return folder


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_transcript_is_read_from_the_folder_the_variable_names_and_not_the_usual_one(desk, monkeypatch):
    desk.transcript(reply("claude-haiku-5-5", "low"))
    second_account(desk, monkeypatch)
    desk.transcript(reply())
    assert desk.run() == (0, "The transcript shows claude-opus-5-5 at high; lobster.conf asks for opus at high: passes.\n", "")


@pytest.mark.parametrize("value", [None, ""])
def test_with_the_variable_unset_or_empty_every_line_is_as_before(desk, monkeypatch, value):
    if value is not None:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", value)
    cannot(desk, "no transcript of this session was found in %s" % (desk.home / ".claude" / "projects"))
    desk.transcript(reply())
    assert desk.run() == (0, "The transcript shows claude-opus-5-5 at high; lobster.conf asks for opus at high: passes.\n", "")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_transcript_only_in_the_usual_folder_is_not_found_when_the_variable_names_another(desk, monkeypatch):
    desk.transcript(reply())
    folder = second_account(desk, monkeypatch)
    cannot(desk, "no transcript of this session was found in %s" % (folder / "projects"))


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("kind", ["missing", "a file"])
def test_a_variable_that_names_no_folder_is_said_and_the_usual_one_is_not_read(desk, monkeypatch, kind):
    desk.transcript(reply())
    named = desk.tmp / "nowhere"
    if kind == "a file":
        named.write_bytes(b"x")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(named))
    cannot(desk, "CLAUDE_CONFIG_DIR is set to %s, which is not a folder that is there" % named)
