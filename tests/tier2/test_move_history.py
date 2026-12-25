"""move-history (Request 92; PLAN.md "`move-history`"; "Settled" 101), through move.main on an invented
project with the stand-in git. No real git, no network, no real diary."""
import json
import os
import pathlib
import stat
import subprocess
import sys

import pytest
from history_helpers import DIARY, PLAN

PACKAGE = pathlib.Path(__file__).resolve().parents[2]
BEFORE = ("diary", "DIARY.md", "--to", "old/D.md", "--before", "2026-03-05")
MOVED = DIARY[DIARY.index(b"### 1 March"):DIARY.index(b"### 5 March")]


# What it does


def test_a_diarys_entries_before_a_date_go_to_the_history_byte_for_byte(shed):
    code, _out, err = shed.run(*BEFORE)
    assert (code, err) == (0, "")
    assert shed.old.read_bytes() == MOVED
    left = shed.diary.read_bytes()
    top, rest = DIARY[:DIARY.index(b"### 1 March")], DIARY[DIARY.index(b"### 5 March"):]
    assert left.startswith(top + b"Moved by move-history on 2026-12-19T03:10:00Z: 10 lines (")
    assert left.endswith(b'It held 2 headings, "1 March 2026 \xe2\x80\x94 Seeds" to '
                         b'"2 March 2026 \xe2\x80\x94 Rain".\n\n' + rest)
    assert left.count(b"\n") == DIARY.count(b"\n") - 10 + 2


def test_it_says_what_moved_the_sizes_before_and_after_and_to_commit(shed):
    _, out, _ = shed.run(*BEFORE)
    after = len(shed.diary.read_bytes())
    assert out == (
        "lines 9-18 (10 lines, %d bytes): \"1 March 2026 — Seeds\" to \"2 March 2026 — Rain\"\n"
        "DIARY.md: 21 lines, %d bytes before; 13 lines, %d bytes after\n"
        "old/D.md: new; 10 lines, %d bytes after\n"
        "Moved. Checked: what moved and what was kept, put together, are the original.\n"
        "Commit both files now, so that git holds the move.\n"
        % (len(MOVED), len(DIARY), after, len(MOVED)))


def test_a_dry_run_says_the_same_and_writes_nothing(shed):
    (shed.project / "old").rmdir()
    was = shed.files()
    code, dry, err = shed.run(*BEFORE, "--dry-run")
    assert (code, err, shed.files()) == (0, "", was)
    assert not (shed.project / "old").exists()
    code, real, _ = shed.run(*BEFORE)                   # old/ is made
    assert code == 0
    assert dry.splitlines()[:3] == real.splitlines()[:3]
    assert dry.splitlines()[3:] == ["Dry run: nothing written."]


def test_keep_bytes_keeps_the_newest_whole_entries(shed):
    code, _, _ = shed.run("diary", "DIARY.md", "--to", "old/D.md", "--keep-bytes", "1")
    assert code == 0
    assert shed.old.read_bytes() == MOVED


def test_a_date_before_the_first_entry_moves_nothing_and_writes_nothing(shed):
    was = shed.files()
    code, out, err = shed.run("diary", "DIARY.md", "--to", "old/D.md", "--before", "1 March 2026")
    assert (code, out, err) == (0, ("Nothing to move: no entry is older than 2026-03-01, or only the "
                                   "newest is. Nothing written.\n"), "")
    assert shed.files() == was
    code, out, _ = shed.run("diary", "DIARY.md", "--to", "old/D.md", "--keep-bytes", "1,000,000")
    assert (code, out) == (0, ("Nothing to move: the entries come to 1,000,000 bytes or fewer, or there "
                              "is only one. Nothing written.\n"))


def test_two_runs_one_after_the_other_add_to_the_history_in_order(shed):
    assert shed.run("diary", "DIARY.md", "--to", "old/D.md", "--before", "2026-03-02")[0] == 0
    code, out, err = shed.run(*BEFORE)
    assert (code, err) == (0, "")
    assert shed.old.read_bytes() == MOVED
    assert "old/D.md: 4 lines, " in out
    notes = [x for x in shed.diary.read_bytes().splitlines() if x.startswith(b"Moved by move-history")]
    assert len(notes) == 2
    assert b"to lines 1-4 of" in notes[0] and b"to lines 5-10 of" in notes[1]


def test_a_history_with_no_newline_at_its_end_gets_one_before_the_addition(shed):
    shed.old.write_bytes(b"# Old\nlast")
    assert shed.run(*BEFORE)[0] == 0
    assert shed.old.read_bytes() == b"# Old\nlast\n" + MOVED
    assert b"to lines 3-12 of" in shed.diary.read_bytes()


