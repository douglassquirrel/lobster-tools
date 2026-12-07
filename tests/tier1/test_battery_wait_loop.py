"""battery wait's loop, with a fake wall clock and no real sleep (Request 53 from bernstein;
PLAN.md "Settled" 91)."""
import pytest

from lobstertools import battery


def on_battery(percent):
    return battery.Reading(True, percent, "battery", False, None)


def on_mains(percent):
    return battery.Reading(True, percent, "mains", True, None)


class Fakes:
    """A wall clock that advances by each sleep (and by any jump planned for a moment), and a
    look that answers from a list, one per look, the last answer repeating. `times` is the clock
    at each look."""

    def __init__(self, answers, start=1000.0, jumps=None):
        self.time, self.answers, self.jumps = start, list(answers), dict(jumps or {})
        self.sleeps, self.times = [], []

    def clock(self):
        return self.time

    def sleep(self, seconds):
        assert seconds > 0
        self.sleeps.append(seconds)
        self.time += seconds
        self.time += self.jumps.pop(len(self.sleeps), 0)

    def look(self):
        self.times.append(self.time)
        answer = self.answers[min(len(self.times), len(self.answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer


def wait(fakes, below=30, timeout=600, every=60):
    return battery.wait_below(fakes.look, fakes.clock, fakes.sleep, below, timeout, every)


def test_returns_at_once_without_sleeping_when_already_low_on_battery():
    fakes = Fakes([on_battery(25)])
    assert wait(fakes) == on_battery(25)
    assert fakes.sleeps == [] and len(fakes.times) == 1


def test_on_mains_power_it_goes_on_waiting_whatever_the_charge_then_returns_on_battery():
    fakes = Fakes([on_mains(25), on_mains(25), on_battery(25)])
    assert wait(fakes) == on_battery(25)
    assert fakes.times == [1000, 1060, 1120]


def test_returns_on_the_look_that_first_finds_it_under_and_says_that_figure():
    fakes = Fakes([on_battery(40), on_battery(31), on_battery(29), on_battery(5)])
    assert wait(fakes) == on_battery(29)
    assert len(fakes.times) == 3


def test_at_the_level_exactly_is_not_under_it():
    fakes = Fakes([on_battery(30)])
    assert wait(fakes, below=30, timeout=180) is None
    assert wait(Fakes([on_battery(30)]), below=31) == on_battery(30)


def test_gives_up_at_the_timeout_with_none_having_looked_a_last_time():
    fakes = Fakes([on_battery(80)])
    assert wait(fakes, timeout=150) is None
    assert fakes.times == [1000, 1060, 1120, 1150]


def test_a_low_battery_found_by_the_last_look_at_the_timeout_is_still_reported():
    fakes = Fakes([on_battery(80), on_battery(80), on_battery(80), on_battery(12)])
    assert wait(fakes, timeout=150) == on_battery(12)


def test_timeout_zero_never_gives_up():
    fakes = Fakes([on_mains(50)] * 400 + [on_battery(20)])
    assert wait(fakes, timeout=0) == on_battery(20)
    assert len(fakes.times) == 401


def test_every_sets_how_often_it_looks():
    fakes = Fakes([on_battery(80)])
    assert wait(fakes, timeout=40, every=10) is None
    assert fakes.times == [1000, 1010, 1020, 1030, 1040]


def test_it_sleeps_in_short_pieces_so_a_jump_of_the_clock_is_seen_soon():
    fakes = Fakes([on_battery(80), on_battery(20)])
    wait(fakes)
    assert max(fakes.sleeps) <= 5 and sum(fakes.sleeps) == 60


def test_after_the_mac_has_slept_it_looks_at_once_not_after_the_rest_of_the_interval():
    # ten seconds into the first interval of 60 the wall clock jumps an hour: the Mac slept
    fakes = Fakes([on_battery(80), on_battery(20)], jumps={2: 3600})
    assert wait(fakes, timeout=0) == on_battery(20)
    assert fakes.sleeps == [5, 5]
    assert fakes.times == [1000, 4610]


def test_a_sleep_past_the_timeout_still_looks_once_before_giving_up():
    fakes = Fakes([on_battery(80), on_battery(20)], jumps={1: 7200})
    assert wait(fakes, timeout=600) == on_battery(20)
    fakes = Fakes([on_battery(80), on_mains(20)], jumps={1: 7200})
    assert wait(fakes, timeout=600) is None
    assert len(fakes.times) == 2


def test_a_clock_that_goes_backwards_makes_it_look_at_once():
    fakes = Fakes([on_battery(80), on_battery(20)], jumps={1: -5000})
    assert wait(fakes, timeout=0) == on_battery(20)
    assert fakes.sleeps == [5]


def test_a_mac_with_no_battery_is_never_low():
    assert wait(Fakes([battery.Reading(False, None, "mains", False, None)]), timeout=60) is None


def test_a_look_that_cannot_be_read_stops_the_wait():
    fakes = Fakes([on_battery(80), battery.NotUnderstood()])
    with pytest.raises(battery.NotUnderstood):
        wait(fakes)
    assert len(fakes.times) == 2
