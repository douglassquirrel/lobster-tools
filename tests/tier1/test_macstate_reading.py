"""mac-state: reading what `top` and `sysctl` print (every figure here is invented)."""

import pytest

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")

K, M, G = 1024, 1024**2, 1024**3

TOP = """Processes: 700 total, 3 running, 697 sleeping, 3000 threads
2026/12/26 02:00:00
Load Avg: 5.00, 6.00, 7.00
PhysMem: 15G used (2880M wired, 6070M compressor), 201M unused.

PID    MEM
101    19G
102    2061M+
103    512K-
"""


def ms():
    from lobstertools import macstate

    return macstate


@pytest.mark.parametrize(
    "text,size",
    [("512K", 512 * K), ("2061M", 2061 * M), ("19G", 19 * G), ("1.5G", G + G // 2),
     ("0B", 0), ("3M+", 3 * M), ("3M-", 3 * M), ("2T", 2 * 1024 * G)],
)
def test_a_size_is_read_with_its_unit(text, size):
    assert ms().parse_size(text) == size


@pytest.mark.parametrize("text", ["", "N/A", "12", "12Q", "G", "-1M", "1.2.3M", "nanG", "infG"])
def test_a_size_that_cannot_be_read_is_none(text):
    assert ms().parse_size(text) is None


def test_the_largest_program_is_the_row_with_the_most_memory():
    assert ms().parse_top(TOP) == (101, 19 * G)


def test_the_rows_need_not_be_in_order():
    assert ms().parse_top("PID    MEM\n5  1M\n6  3G\n7  2M\n") == (6, 3 * G)


@pytest.mark.parametrize(
    "text",
    ["", "no table here\n", "PID    MEM\n", "101    19G\n", "PID    MEM\n101    lots\n102 1M\n",
     "PID    MEM\nabc    1M\n", "PID    MEM\n101\n"],
)
def test_a_table_that_cannot_be_read_whole_gives_no_largest_program(text):
    assert ms().parse_top(text) is None


def test_swap_in_use_and_its_total_are_read():
    text = "total = 5120.00M  used = 4376.56M  free = 743.44M  (encrypted)\n"
    assert ms().parse_swap(text) == (int(4376.56 * M), 5120 * M)


def test_no_swap_is_a_figure_and_not_unknown():
    assert ms().parse_swap("total = 0.00M  used = 0.00M  free = 0.00M\n") == (0, 0)


@pytest.mark.parametrize(
    "text",
    ["", "total = 5120.00M  free = 1.00M", "total = lots  used = 1.00M", "used = 1.00M"],
)
def test_swap_that_cannot_be_read_is_none(text):
    assert ms().parse_swap(text) is None
