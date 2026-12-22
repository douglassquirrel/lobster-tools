"""move-history diary on a diary whose one entry holds dated list items: refused with the reason and the
way by hand (Request 128; PLAN.md "`move-history`", "One entry of dated list items"), through move.main
on an invented project with the stand-in git."""
import pytest

TO = ("--to", "old/D.md")
WAY = ("move-history does not move list items (where one ends, and its year when it gives none, would "
       "be guesses), and the newest entry always stays: give the lines to move with move-history plan "
       "DIARY.md --to old/D.md --lines A-B; nothing written\n")

waiting = pytest.mark.xfail(strict=True, reason="waiting for the code")


def items(count):
    return b"".join(b"- %d:00Z (22 Dec) \xe2\x80\x94 did thing %d\n" % (8 + n % 12, n)
                    for n in range(count))


def diary(head, count):
    return b"# Diary\n\n" + head + b"\n\n" + items(count)


def refused(shed, *argv):
    was = shed.files()
    code, out, err = shed.run(*argv)
    assert (code, out) == (2, "")
    assert shed.files() == was
    return err


@waiting
@pytest.mark.parametrize("how", [("--before", "2026-12-23"), ("--keep-bytes", "1")])
def test_one_dated_heading_over_many_dated_items_is_refused_with_the_way(shed, how):
    data = diary(b"## 1 December 2026, 09:00Z: the log", 12)
    shed.diary.write_bytes(data)
    err = refused(shed, "diary", "DIARY.md", *TO, *how)
    assert err == ('move-history: only one entry, "1 December 2026, 09:00Z: the log" (lines 3-16, %d '
                   "bytes), and it holds 12 list items that start with a time or a date; " % (
                       len(data) - len(b"# Diary\n\n")) + WAY)


@waiting
def test_a_log_whose_one_entry_is_dated_items_is_refused_the_same_way(shed):
    data = b"# Diary\n\n## Log\n\n### 1 December 2026\n\n" + items(10)
    shed.diary.write_bytes(data)
    err = refused(shed, "diary", "DIARY.md", *TO, "--before", "2026-12-23")
    assert err.startswith('move-history: only one entry, "1 December 2026" (lines 5-16, ')
    assert "it holds 10 list items" in err and err.endswith(WAY)


def test_one_entry_with_few_dated_items_has_nothing_to_move_as_before(shed):
    shed.diary.write_bytes(diary(b"## 1 December 2026: short", 9))
    was = shed.files()
    code, out, err = shed.run("diary", "DIARY.md", *TO, "--before", "2026-12-23")
    assert (code, err, shed.files()) == (0, "", was)
    assert out.endswith("Nothing to move: no entry is older than 2026-12-23, or only the newest is. "
                        "Nothing written.\n")


def test_several_entries_none_old_enough_have_nothing_to_move_as_before(shed):
    shed.diary.write_bytes(b"# D\n\n## 20 December 2026\n\n" + items(12) + b"\n## 21 December 2026\n\n"
                           + items(12))
    code, out, err = shed.run("diary", "DIARY.md", *TO, "--before", "2026-12-20")
    assert (code, err) == (0, "")
    assert "Nothing to move: no entry is older than 2026-12-20" in out