def test_a_plans_sections_and_lines_move_and_the_numbers_are_left(shed):
    code, out, err = shed.run("plan", "PLAN.md", "--to", "old/D.md", "--lines", "21-22",
                              "--section", "Beds")
    assert (code, err) == (0, "")
    assert shed.old.read_bytes() == (b"## Beds\n\nDug.\n\n### Deep\n\nDeeper.\n\n"
                                     b"1. Dig.\n2. No dig.\n")
    left = shed.plan.read_bytes()
    assert b'It held 2 headings, "Beds" to "Deep".\n\n## Paths\n' in left
    assert b'"Settled" 1-2.\n\n3. Gravel.' in left
    assert left.endswith(b"3. Gravel.")                 # no newline at the end, as it was
    assert 'lines 7-14 (8 lines, 34 bytes): "Beds" to "Deep"\n' in out
    assert 'lines 21-22 (2 lines, 19 bytes): "Settled" 1-2\n' in out


def test_the_last_lines_with_no_newline_move_as_they_are(shed):
    code, _, err = shed.run("plan", "PLAN.md", "--to", "old/D.md", "--section", "Settled")
    assert (code, err) == (0, "")
    assert shed.old.read_bytes() == PLAN[PLAN.index(b"## Settled"):]


def test_the_files_mode_is_kept(shed):
    os.chmod(shed.diary, 0o640)
    assert shed.run(*BEFORE)[0] == 0
    assert stat.S_IMODE(shed.diary.stat().st_mode) == 0o640
    assert stat.S_IMODE(shed.old.stat().st_mode) == 0o640


def test_project_names_the_folder_and_paths_are_read_from_where_it_is_run(shed, monkeypatch):
    monkeypatch.chdir(shed.tmp)
    code, _, err = shed.run("diary", str(shed.diary), "--to", "garden-code/old/D.md", "--before",
                            "2026-03-05", "--project", "garden-code")
    assert (code, err) == (0, "")
    assert b' of "old/D.md", SHA-256' in shed.diary.read_bytes()


# What it refuses: exit 2, every file as it was


def refused(shed, *argv):
    was = shed.files()
    code, out, err = shed.run(*argv)
    assert (code, out) == (2, "")
    assert shed.files() == was
    assert err.startswith("move-history: ") and err.endswith("nothing written\n")
    return err


@pytest.mark.parametrize("status", ["1 .M N... 100644 100644 100644 a b DIARY.md\0", "? DIARY.md\0",
                                    "! DIARY.md\0"])
def test_a_file_git_does_not_hold_as_it_is_is_refused(shed, status):
    shed.spec["repos"][str(shed.project)]["status_of"] = {"DIARY.md": status}
    assert "DIARY.md has changes git does not hold: commit it first" in refused(shed, *BEFORE)


def test_a_file_git_does_not_track_is_refused(shed):
    shed.spec["repos"][str(shed.project)]["untracked"] = ["DIARY.md"]
    assert "DIARY.md has changes git does not hold: commit it first" in refused(shed, *BEFORE)


def test_a_history_with_changes_not_committed_is_refused(shed):
    shed.old.write_bytes(b"half a run\n")
    shed.spec["repos"][str(shed.project / "old")]["status_of"] = {"D.md": "? D.md\0"}
    assert "old/D.md has changes git does not hold: commit it first" in refused(shed, *BEFORE)


def test_a_history_git_would_ignore_is_refused(shed):
    shed.spec["repos"][str(shed.project)]["ignored"] = ["old/D.md"]
    assert "git ignores old/D.md, so it would never hold the history" in refused(shed, *BEFORE)


def test_no_repository_and_no_git_are_refused(shed, monkeypatch):
    shed.spec["repos"] = {}
    assert "git cannot say whether DIARY.md is committed (fatal: not a git repository)" in refused(
        shed, *BEFORE)
    monkeypatch.setenv("PATH", str(shed.tmp / "empty"))
    assert "git is not installed" in refused(shed, *BEFORE)


def test_a_file_outside_the_project_is_refused_even_through_a_link(shed):
    outside = shed.tmp / "elsewhere.md"
    outside.write_bytes(DIARY)
    os.symlink(str(outside), str(shed.project / "LINK.md"))
    for argv in (("diary", "../elsewhere.md", "--to", "old/D.md"), ("diary", "LINK.md", "--to", "old/D.md"),
                 ("diary", "DIARY.md", "--to", "../D.md")):
        assert "is outside the project's folder" in refused(shed, *argv, "--before", "2026-03-05")
    assert outside.read_bytes() == DIARY


