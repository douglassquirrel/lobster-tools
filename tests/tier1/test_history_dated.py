"""move-history's entries in a diary with no `## Log` (Request 126; PLAN.md "`move-history`", "A diary with
no `## Log`"): each `## ` heading with a date is an entry. Invented text only."""
import datetime

import pytest

from lobstertools import history

DAY = datetime.date
DATED = (b"# Diary\n\nOpening.\n\n## 1 March 2026, 10:00Z: Seeds\na\n## 2 March 2026: Rain\nb\n"
         b"## 5 March 2026: Sun\nc\n")
LOG_SAID = ('entries: the "###" headings under "## Log"; the dated "## " headings outside it are not '
            'entries')
DATED_SAID = 'entries: the dated "## " headings (there is no "## Log")'

waiting = pytest.mark.xfail(strict=True, reason="waiting for the code")


def entries(data):
    return history.entries(history.split(data))


def said(data):
    return history.layout_line(history.split(data))


@waiting
def test_with_no_log_the_dated_level_two_headings_are_the_entries():
    found = entries(DATED)
    assert [(e.start, e.end, e.date) for e in found] == [
        (4, 6, DAY(2026, 3, 1)), (6, 8, DAY(2026, 3, 2)), (8, 10, DAY(2026, 3, 5))]
    assert found[0].heading == "1 March 2026, 10:00Z: Seeds"


@waiting
def test_an_undated_heading_goes_with_the_entry_before_and_where_things_stand_is_never_one():
    data = (b"# D\n## Where things stand, 20 March 2026\nok\n## 1 March 2026\na\n## Notes\nn\n"
            b"## 2 March 2026\nb\n")
    assert [(e.start, e.end, e.date) for e in entries(data)] == [
        (3, 7, DAY(2026, 3, 1)), (7, 9, DAY(2026, 3, 2))]


@waiting
def test_the_entries_end_at_a_level_one_heading():
    data = b"## 1 March 2026\na\n## 2 March 2026\nb\n# Appendix\nz\n## 9 March 2026\ny\n"
    assert [(e.start, e.end) for e in entries(data)] == [(0, 2), (2, 4)]


def test_a_log_heading_wins_over_dated_headings_outside_it():
    data = b"## 9 March 2026 above\nx\n## Log\n### 1 March 2026\na\n### 2 March 2026\nb\n"
    assert [(e.start, e.end) for e in entries(data)] == [(3, 5), (5, 7)]


@waiting
def test_a_file_with_neither_is_refused_with_the_reason_and_another_way():
    data = b"# Diary\n## Entries\n- 15:38Z (22 Dec) \xe2\x80\x94 did a thing\n- 16:00Z (22 Dec) \xe2\x80\x94 more\n"
    with pytest.raises(history.Refused) as refused:
        entries(data)
    assert str(refused.value) == (
        'no "## Log" heading, and no "## " heading with a date; entries are headings, and a dated '
        "list item is not taken (where one ends, and its year when it gives none, would be "
        "guesses): give the lines to move with move-history plan FILE --lines A-B")


@waiting
@pytest.mark.parametrize("data, line", [
    (DATED, DATED_SAID),
    (b"## 9 March 2026 above\nx\n## Log\n### 1 March 2026\na\n", LOG_SAID),
    (b"# D\n## Where things stand, 9 March 2026\nok\n## Log\n### 1 March 2026\na\n", None),
    (b"# D\n## Log\n### 1 March 2026\na\n", None),
])
def test_the_line_saying_which_headings_are_the_entries(data, line):
    assert said(data) == line
