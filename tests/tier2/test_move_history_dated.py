"""move-history diary on a diary with no `## Log`, as the non-code and feeler templates lay it out
(Request 126; PLAN.md "`move-history`", "A diary with no `## Log`"), through move.main on an invented
project with the stand-in git."""
import pytest

DATED = (b"# Diary\n\nWhat this project did, newest last.\n\n"
         b"## 1 March 2026, 10:00Z: Seeds\n\nSown $(rm -rf /) `x` \"q\" caf\xc3\xa9.\n\n"
         b"## 2 March 2026, 11:00Z: Rain\n\n### A note\n\nWet.\n\n## Not dated\n\nStill wet.\n\n"
         b"## 5 March 2026, 09:00Z: Sun\n\nOut.\n")
TOP = DATED[:DATED.index(b"## 1 March")]
MOVED = DATED[DATED.index(b"## 1 March"):DATED.index(b"## 5 March")]
REST = DATED[DATED.index(b"## 5 March"):]
TO = ("--to", "old/D.md")
DATED_SAID = 'entries: the dated "## " headings (there is no "## Log")\n'

waiting = pytest.mark.xfail(strict=True, reason="waiting for the code")


def refused(shed, *argv):
    was = shed.files()
    code, out, err = shed.run(*argv)
    assert (code, out) == (2, "")
    assert shed.files() == was
    assert err.startswith("move-history: ") and err.endswith("nothing written\n")
    return err


@waiting
def test_before_moves_the_older_dated_entries_and_the_title_and_opening_stay(shed):
    shed.diary.write_bytes(DATED)
    code, out, err = shed.run("diary", "DIARY.md", *TO, "--before", "2026-03-05")
    assert (code, err) == (0, "")
    assert out.startswith(DATED_SAID + "lines 5-18 (14 lines, ")
    assert shed.old.read_bytes() == MOVED
    left = shed.diary.read_bytes()
    assert left.startswith(TOP + b"Moved by move-history on 2026-12-19T03:10:00Z: 14 lines (")
    assert left.endswith(REST)


@waiting
def test_keep_bytes_keeps_the_newest_whole_dated_entry(shed):
    shed.diary.write_bytes(DATED)
    code, out, err = shed.run("diary", "DIARY.md", *TO, "--keep-bytes", "1")
    assert (code, err) == (0, "")
    assert out.startswith(DATED_SAID)
    assert shed.old.read_bytes() == MOVED


@waiting
def test_a_dry_run_says_which_headings_are_the_entries_and_writes_nothing(shed):
    shed.diary.write_bytes(DATED)
    was = shed.files()
    code, out, err = shed.run("diary", "DIARY.md", *TO, "--before", "2026-03-05", "--dry-run")
    assert (code, err, shed.files()) == (0, "", was)
    assert out.startswith(DATED_SAID) and out.endswith("Dry run: nothing written.\n")


@waiting
def test_where_things_stand_is_never_an_entry_and_stays(shed):
    shed.diary.write_bytes(b"# D\n\n## Where things stand, 6 March 2026\n\nFine.\n\n"
                           b"## 1 March 2026\na\n## 2 March 2026\nb\n")
    code, _, err = shed.run("diary", "DIARY.md", *TO, "--before", "2026-03-02")
    assert (code, err) == (0, "")
    assert shed.old.read_bytes() == b"## 1 March 2026\na\n"
    assert shed.diary.read_bytes().startswith(b"# D\n\n## Where things stand, 6 March 2026\n\nFine.\n\n")


@waiting
def test_a_log_heading_wins_and_the_run_says_so(shed):
    shed.diary.write_bytes(b"# Diary\n\n## 9 March 2026: an old heading\n\nx\n\n## Log\n\n"
                           b"### 1 March 2026\n\na\n\n### 2 March 2026\n\nb\n")
    code, out, err = shed.run("diary", "DIARY.md", *TO, "--before", "2026-03-02")
    assert (code, err) == (0, "")
    assert out.startswith('entries: the "###" headings under "## Log"; the dated "## " headings '
                          "outside it are not entries\nlines 9-")
    assert shed.old.read_bytes() == b"### 1 March 2026\n\na\n\n"


@waiting
def test_dated_list_items_under_one_heading_are_refused_with_another_way(shed):
    shed.diary.write_bytes(b"# Diary\n\n## Entries\n\n- 15:38Z (22 Dec) \xe2\x80\x94 did a thing\n"
                           b"- 16:00Z (22 Dec) \xe2\x80\x94 another\n")
    err = refused(shed, "diary", "DIARY.md", *TO, "--before", "2026-12-23")
    assert 'no "## Log" heading, and no "## " heading with a date' in err
    assert "a dated list item is not taken" in err
    assert "move-history plan FILE --lines A-B" in err


@waiting
def test_dates_that_run_backwards_among_dated_headings_are_refused(shed):
    shed.diary.write_bytes(b"# D\n\n## 5 March 2026\na\n## 1 March 2026\nb\n## 6 March 2026\nc\n")
    err = refused(shed, "diary", "DIARY.md", *TO, "--before", "2026-03-06")
    assert '"5 March 2026" (line 3)' in err and '"1 March 2026" (line 5)' in err