def test_a_missing_file_a_folder_and_the_same_file_twice_are_refused(shed):
    assert "NONE.md: no such file" in refused(shed, "diary", "NONE.md", "--to", "old/D.md", "--before",
                                              "2026-03-05")
    assert "old: not a file" in refused(shed, "diary", "DIARY.md", "--to", "old", "--before",
                                        "2026-03-05")
    assert "FILE and --to are the same file" in refused(shed, "diary", "DIARY.md", "--to",
                                                        "./DIARY.md", "--before", "2026-03-05")


def test_where_things_stand_an_empty_file_and_half_a_code_block_are_refused(shed):
    to = ("--to", "old/D.md")
    assert '"Where things stand" is lines 3-6' in refused(shed, "plan", "PLAN.md", *to, "--lines",
                                                          "1-4")
    assert '"Where things stand"' in refused(shed, "plan", "DIARY.md", *to, "--section",
                                             "Where things stand")
    assert "would be cut in two" in refused(shed, "plan", "DIARY.md", *to, "--lines", "9-15")
    (shed.project / "SMALL.md").write_bytes(b"## Beds\na\n\n")
    assert "nothing would be left in SMALL.md" in refused(shed, "plan", "SMALL.md", *to, "--lines",
                                                          "1-2")


def test_dates_that_run_backwards_are_refused_with_another_way(shed):
    shed.diary.write_bytes(b"## Log\n### 5 March 2026\na\n### 1 March 2026\nb\n### 6 March 2026\nc\n")
    err = refused(shed, "diary", "DIARY.md", "--to", "old/D.md", "--before", "2026-03-06")
    assert '"5 March 2026" (line 2)' in err and "move-history plan" in err


@pytest.mark.parametrize("argv, said", [
    (("diary", "DIARY.md", "--to", "old/D.md"), "--before"),
    (("diary", "DIARY.md", "--to", "old/D.md", "--before", "2026-03-05", "--keep-bytes", "9"),
     "not allowed with"),
    (("diary", "DIARY.md", "--to", "old/D.md", "--before", "soon"), "give a date"),
    (("diary", "DIARY.md", "--to", "old/D.md", "--keep-bytes", "0"), "whole number of bytes"),
    (("diary", "DIARY.md", "--before", "2026-03-05"), "--to"),
    (("plan", "PLAN.md", "--to", "old/D.md"), "--section"),
    (("diary", "DIARY.md", "--to", "old/D.md", "--bef", "2026-03-05"), "--before"),
    (("plan", "PLAN.md", "--to", "old/D.md", "--sec", "Beds"), "unrecognized arguments: --sec"), ((), "diary")])
def test_wrong_arguments_and_shortened_flags_are_refused(shed, argv, said):
    was = shed.files()
    code, out, err = shed.run(*argv)
    assert (code, out, shed.files()) == (2, "", was)
    assert said in err


# What goes wrong half way: the file is never touched


def test_a_history_that_cannot_be_written_leaves_both_files_as_they_were(shed, monkeypatch):
    from lobstertools import move
    shed.old.write_bytes(b"earlier\n")

    def full(descriptor):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(move.os, "fsync", full)
    code, _out, err = shed.run(*BEFORE)
    assert code == 1
    assert "cannot write old/D.md: No space left on device" in err
    assert "DIARY.md and old/D.md are as they were" in err
    assert (shed.diary.read_bytes(), shed.old.read_bytes()) == (DIARY, b"earlier\n")
    left = [p.name for p in shed.old.parent.iterdir() if p.name != "D.md"]
    assert len(left) == 1 and left[0] in err            # the partial copy is named, never removed


def failing_second_replace(move, monkeypatch):
    real, seen = os.replace, []

    def replace(source, target):
        seen.append(target)
        if len(seen) == 2:
            raise OSError(5, "Input/output error")
        real(source, target)

    monkeypatch.setattr(move.os, "replace", replace)


def test_a_file_that_cannot_be_replaced_is_untouched_and_the_way_back_is_said(shed, monkeypatch):
    from lobstertools import move
    shed.old.write_bytes(b"earlier\n")
    failing_second_replace(move, monkeypatch)
    code, _, err = shed.run(*BEFORE)
    assert code == 1
    assert shed.diary.read_bytes() == DIARY
    assert shed.old.read_bytes() == b"earlier\n" + MOVED
    assert "DIARY.md is untouched" in err and "Input/output error" in err
    assert "git checkout -- old/D.md" in err


def test_when_the_history_was_new_the_way_back_is_to_put_it_aside(shed, monkeypatch):
    from lobstertools import move
    failing_second_replace(move, monkeypatch)
    code, _, err = shed.run(*BEFORE)
    assert (code, shed.diary.read_bytes()) == (1, DIARY)
    assert "old/D.md is new: move it out of the way before you run this again" in err


