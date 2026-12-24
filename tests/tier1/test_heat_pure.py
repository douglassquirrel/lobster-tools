"""heat's pure parts: the wait's loop with a fake clock and no real sleep, the line, the wait on a
descriptor (Request 123; PLAN.md "`heat`")."""
import importlib
import os

import pytest

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")


@pytest.fixture
def heat():
    return importlib.import_module("lobstertools.heat")


class Fakes:
    """A wall clock advanced by each pause (and by any jump planned for one), and a look that
    answers from a list, one per look, the last repeating."""

    def __init__(self, levels, jumps=None):
        self.time, self.levels, self.jumps = 1000.0, list(levels), dict(jumps or {})
        self.pauses, self.looks = [], 0

    def clock(self):
        return self.time

    def look(self):
        self.looks += 1
        return self.levels[min(self.looks, len(self.levels)) - 1]

    def pause(self, seconds):
        assert seconds > 0
        self.pauses.append(seconds)
        self.time += seconds + self.jumps.pop(len(self.pauses), 0)


def wait(heat, fakes, reached, timeout=2700):
    return heat.wait_until(fakes.look, fakes.pause, fakes.clock, reached, timeout)


def test_returns_only_when_the_level_is_reached(heat):
    fakes = Fakes([0, 1, 0, 1, 2])
    assert wait(heat, fakes, lambda level: level >= 2) == (2, True)
    assert fakes.looks == 5


def test_returns_at_once_without_a_pause_when_it_is_so_already(heat):
    fakes = Fakes([3])
    assert wait(heat, fakes, lambda level: level >= 2) == (3, True)
    assert fakes.pauses == []


def test_the_timeout_gives_the_last_level_after_one_last_look(heat):
    fakes = Fakes([0, 1])
    assert wait(heat, fakes, lambda level: level >= 2, timeout=90) == (1, False)
    assert fakes.pauses == [60, 30] and fakes.looks == 3


def test_a_level_reached_at_the_last_look_counts(heat):
    fakes = Fakes([0, 0, 2])
    assert wait(heat, fakes, lambda level: level >= 2, timeout=90) == (2, True)


def test_no_limit_goes_on_past_any_time(heat):
    fakes = Fakes([0] * 200 + [4])
    assert wait(heat, fakes, lambda level: level >= 2, timeout=0) == (4, True)
    assert set(fakes.pauses) == {60}


def test_the_time_the_mac_slept_counts_towards_the_timeout(heat):
    fakes = Fakes([0], jumps={1: 5000})
    assert wait(heat, fakes, lambda level: level >= 2, timeout=300) == (0, False)
    assert fakes.looks == 2


@pytest.mark.parametrize("power, percent, tail", [
    ("battery", 62, "on battery, charge 62%"),
    ("mains", 80, "on mains power, charge 80%"),
    ("mains", None, "on mains power, no battery"),
    (None, None, "battery or mains power not known"),
])
def test_the_line_says_the_power_and_the_charge(heat, power, percent, tail):
    assert heat.line(heat.Reading(1, power, percent)) == "Heat level 1, moderate; %s." % tail


def test_a_notice_ends_the_pause_and_is_taken_off_the_descriptor(heat):
    ours, theirs = os.pipe()
    try:
        os.write(theirs, b"\0\0\0\5")
        assert heat.wait_for_notice(ours, 0) is True
        assert heat.wait_for_notice(ours, 0) is False
    finally:
        os.close(ours)
        os.close(theirs)


def test_notices_that_have_ended_are_an_error_and_not_a_busy_loop(heat):
    ours, theirs = os.pipe()
    os.close(theirs)
    try:
        with pytest.raises(heat.Cannot, match="stopped sending"):
            heat.wait_for_notice(ours, 0)
    finally:
        os.close(ours)
