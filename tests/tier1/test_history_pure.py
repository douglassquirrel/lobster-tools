"""move-history's pure parts (Request 92; PLAN.md "`move-history`"; "Settled" 101): lines, headings,
dates, which entries or sections go, the line left behind, and putting the original together again.
Invented text only; nothing is read or written."""
import datetime
import hashlib

import pytest

DAY = datetime.date
DIARY = (b"# Diary\n\n## Where things stand\n\nAll well.\n\n## Log\n\n"
         b"### 1 March 2026 \xe2\x80\x94 Seeds\n\nSown.\n\n"
         b"### 2 March 2026 \xe2\x80\x94 Rain\n\n**3 March 2026.** Still raining.\n\n"
         b"### 5 March 2026 \xe2\x80\x94 Sun\n\nOut.\n")


def lines(data):
    from lobstertools import history
    return history.split(data)


def entries(data):
    from lobstertools import history
    return history.entries(history.split(data))


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_lines_are_split_at_newlines_only_and_join_to_the_same_bytes():
    from lobstertools import history
    data = b"a\r\nb\x0bc\rd\n\ncaf\xc3\xa9 \xff\nlast"
    assert history.split(data) == [b"a\r\n", b"b\x0bc\rd\n", b"\n", b"caf\xc3\xa9 \xff\n", b"last"]
    assert history.split(b"") == []
    assert history.split(b"x\n") == [b"x\n"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_headings_are_found_with_their_level_and_not_inside_a_code_block():
    from lobstertools import history
    data = (b"# One\n```\n## not this\n```\n~~~ text\n### nor this\n```\n~~~\n"
            b"### Three ###\n    # indented code\n#no space\n> # quoted\n####### seven\n")
    assert history.headings(history.split(data)) == [(0, 1, "One"), (8, 3, "Three")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_code_block_closes_only_at_a_fence_as_long_with_nothing_after_it():
    from lobstertools import history
    data = b"````\n```\n# no\n```` x\n# no\n````\n# Yes\n"
    assert history.headings(history.split(data)) == [(6, 1, "Yes")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_code_block_never_closed_is_refused_with_its_line():
    from lobstertools import history
    with pytest.raises(history.Refused, match="the code block opened on line 2 is never closed"):
        history.headings([b"# One\n", b"```\n", b"## lost\n"])


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_date_is_read_in_both_forms_and_a_wrong_one_is_none():
    from lobstertools import history
    assert history.date_in("10 October 2026 — Setting up") == DAY(2026, 10, 10)
    assert history.date_in("Session 3, 2026-10-09, 21:47Z") == DAY(2026, 10, 9)
    assert history.date_in("31 February 2026") is None
    assert history.date_in("2026-13-01") is None
    assert history.date_in("The shed") is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_entries_are_the_dated_headings_of_the_log_with_all_that_follows_each():
    found = entries(DIARY)
    assert [(e.start, e.end, e.date) for e in found] == [
        (8, 12, DAY(2026, 3, 1)), (12, 16, DAY(2026, 3, 2)), (16, 19, DAY(2026, 3, 5))]
    assert found[0].heading == "1 March 2026 — Seeds"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_entry_with_no_date_goes_with_the_one_before_and_a_first_one_with_the_one_after():
    data = (b"## Log\n### Before dates\na\n### 1 March 2026\nb\n### No date\nc\n### 2 March 2026\nd\n")
    assert [(e.start, e.end, e.date) for e in entries(data)] == [
        (1, 7, DAY(2026, 3, 1)), (7, 9, DAY(2026, 3, 2))]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_log_ends_at_the_next_heading_of_its_level():
    data = b"## Log\n### 1 March 2026\na\n## Where things stand\n### 2 March 2026\nb\n"
    assert [(e.start, e.end) for e in entries(data)] == [(1, 3)]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("data, said", [
    (b"# Diary\n### 1 March 2026\n", 'no "## Log" heading'),
    (b"## Log\na\n## Log\nb\n", '"## Log" is there twice, on lines 1 and 3'),
    (b"## Log\n\nNothing yet.\n", 'no "###" entry under "## Log"'),
    (b"## Log\n### Seeds\n", 'no entry under "## Log" has a date')])
def test_a_diary_whose_log_cannot_be_read_is_refused(data, said):
    from lobstertools import history
    with pytest.raises(history.Refused) as refused:
        entries(data)
    assert said in str(refused.value)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_before_a_date_takes_the_entries_older_than_it_whether_or_not_one_has_that_date():
    from lobstertools import history
    found = entries(DIARY)
    assert history.before(found, DAY(2026, 3, 2)) == 1
    assert history.before(found, DAY(2026, 3, 4)) == 2          # no entry on it
    assert history.before(found, DAY(2026, 3, 1)) == 0
    assert history.before(found, DAY(2026, 2, 1)) == 0          # before the first entry
    assert history.before(found, DAY(2027, 1, 1)) == 2          # the newest always stays


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_keep_bytes_keeps_whole_entries_from_the_newest_and_always_one():
    from lobstertools import history
    data = lines(DIARY)
    found = entries(DIARY)
    sizes = [sum(map(len, data[e.start:e.end])) for e in found]
    assert history.all_but(found, data, sizes[2] + sizes[1]) == 1
    assert history.all_but(found, data, sizes[2] + sizes[1] - 1) == 2
    assert history.all_but(found, data, 1) == 2
    assert history.all_but(found, data, 10 ** 9) == 0


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_dates_that_run_backwards_in_what_moves_are_refused_with_both_headings():
    from lobstertools import history
    data = b"## Log\n### 5 March 2026\na\n### 1 March 2026\nb\n### 2 March 2026\nc\n"
    found = entries(data)
    with pytest.raises(history.Refused) as refused:
        history.in_order(found, 2)
    assert '"5 March 2026" (line 2)' in str(refused.value)
    assert '"1 March 2026" (line 4)' in str(refused.value)
    with pytest.raises(history.Refused):
        history.in_order(found, 1)                  # the first kept is older than the one moved
    assert history.in_order(found, 0) is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_section_runs_to_the_next_heading_of_its_level_or_higher():
    from lobstertools import history
    data = lines(b"# Plan\n## Beds\na\n### Deep\nb\n## Paths\nc\n# End\n")
    assert history.section(data, "Beds") == (1, 5)
    assert history.section(data, "### Deep") == (3, 5)
    assert history.section(data, "Pa") == (5, 7)                # a beginning only one heading has
    assert history.section(data, "End") == (7, 8)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_section_missing_or_there_twice_is_refused_and_a_whole_name_beats_a_beginning():
    from lobstertools import history
    data = lines(b"## Beds\na\n## Beds, raised\nb\n## Paths\n## Paths\n")
    assert history.section(data, "Beds") == (0, 2)
    with pytest.raises(history.Refused, match='no heading is or begins "Ponds"'):
        history.section(data, "Ponds")
    with pytest.raises(history.Refused, match='"Paths" is 2 headings, on lines 5 and 6'):
        history.section(data, "Paths")
    with pytest.raises(history.Refused, match="2 headings, on lines 1 and 3"):
        history.section(data, "Bed")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_line_ranges_are_read_and_wrong_ones_refused():
    from lobstertools import history
    assert history.line_range("3-7", 10) == (2, 7)
    assert history.line_range("4", 10) == (3, 4)
    for text, said in (("7-3", "ends before it begins"), ("0-2", "lines are counted from 1"),
                       ("3-11", "the file has 10 lines"), ("a-b", "give A-B")):
        with pytest.raises(history.Refused, match=said):
            history.line_range(text, 10)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_ranges_are_put_in_the_files_order_and_an_overlap_is_refused():
    from lobstertools import history
    assert history.ordered([(5, 7), (0, 2), (2, 4)]) == [(0, 2), (2, 4), (5, 7)]
    with pytest.raises(history.Refused, match="lines 1-4 and 3-7 overlap"):
        history.ordered([(2, 7), (0, 4)])


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_where_things_stand_may_not_be_touched():
    from lobstertools import history
    data = lines(DIARY)
    for start, end in ((0, 3), (4, 5), (2, 8)):
        with pytest.raises(history.Refused, match='"Where things stand" is lines 3-6'):
            history.protect(data, [(start, end)])
    assert history.protect(data, [(6, 19)]) is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_numbers_moved_are_read_under_settled_and_open_questions_only():
    from lobstertools import history
    data = lines(b"## Steps\n1. Dig\n### Open questions\n7. ~~**Why?**~~\n    3. inner\n9. How?\n"
                 b"### Settled\n1. Yes\n2. No\n```\n5. code\n```\n3. So\n8. Late\n")
    assert history.numbers(data, [(0, 14)]) == {"Settled": [1, 2, 3, 8], "open questions": [7, 9]}
    assert history.numbers(data, [(1, 2), (8, 9)]) == {"Settled": [2], "open questions": []}
    assert history.spans([1, 2, 3, 8]) == "1-3, 8"


NOTE_AT = "2026-12-19T03:10:00Z"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_line_left_behind_says_what_went_where_and_is_read_back():
    from lobstertools import history
    moved = [b"### 1 March 2026 \xe2\x80\x94 Seeds\n", b"Sown.\n"]
    note = history.note(NOTE_AT, moved, 5, 'old/café "x".md', ["1 March 2026 — Seeds"], {})
    digest = hashlib.sha256(b"".join(moved)).hexdigest()
    assert note == ('Moved by move-history on 2026-12-19T03:10:00Z: 2 lines (34 bytes) to lines 5-6 of '
                    '"old/café \\"x\\".md", SHA-256 %s. It held "1 March 2026 — Seeds".\n'
                    % digest).encode()
    assert history.notes([b"x\n", note, b"\n"]) == [
        history.Note(1, NOTE_AT, 2, 5, 6, 'old/café "x".md', digest)]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_line_left_behind_names_the_first_and_last_heading_and_the_numbers():
    from lobstertools import history
    note = history.note(NOTE_AT, [b"a\n"], 1, "old/p.md", ["Beds", "Deep", "x" * 100],
                        {"Settled": [1, 2, 3], "open questions": [7]}).decode()
    assert note.endswith(' It held 3 headings, "Beds" to "%s…". "Settled" 1-3; open questions 7.\n'
                         % ("x" * 80))
    assert history.notes([note.encode()])[0].count == 1


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_line_that_only_looks_like_one_left_behind_is_not_read():
    from lobstertools import history
    good = history.note(NOTE_AT, [b"a\n"], 1, "old/p.md", [], {})
    assert len(history.notes([good])) == 1
    for bad in (b"> " + good, good.replace(b"SHA-256 ", b"SHA-256 z"), good.replace(b"1 line", b"x line"),
                good.replace(b"on 2026", b"on yesterday 2026")):
        assert history.notes([bad]) == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("ending", [b"", b"\n"])
@pytest.mark.parametrize("old", [b"", b"earlier\n", b"earlier, no newline"])
def test_moved_and_kept_put_together_are_the_original(old, ending):
    from lobstertools import history
    data = b"one\n\ntwo\nthree\ncaf\xc3\xa9 \xff\r\nfive" + ending
    plan = history.Move(history.split(data), [(1, 2), (3, 6)], old, "old/p.md", NOTE_AT)
    assert plan.history.startswith(old)
    assert plan.history.endswith(b"\nthree\ncaf\xc3\xa9 \xff\r\nfive" + ending)
    assert plan.kept.startswith(b"one\nMoved by move-history on ")
    assert history.together(plan.kept, plan.history, plan.written) == data
    assert all(history.holds(plan.history, note) for note in plan.written)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_history_that_lost_or_changed_a_byte_does_not_hold_what_was_moved():
    from lobstertools import history
    plan = history.Move([b"a\n", b"b\n", b"c\n"], [(0, 2)], b"", "old/p.md", NOTE_AT)
    note = plan.written[0]
    assert history.holds(plan.history + b"more\n", note)
    assert not history.holds(b"a\nB\n", note)
    assert not history.holds(b"a\n", note)
    assert not history.holds(b"", note)