def test_a_file_changed_between_the_read_and_the_replace_is_left_as_it_is_now(shed, monkeypatch):
    from lobstertools import move
    real = os.replace

    def replace(source, target):
        real(source, target)
        with open(shed.diary, "ab") as handle:          # another session writes its diary
            handle.write(b"### 6 March 2026\n")

    monkeypatch.setattr(move.os, "replace", replace)
    code, _, err = shed.run(*BEFORE)
    assert code == 1
    assert shed.diary.read_bytes() == DIARY + b"### 6 March 2026\n"
    assert "DIARY.md changed while this ran" in err


def test_a_history_that_reads_back_wrong_stops_the_run(shed, monkeypatch):
    from lobstertools import move
    real = os.replace

    def replace(source, target):
        real(source, target)
        data = shed.old.read_bytes()
        shed.old.write_bytes(data.replace(b"Sown", b"Sewn"))

    monkeypatch.setattr(move.os, "replace", replace)
    code, _, err = shed.run(*BEFORE)
    assert (code, shed.diary.read_bytes()) == (1, DIARY)
    assert "old/D.md does not read back as it was written" in err


# The program


def test_only_reading_git_verbs_are_run_and_without_a_lock(shed):
    assert shed.run(*BEFORE)[0] == 0
    calls = [json.loads(x) for x in (shed.tmp / "git-calls.jsonl").read_text("utf-8").splitlines()]
    assert {c["args"][2] for c in calls} == {"ls-files", "status", "check-ignore"}
    assert {c["locks"] for c in calls} == {"0"}


def test_the_program_runs_from_any_folder_with_help_for_each_verb(shed):
    for argv in (["--help"], ["diary", "--help"], ["plan", "--help"]):
        done = subprocess.run([sys.executable, str(PACKAGE / "move-history")] + argv, cwd=str(shed.tmp),
                              capture_output=True, text=True, check=False)
        assert (done.returncode, done.stderr) == (0, "")
        assert "--dry-run" in done.stdout or "diary" in done.stdout


# The rest of what can go wrong (written after the code; each shown to fail with its guard taken out)


def test_a_history_changed_while_this_ran_is_left_as_it_is_now(shed, monkeypatch):
    from lobstertools import move
    shed.old.write_bytes(b"earlier\n")
    monkeypatch.setattr(move.os, "fsync", lambda descriptor: shed.old.write_bytes(b"another's\n"))
    code, _, err = shed.run(*BEFORE)
    assert (code, shed.diary.read_bytes(), shed.old.read_bytes()) == (1, DIARY, b"another's\n")
    assert "old/D.md changed while this ran" in err


def test_git_unable_to_say_whether_it_ignores_the_history_is_refused(shed):
    (shed.project / "old" / "DIARY.md").write_bytes(DIARY)
    del shed.spec["repos"][str(shed.project)]
    assert "git cannot say whether it ignores new.md (fatal: not a git repository)" in refused(
        shed, "diary", "old/DIARY.md", "--to", "new.md", "--before", "2026-03-05")


def test_a_file_that_cannot_be_read_is_refused(shed):
    os.chmod(shed.diary, 0)
    code, out, err = shed.run(*BEFORE)
    os.chmod(shed.diary, 0o600)
    assert (code, out) == (2, "")
    assert err.endswith("DIARY.md: Permission denied; nothing written\n") and not shed.old.exists()


WRAPPED = (b'## Part one\n\n1. A list item whose text runs on and is wrapped (a line "\n'
           b'   # NEW, put in the place of the old one"), and goes on.\n\nThe end of part one.\n\n')


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_sections_wrapped_line_that_begins_with_a_hash_moves_with_the_whole_section(shed):
    shed.plan.write_bytes(b"# PLAN\n\n" + WRAPPED + b"## Part two\n\nText.\n")
    code, out, err = shed.run("plan", "PLAN.md", "--to", "old/D.md", "--section", "Part one")
    assert (code, err) == (0, "")
    assert 'lines 3-9 (7 lines, %d bytes): "Part one"\n' % len(WRAPPED) in out
    assert shed.old.read_bytes() == WRAPPED
    left = shed.plan.read_bytes()
    assert left.endswith(b'It held "Part one".\n\n## Part two\n\nText.\n')


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_entrys_indented_hash_line_with_a_date_is_not_an_entry_of_its_own(shed):
    entry = b"### 1 March 2026\n\n- Sown (see\n  ### 4 March 2026, below).\n\n"
    shed.diary.write_bytes(b"# Diary\n\n## Log\n\n" + entry + b"### 5 March 2026\n\nOut.\n")
    code, _, err = shed.run("diary", "DIARY.md", "--to", "old/D.md", "--before", "2026-03-03")
    assert (code, err) == (0, "")
    assert shed.old.read_bytes() == entry
