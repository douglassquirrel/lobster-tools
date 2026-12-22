"""Counting the list items of an entry that start with a time or a date (Request 128; PLAN.md
"`move-history`", "One entry of dated list items"). Invented text only."""
import pytest

from lobstertools import history

waiting = pytest.mark.xfail(strict=True, reason="waiting for the code")


@waiting
def test_items_that_start_with_a_time_or_a_date_are_counted_and_no_others():
    data = (b"# D\n## 1 December 2026\n"
            b"- 15:38Z (22 Dec) \xe2\x80\x94 a\n"
            b"* 22 Dec: b\n"
            b"1. 2026-12-22 c\n"
            b"+ 22 December 2026 d\n"
            b"  - 09:05 nested\n"
            b"- plain item\n"
            b"- a long beginning that runs past thirty chars 15:38\n"
            b"Not an item 15:38\n"
            b"```\n- 15:38Z in a block\n```\n")
    lines = history.split(data)
    (entry,) = history.entries(lines)
    assert history.dated_items(lines, entry) == 5


@waiting
def test_an_entry_with_no_items_counts_none():
    lines = history.split(b"## Log\n### 1 March 2026\nJust prose, 15:38.\n")
    (entry,) = history.entries(lines)
    assert history.dated_items(lines, entry) == 0
