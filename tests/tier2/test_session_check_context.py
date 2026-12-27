"""session-check context against invented transcripts in a scratch home (Request 79; PLAN.md
"`session-check context`"; "Settled" 97). No line of a real transcript is here."""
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
OTHER = "99999999-8888-7777-6666-555555555555"
PRIVATE = "PRIVATE WORDS said in the session"
COMMAND = pathlib.Path(__file__).resolve().parents[2] / "session-check"


def reply(tokens=500000, when="2026-12-15T23:10:04.5Z", side=False, text=PRIVATE, usage=None):
    """A reply that took in TOKENS (split over the three fields, as a real one is)."""
    if usage is None:
        usage = {"input_tokens": 3, "cache_creation_input_tokens": 1000,
                 "cache_read_input_tokens": tokens - 1003, "output_tokens": 50}
    return {"type": "assistant", "isSidechain": side, "timestamp": when,
            "message": {"model": "claude-opus-5-5", "content": text, "usage": usage}}


def jsonl(*lines):
    return "".join(json.dumps(x) + "\n" for x in lines).encode("utf-8")


class Desk:
    def __init__(self, tmp, home):
        self.tmp, self.home = tmp, home
        self.projects = home / ".claude" / "projects"

    def transcript(self, *lines, session=ID, folder="-invented-garden", data=None):
        path = self.projects / folder / (session + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(jsonl(*lines) if data is None else data)
        return path

    def conf(self, text):
        (self.home / ".lobster-tools.conf").write_text(text, encoding="utf-8")

    def run(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = check.main(["context"] + list(argv))
            except SystemExit as exit_:
                code = exit_.code if isinstance(exit_.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def files(self):
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.tmp.rglob("*")) if p.is_file()}


@pytest.fixture
def desk(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".claude" / "projects").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", ID)
    for name in ("LOBSTER_MAIL_ROOT", "LOBSTER_MAIL_AS", "LOBSTER_MAIL_SESSION"):
        monkeypatch.delenv(name, raising=False)
    return Desk(tmp_path, home)


def says(tokens, percent, when="2026-12-15T23:10:04Z", window="1,000,000"):
    return f"Context: {tokens:,} of {window} tokens ({percent}%), from the reply of {when}\n"


# The figure

def test_the_newest_reply_of_three_gives_the_figure(desk):
    desk.transcript(reply(100000), reply(300000), reply(512300))
    assert desk.run() == (0, says(512300, 51), "")


def test_a_helper_agents_newest_reply_is_not_used(desk):
    desk.transcript(reply(300000), reply(900000, side=True))
    assert desk.run() == (0, says(300000, 30), "")


def test_after_a_compaction_the_figure_is_the_newest_replys_and_falls(desk):
    desk.transcript(reply(800000), {"type": "system", "subtype": "compact_boundary"},
                    reply(120000))
    assert desk.run() == (0, says(120000, 12), "")


# A reply claude wrote itself, as when a turn ends without a word (bernstein-tools' Request 157):
# the model is <synthetic> and every count is 0. No request was made for it, so it says nothing
# of the window.

def made_up(when="2026-12-15T23:10:06Z", error=False):
    row = reply(when=when, usage={"input_tokens": 0, "cache_creation_input_tokens": 0,
                                  "cache_read_input_tokens": 0, "output_tokens": 0})
    row["message"].update(model="<synthetic>", stop_reason="end_turn")
    row["isApiErrorMessage"] = error
    return row


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("error", [False, True])
def test_a_made_up_reply_is_passed_over_for_the_one_before_it_and_its_time(desk, error):
    desk.transcript(reply(300000), reply(850000, when="2026-12-15T23:10:04.5Z"),
                    made_up(error=error), made_up(when="2026-12-15T23:55:00Z", error=error))
    assert desk.run() == (0, says(850000, 85), "")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_transcript_of_made_up_replies_only_has_no_reply_yet(desk):
    desk.transcript(made_up(), made_up())
    assert desk.run()[:2] == (3, "Cannot tell: the transcript has no reply yet.\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_compaction_before_a_made_up_reply_changes_nothing(desk):
    # What context says after a compaction with no reply since is the figure from before it.
    boundary = {"type": "system", "subtype": "compact_boundary"}
    desk.transcript(reply(800000), boundary)
    without = desk.run()
    desk.transcript(reply(800000), boundary, made_up())
    assert desk.run() == without == (0, says(800000, 80), "")


def test_a_reply_without_figures_before_a_made_up_one_is_still_not_passed_over(desk):
    # Only made-up replies are passed over: a real one in an unknown form is "cannot tell", never
    # an older figure given as the present one.
    desk.transcript(reply(300000), reply(usage={}), made_up())
    assert desk.run()[:2] == (3, ("Cannot tell: the newest reply holds no usage figures this "
                                  "command knows.\n"))


def test_a_line_half_written_at_the_end_is_passed_over(desk):
    desk.transcript(data=jsonl(reply(300000)) + b'{"type": "assistant", "message": {"us')
    assert desk.run() == (0, says(300000, 30), "")


def test_only_the_replys_own_usage_is_read_not_words_that_look_like_it(desk):
    fake = '{"usage": {"input_tokens": 999999, "cache_read_input_tokens": 999999}}'
    desk.transcript(reply(300000, text=fake),
                    {"type": "user", "message": {"content": fake}})
    assert desk.run() == (0, says(300000, 30), "")


def test_only_the_figures_and_the_time_are_printed_of_the_transcript(desk):
    desk.transcript(reply(300000, text=PRIVATE))
    code, out, err = desk.run()
    assert code == 0 and PRIVATE not in out + err
    assert desk.run("--json")[1].count("\n") == 1


# --warn

@pytest.mark.parametrize("tokens, code", [(490000, 0), (494999, 0), (495000, 1), (500000, 1),
                                          (510000, 1)])
def test_warn_50_exits_1_at_or_over_50_per_cent_and_0_under_it(desk, tokens, code):
    desk.transcript(reply(tokens))
    got, out, err = desk.run("--warn", "50")
    assert (got, err) == (code, "") and out.startswith("Context: ")


def test_without_warn_the_exit_code_is_0_however_full(desk):
    desk.transcript(reply(990000))
    assert desk.run() == (0, says(990000, 99), "")


@pytest.mark.parametrize("value", ["0", "101", "-1", "abc", "", "50.5"])
def test_a_warn_that_is_not_a_whole_number_from_1_to_100_is_a_usage_error(desk, value):
    desk.transcript(reply(300000))
    code, out, err = desk.run("--warn=" + value)
    assert (code, out) == (2, "") and "--warn" in err


# The window

def test_a_window_flag_changes_the_percentage(desk):
    desk.transcript(reply(150000))
    assert desk.run("--window", "200000") == (0, says(150000, 75, window="200,000"), "")


def test_the_window_setting_in_the_users_conf_is_used_and_the_flag_beats_it(desk):
    desk.transcript(reply(150000))
    desk.conf("# invented\nCONTEXT_WINDOW=300000\n")
    assert desk.run() == (0, says(150000, 50, window="300,000"), "")
    assert desk.run("--window", "600000")[1] == says(150000, 25, window="600,000")


def test_a_window_setting_that_is_not_a_number_cannot_be_told_and_is_named(desk):
    desk.transcript(reply(150000))
    desk.conf("CONTEXT_WINDOW=lots\n")
    code, out, err = desk.run()
    assert (code, err) == (3, "")
    assert out.startswith("Cannot tell: ") and "CONTEXT_WINDOW" in out and "lots" in out


@pytest.mark.parametrize("value", ["0", "999", "100000001", "abc", "", "1.5e6"])
def test_a_window_flag_out_of_range_is_a_usage_error(desk, value):
    desk.transcript(reply(150000))
    code, out, err = desk.run("--window=" + value)
    assert (code, out) == (2, "") and "--window" in err


# --json

def test_json_gives_the_figures_in_the_shape_conduct_status_gives_with_warn_null(desk):
    desk.transcript(reply(512300))
    code, out, err = desk.run("--json")
    assert (code, err) == (0, "") and out.count("\n") == 1
    assert json.loads(out) == {"tokens": 512300, "window": 1000000, "percent": 51,
                               "as_of": "2026-12-15T23:10:04Z", "warn": None}
    assert list(json.loads(out)) == ["tokens", "window", "percent", "as_of", "warn"]


def test_json_with_warn_says_true_or_false_and_the_exit_code_agrees(desk):
    desk.transcript(reply(512300))
    code, out, _ = desk.run("--json", "--warn", "50")
    assert (code, json.loads(out)["warn"]) == (1, True)
    code, out, _ = desk.run("--json", "--warn", "60")
    assert (code, json.loads(out)["warn"]) == (0, False)


# Another session's transcript, background or not

def test_transcript_names_another_sessions_transcript_and_needs_no_session_id(desk, monkeypatch):
    desk.transcript(reply(111000), session=ID)
    desk.transcript(reply(222000), session=OTHER, folder="-another-folder")
    assert desk.run("--transcript", OTHER) == (0, says(222000, 22), "")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    assert desk.run("--transcript", ID) == (0, says(111000, 11), "")


@pytest.mark.parametrize("bad", ["../x", "a b", "a/b", "-x", "ü", "x" * 200, ""])
def test_a_transcript_id_not_of_the_plain_form_is_not_looked_up(desk, bad):
    desk.transcript(reply(111000))
    code, out, err = desk.run("--transcript=" + bad)
    assert (code, err) == (3, "") and out.startswith("Cannot tell: ")


def test_a_transcript_that_is_not_there_or_is_there_twice_cannot_be_told(desk):
    code, out, _ = desk.run("--transcript", OTHER)
    assert code == 3 and out.startswith("Cannot tell: no transcript") and OTHER in out
    desk.transcript(reply(1000), session=OTHER, folder="-a")
    desk.transcript(reply(1000), session=OTHER, folder="-b")
    code, out, _ = desk.run("--transcript", OTHER)
    assert code == 3 and out.startswith("Cannot tell: 2 transcripts")


# Refusals

def test_without_a_session_id_or_a_transcript_it_cannot_be_told(desk, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    code, out, err = desk.run()
    assert (code, err) == (3, "")
    assert out == ("Cannot tell: CLAUDE_CODE_SESSION_ID is not set, so this session's transcript "
                   "cannot be found (give --transcript ID).\n")


def test_a_session_id_not_of_the_plain_form_cannot_be_told(desk, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "../../etc/passwd")
    code, out, _ = desk.run()
    assert code == 3 and out.startswith("Cannot tell: CLAUDE_CODE_SESSION_ID is not of the form")


def test_no_transcript_cannot_be_told(desk):
    code, out, _ = desk.run()
    assert code == 3 and out.startswith("Cannot tell: no transcript of this session was found")


def test_a_transcript_with_no_reply_yet_cannot_be_told(desk):
    desk.transcript({"type": "user", "message": {"content": "hello"}})
    code, out, _ = desk.run()
    assert (code, out) == (3, "Cannot tell: the transcript has no reply yet.\n")


@pytest.mark.parametrize("usage", [
    {}, {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
    {"input_tokens": "5", "cache_creation_input_tokens": 1, "cache_read_input_tokens": 1},
    {"input_tokens": -5, "cache_creation_input_tokens": 1, "cache_read_input_tokens": 1},
    {"input_tokens": 5},
])
def test_a_reply_with_no_usable_figures_cannot_be_told_and_is_never_zero_per_cent(desk, usage):
    desk.transcript(reply(300000), reply(usage=usage))
    code, out, _ = desk.run()
    assert (code, out) == (3, ("Cannot tell: the newest reply holds no usage figures this "
                               "command knows.\n"))


def test_a_transcript_that_cannot_be_opened_cannot_be_told(desk):
    path = desk.transcript(reply(300000))
    path.unlink()
    path.mkdir()                                  # a folder of that name fails to open
    code, out, _ = desk.run()
    assert code == 3 and out.startswith("Cannot tell: ")


def test_json_that_cannot_be_told_is_null_on_standard_output_and_the_sentence_on_error(desk):
    code, out, err = desk.run("--json")
    assert (code, out) == (3, "null\n")
    assert err.startswith("Cannot tell: no transcript of this session was found")


# Only reads, and only for this verb

def test_it_changes_nothing_and_leaves_no_file(desk):
    desk.transcript(reply(300000), session=ID)
    desk.transcript(reply(200000), session=OTHER, folder="-b")
    desk.conf("CONTEXT_WINDOW=500000\n")
    before = desk.files()
    assert desk.run()[0] == 0
    assert desk.run("--json", "--warn", "10", "--transcript", OTHER)[0] == 1
    assert desk.files() == before


@pytest.mark.parametrize("verb, flag", [
    (verb, flag) for verb in ("start", "end", "model")
    for flag in (["--transcript", ID], ["--warn", "50"], ["--window", "5000"], ["--json"])
    if not (flag == ["--json"] and verb != "model")])     # start and end take --json ("Settled" 98)
def test_the_options_of_context_are_refused_with_the_other_verbs(verb, flag, capsys):
    with pytest.raises(SystemExit) as exit_:
        check.main([verb] + flag)
    assert exit_.value.code == 2
    assert "is for session-check context only" in capsys.readouterr().err


def test_help_names_the_verb_and_its_options(capsys):
    with pytest.raises(SystemExit):
        check.main(["--help"])
    out = " ".join(capsys.readouterr().out.split())
    for word in ("context", "--transcript", "--warn", "--window", "--json"):
        assert word in out


def test_the_command_run_as_a_program_prints_the_figure(desk):
    desk.transcript(reply(512300))
    done = subprocess.run([sys.executable, str(COMMAND), "context"], check=False,
                          capture_output=True, text=True, timeout=60,
                          env=dict(os.environ, HOME=str(desk.home), CLAUDE_CODE_SESSION_ID=ID))
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout == says(512300, 51)


# Written after the code (15 December 2026), and each seen to fail against code broken on purpose
# (kept-scripts/break-check-context-2026-12-15.sh): the two paths the first tests left out.

def test_a_home_with_no_projects_folder_has_no_transcript(desk):
    (desk.home / ".claude" / "projects").rmdir()
    code, out, err = desk.run()
    assert (code, err) == (3, "")
    assert out.startswith("Cannot tell: no transcript of this session was found in ")


def test_a_transcript_that_is_there_but_not_readable_cannot_be_told(desk):
    path = desk.transcript(reply(300000))
    path.chmod(0)
    try:
        code, out, err = desk.run()
    finally:
        path.chmod(0o600)
    assert (code, err) == (3, "")
    assert out.startswith("Cannot tell: the transcript could not be read (")


# CLAUDE_CONFIG_DIR: a second account's own folder (bernstein's Request 154)

def test_context_reads_the_folder_the_variable_names_for_its_own_and_a_named_transcript(desk, monkeypatch):
    desk.transcript(reply(100000))
    folder = desk.tmp / "second-account"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
    desk.projects = folder / "projects"
    desk.transcript(reply(300000))
    assert desk.run() == (0, says(300000, 30), "")
    assert desk.run("--transcript", ID) == (0, says(300000, 30), "")


def test_context_says_that_the_variable_names_no_folder(desk, monkeypatch):
    desk.transcript(reply(100000))
    named = desk.tmp / "nowhere"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(named))
    code, out, err = desk.run()
    assert code == 3
    assert "CLAUDE_CONFIG_DIR is set to %s, which is not a folder that is there" % named in out + err
    assert "100,000 of" not in out
