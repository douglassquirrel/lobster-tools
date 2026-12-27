"""mac-state: the line, the second line past a mark, the log row (every figure here is invented)."""

import pytest

G = 1024**3
TELL = "TELL SQUIRREL: the Mac's load: "


def ms():
    from lobstertools import macstate

    return macstate


def reading(**changes):
    figures = {"load": 5.324, "cores": 8, "swap_used": int(4.3 * G), "swap_total": 5 * G,
                   "program": "Some Program", "program_bytes": 2 * G, "disk_free": 100 * G, "disk_total": 500 * G}
    figures.update(changes)
    return ms().Reading(**figures)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_line_gives_the_three_figures():
    assert ms().line(reading()) == (
        "load 5.32 (15 min average) on 8 cores; swap 4.3 GB used of 5.0 GB; "
        "largest program: Some Program, 2.0 GB; disk 100.0 GB free of 500.0 GB"
    )


@pytest.mark.parametrize(
    "changes,piece",
    [
        ({"load": None}, "load unknown (15 min average) on 8 cores; "),
        ({"cores": None}, "load 5.32 (15 min average) on an unknown number of cores; "),
        ({"swap_used": None, "swap_total": None}, "; swap unknown; "),
        ({"program": None, "program_bytes": None}, "; largest program: unknown"),
        ({"program": None}, "; largest program: name unknown, 2.0 GB"),
        ({"swap_used": 0, "swap_total": 0}, "; swap 0.0 GB used of 0.0 GB; "),
    ],
)
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_figure_that_cannot_be_read_is_said_and_the_others_are_given(changes, piece):
    assert piece in ms().line(reading(**changes))


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_name_cannot_break_the_line_or_the_log():
    odd = reading(program="a\tb\nc\x1b$(x) é")
    assert "a?b?c?$(x) é, 2.0 GB" in ms().line(odd)
    row = ms().log_row("2026-12-26T02:10:00Z", odd)
    assert row.count("\t") == 7 and row.count("\n") == 1 and "a?b?c?$(x) é" in row


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_no_mark_tells_nobody():
    assert ms().tell(reading(load=200.0, program_bytes=90 * G), None, None) is None


@pytest.mark.parametrize("load", [8.0, 8.004, 7.99])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_load_that_is_not_over_the_mark_as_shown_tells_nobody(load):
    assert ms().tell(reading(load=load), 8.0, None) is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_load_just_over_the_mark_is_told():
    assert ms().tell(reading(load=8.01), 8.0, None) == (
        TELL + "a mark is passed: the 15-minute average 8.01 is 0.01 over the load mark of 8."
    )


@pytest.mark.parametrize("size", [10 * G, int(10.04 * G), 9 * G])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_program_that_is_not_over_the_mark_as_shown_tells_nobody(size):
    assert ms().tell(reading(program_bytes=size), None, 10.0) is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_program_over_the_mark_is_told_by_name():
    assert ms().tell(reading(program_bytes=19 * G), None, 10.5) == (
        TELL + "a mark is passed: "
        "Some Program, at 19.0 GB, is 8.50 GB over the program mark of 10.5 GB."
    )


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_both_marks_passed_are_told_on_one_line():
    assert ms().tell(reading(load=9.5, program=None, program_bytes=19 * G), 8.0, 10.0) == (
        TELL + "a mark is passed: "
        "the 15-minute average 9.50 is 1.50 over the load mark of 8; "
        "a program whose name is unknown, at 19.0 GB, is 9.00 GB over the program mark of 10 GB."
    )


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_mark_passed_and_the_other_not():
    said = ms().tell(reading(load=9.0, program_bytes=2 * G), 8.0, 10.0)
    assert "load mark" in said and "program mark" not in said


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_mark_whose_figure_is_unknown_is_told_as_unchecked():
    nothing = reading(load=None, program=None, program_bytes=None)
    assert ms().tell(nothing, 8.0, 10.0) == (
        TELL + "a mark could not be checked: "
        "the load mark of 8 (the 15-minute average is unknown); "
        "the program mark of 10 GB (the largest program is unknown)."
    )


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_mark_passed_and_one_unchecked_are_told_together():
    said = ms().tell(reading(load=9.0, program=None, program_bytes=None), 8.0, 10.0)
    assert said == (
        TELL + "a mark is passed: the 15-minute average 9.00 is 1.00 over the load mark of 8; "
        "a mark could not be checked: the program mark of 10 GB (the largest program is unknown)."
    )


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_unknown_figure_under_no_mark_tells_nobody():
    assert ms().tell(reading(load=None, program=None, program_bytes=None), None, None) is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_log_row_is_tab_separated_in_a_fixed_order():
    assert ms().log_row("2026-12-26T02:10:00Z", reading()) == (
        "2026-12-26T02:10:00Z\t5.32\t8\t4.3\t5.0\tSome Program\t2.0\t100.0\n"
    )


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_unknown_figure_is_written_as_unknown():
    nothing = reading(load=None, cores=None, swap_used=None, swap_total=None,
                      program=None, program_bytes=None, disk_free=None, disk_total=None)
    assert ms().log_row("2026-12-26T02:10:00Z", nothing) == (
        "2026-12-26T02:10:00Z" + "\tunknown" * 7 + "\n"
    )


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_json_figures_are_rounded_as_the_line_rounds_them():
    assert ms().as_dict(reading(), None) == {
        "load_15_min": 5.32, "cores": 8, "swap_used_gb": 4.3, "swap_total_gb": 5.0,
        "largest_program": "Some Program", "largest_program_gb": 2.0, "disk_free_gb": 100.0, "disk_total_gb": 500.0,
        "tell": None,
    }


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_json_gives_null_for_unknown_and_carries_the_second_line():
    nothing = reading(load=None, swap_used=None, swap_total=None, program_bytes=None, program=None)
    said = ms().as_dict(nothing, "TELL SQUIRREL: x")
    assert said["load_15_min"] is None and said["swap_used_gb"] is None
    assert said["largest_program_gb"] is None and said["tell"] == "TELL SQUIRREL: x"
