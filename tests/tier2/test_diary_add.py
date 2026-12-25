"""diary add (Request 36; PLAN.md "`diary add`"): the time is the clock's, and the diary is only ever added to.
Invented text only."""
import contextlib
import io
import os
import re
import subprocess
import sys

import pytest
from job_helpers import COMMAND

OLD = "# DIARY — pond\n\nRunning log.\n\n## 24 December 2026, 09:00Z — Dug\n\n- Deep.\n"


@pytest.fixture
def pond(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOBSTER_DIARY_NOW", "2026-12-25T01:52:40+01:00")
    path = tmp_path / "DIARY.md"
    path.write_text(OLD, "utf-8")

    def add(entry, *argv):
        from lobstertools import diary
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = diary.main(["add", *argv], stdin=io.BytesIO(entry))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    add.path = path
    return add


def test_a_title_makes_a_heading_with_the_clocks_date_and_time_in_utc(pond):
    code, out, err = pond("- Filled: café, $HOME, `x`.\n- Next: fish.\n".encode(), "--title", "The water's in")
    heading = "## 25 December 2026, 00:52Z — The water's in\n"
    assert (code, out, err) == (0, heading, "")
    assert pond.path.read_text("utf-8") == OLD + "\n" + heading + "\n- Filled: café, $HOME, `x`.\n- Next: fish.\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_without_a_title_it_is_one_line_at_the_end(pond):
    assert pond(b"Filled.\n") == (0, "- 25 December 2026, 00:52Z: Filled.\n", "")
    assert pond.path.read_text("utf-8") == OLD + "- 25 December 2026, 00:52Z: Filled.\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_line_after_a_paragraph_or_a_heading_has_a_blank_one_before_it(pond):
    pond.path.write_text("# D\n\nWords.\n", "utf-8")
    assert pond(b"Filled.")[0] == 0
    assert pond.path.read_text("utf-8") == "# D\n\nWords.\n\n- 25 December 2026, 00:52Z: Filled.\n"


@pytest.mark.parametrize("ending, between", [("", "\n"), ("\n", ""), ("\n\n", "")])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_diary_before_is_a_prefix_of_the_diary_after_whatever_its_ending(pond, ending, between):
    before = ("# D\n\n- One: \r caf\u00e9 \u2028" + ending).encode()
    pond.path.write_bytes(before)
    assert pond(b"Two.")[0] == 0
    assert pond.path.read_bytes() == before + between.encode() + b"- 25 December 2026, 00:52Z: Two.\n"


def test_in_a_diary_with_a_log_an_entry_is_one_level_down(pond):
    pond.path.write_text("# D\n\n## Where things stand\n\nWell.\n\n## Log\n", "utf-8")
    assert pond(b"Text.", "--title", "Dug")[1] == "### 25 December 2026, 00:52Z — Dug\n"
    assert pond.path.read_text("utf-8").endswith("## Log\n\n### 25 December 2026, 00:52Z — Dug\n\nText.\n")


def test_move_history_reads_what_it_writes_as_entries(pond):
    from lobstertools import history
    assert pond(b"Text.", "--title", "Filled")[0] == 0
    found = history.entries(history.split(pond.path.read_bytes()))
    assert [(entry.date.day, entry.heading) for entry in found] == [
        (24, "24 December 2026, 09:00Z — Dug"), (25, "25 December 2026, 00:52Z — Filled")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_another_diary_is_named_and_a_dry_run_writes_nothing(pond, tmp_path):
    other = tmp_path / "LOG BOOK.md"
    other.write_text("# D\n", "utf-8")
    assert pond(b"Text.", "--diary", str(other), "--dry-run") == (0, "- 25 December 2026, 00:52Z: Text.\n", "")
    assert other.read_text("utf-8") == "# D\n"
    assert pond(b"Text.", "--diary", str(other))[0] == 0
    assert other.read_text("utf-8") == "# D\n\n- 25 December 2026, 00:52Z: Text.\n" and pond.path.read_text("utf-8") == OLD


@pytest.mark.parametrize("entry, argv, said", [
    (b"", [], "the entry is empty"),
    (b" \n\t\n", ["--title", "Dug"], "the entry is empty"),
    (b"caf\xe9", [], "the entry is not UTF-8"),
    (b"One.\nTwo.\n", [], "without --title an entry is one line, and this has 2"),
    (b"Text.", ["--title", " "], "the title is empty"),
    (b"Text.", ["--title", "a\nb"], "the title is more than one line"),
    (b"```\nnever closed\n", ["--title", "Dug"], "never closed"),
    (b"Text.", ["--titl", "Dug"], "unrecognized arguments: --titl"),
    (b"Text.", ["--title", "a", "--title", "b"], "--title"),
])
def test_an_entry_that_would_not_do_is_refused_and_the_diary_unchanged(pond, entry, argv, said):
    code, out, err = pond(entry, *argv)
    assert (code, out) == (2, "") and said in err
    assert pond.path.read_text("utf-8") == OLD


def test_a_diary_not_there_is_refused_and_none_is_made(pond, tmp_path):
    code, out, err = pond(b"Text.", "--diary", "NONE.md")
    assert (code, out) == (2, "")
    assert err == ("diary: NONE.md cannot be read: No such file or directory; nothing written (run it in the project's "
                   "folder, or give --diary FILE)\n")
    assert not (tmp_path / "NONE.md").exists()


def test_a_diary_that_cannot_be_read_or_is_not_utf_8_is_refused_unchanged(pond):
    pond.path.chmod(0)
    code, _, err = pond(b"Text.")
    pond.path.chmod(0o644)
    assert code == 2 and "DIARY.md cannot be read: Permission denied; nothing written" in err
    pond.path.write_bytes(b"caf\xe9\n")
    code, _, err = pond(b"Text.")
    assert code == 2 and "DIARY.md is not UTF-8" in err
    assert pond.path.read_bytes() == b"caf\xe9\n"


def test_a_diary_that_cannot_be_written_is_exit_1(pond):
    pond.path.chmod(0o444)
    code, out, err = pond(b"Text.")
    pond.path.chmod(0o644)
    assert (code, out) == (1, "") and "DIARY.md cannot be written: Permission denied; nothing written" in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_program_runs_from_any_folder_on_the_real_clock(pond, tmp_path, monkeypatch):
    monkeypatch.delenv("LOBSTER_DIARY_NOW")
    program = os.path.join(os.path.dirname(COMMAND), "diary")
    done = subprocess.run([sys.executable, program, "add"], input=b"Text.", cwd=str(tmp_path), check=False,
                          capture_output=True)
    assert done.returncode == 0, done.stderr
    assert re.fullmatch(r"- \d{1,2} [A-Z][a-z]+ \d{4}, \d\d:\d\dZ: Text\.\n", done.stdout.decode())
    helped = subprocess.run([sys.executable, program, "add", "--help"], check=False, capture_output=True, text=True)
    assert helped.returncode == 0 and "--title" in helped.stdout


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_empty_diary_takes_an_entry_at_its_first_line(pond):
    pond.path.write_bytes(b"")
    assert pond(b"Text.")[0] == 0
    assert pond.path.read_bytes() == b"- 25 December 2026, 00:52Z: Text.\n"


@pytest.mark.parametrize("write, said", [
    pytest.param(lambda fd, data: 5, ("the disk took only part of it; 5 of the entry's 34 bytes are at its end: look there before "
                                      "trying again"), marks=pytest.mark.xfail(strict=True)),
    (None, "No space left on device; nothing written")])
def test_a_write_that_fails_or_is_cut_short_says_what_the_diary_holds(pond, monkeypatch, write, said):
    from lobstertools import diary

    def full(fd, data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(diary.os, "write", write or full)
    code, out, err = pond(b"Text.")
    assert (code, out, err) == (1, "", "diary: DIARY.md could not be written: %s\n" % said)


@pytest.mark.parametrize("headings", [
    "## 25 December 2026, 00:10Z — Dug\n",
    "## 24 December 2026, 23:50Z — Dug\n\n## 2026-12-25: Filled\n",
    "## 25 December 2026, 00:10Z — Dug\n\n### What is left\n"])
def test_under_a_heading_of_today_a_line_has_the_time_alone(pond, headings):
    says(pond, headings, "- 00:52Z: Text.\n")


@pytest.mark.parametrize("headings", [
    "## 24 December 2026, 23:50Z — Dug\n",
    "## 24 December 2026, 23:50Z — Dug\n\n### What is left\n",
    "## 26 December 2026, 00:10Z — A clock put right\n",
    "## 25 December 2026 — Dug\n\n## 24 December 2026 — Dug\n",
    "## Notes\n\n```\n## 25 December 2026 in a block\n```\n"])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_under_a_heading_of_another_day_or_none_a_line_gives_the_day_too(pond, headings):
    says(pond, headings, "- 25 December 2026, 00:52Z: Text.\n")


def says(pond, headings, line):
    pond.path.write_text("# DIARY\n\n" + headings + "\n- x\n", "utf-8")
    assert pond(b"Text.", "--dry-run") == (0, line, "")
    assert (pond(b"Text."), pond(b"Text.")) == ((0, line, ""), (0, line, ""))
    assert pond.path.read_text("utf-8").endswith("- x\n" + line + line)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_move_history_counts_a_line_of_either_form_as_a_dated_item(pond):
    from lobstertools import history
    lines = history.split(b"## 24 December 2026\n\n- 00:52Z: Text.\n- 25 December 2026, 00:52Z: Text.\n")
    (entry,) = history.entries(lines)
    assert history.dated_items(lines, entry) == 2
