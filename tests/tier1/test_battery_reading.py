"""battery: what it makes of `pmset -g batt`'s output (Request 53 from bernstein; PLAN.md
"Settled" 91). Every output here is invented and hand-written, the battery's id included."""
import json

import pytest

from lobstertools import battery

ON_BATTERY = ("Now drawing from 'Battery Power'\n"
              " -InternalBattery-0 (id=4242424)\t73%; discharging; 4:41 remaining present: true\n")
NO_ESTIMATE = ("Now drawing from 'Battery Power'\n"
               " -InternalBattery-0 (id=4242424)\t64%; discharging; (no estimate) present: true\n")
CHARGING = ("Now drawing from 'AC Power'\n"
            " -InternalBattery-0 (id=4242424)\t80%; charging; 1:02 remaining present: true\n")
FULL = ("Now drawing from 'AC Power'\n"
        " -InternalBattery-0 (id=4242424)\t100%; charged; 0:00 remaining present: true\n")
NOT_CHARGING = ("Now drawing from 'AC Power'\n"
                " -InternalBattery-0 (id=4242424)\t80%; AC attached; not charging present: true\n")
FINISHING = ("Now drawing from 'AC Power'\n"
             " -InternalBattery-0 (id=4242424)\t99%; finishing charge; 0:07 remaining present: true\n")
NO_BATTERY = "Now drawing from 'AC Power'\n"


def test_on_battery_with_an_estimate():
    reading = battery.read(ON_BATTERY)
    assert reading == battery.Reading(True, 73, "battery", False, 281)
    assert battery.line(reading) == ("Battery 73%, on battery, not charging, about 4 h 41 min left "
                                     "(macOS's estimate).")


def test_on_battery_with_no_estimate_yet():
    reading = battery.read(NO_ESTIMATE)
    assert reading == battery.Reading(True, 64, "battery", False, None)
    assert battery.line(reading) == ("Battery 64%, on battery, not charging, no estimate of the "
                                     "time left yet.")


def test_on_mains_and_charging_gives_no_time_left():
    reading = battery.read(CHARGING)
    assert reading == battery.Reading(True, 80, "mains", True, None)
    assert battery.line(reading) == "Battery 80%, on mains power, charging."


def test_on_mains_and_full():
    reading = battery.read(FULL)
    assert reading == battery.Reading(True, 100, "mains", False, None)
    assert battery.line(reading) == "Battery 100%, on mains power, not charging."


def test_on_mains_and_not_charging():
    assert battery.read(NOT_CHARGING) == battery.Reading(True, 80, "mains", False, None)


def test_finishing_its_charge_counts_as_charging():
    assert battery.read(FINISHING) == battery.Reading(True, 99, "mains", True, None)


def test_no_battery_at_all():
    reading = battery.read(NO_BATTERY)
    assert reading == battery.Reading(False, None, "mains", False, None)
    assert battery.line(reading) == "No battery: this Mac runs on mains power only."


def test_an_estimate_under_an_hour_is_given_in_minutes():
    text = ON_BATTERY.replace("73%", "9%").replace("4:41", "0:25")
    assert battery.line(battery.read(text)) == ("Battery 9%, on battery, not charging, about 25 "
                                                "min left (macOS's estimate).")


def test_a_final_newline_or_none_and_windows_line_ends_read_the_same():
    assert battery.read(ON_BATTERY.rstrip("\n")) == battery.read(ON_BATTERY)
    assert battery.read(ON_BATTERY.replace("\n", "\r\n")) == battery.read(ON_BATTERY)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_facts_for_json_say_what_the_line_says():
    """Changed for Request 70: the facts gain "warning", null when macOS gives none."""
    assert battery.facts(battery.read(ON_BATTERY)) == {
        "battery": True, "percent": 73, "power": "battery", "charging": False, "minutes_left": 281,
        "warning": None}
    assert battery.facts(battery.read(CHARGING)) == {
        "battery": True, "percent": 80, "power": "mains", "charging": True, "minutes_left": None,
        "warning": None}
    assert battery.facts(battery.read(NO_BATTERY)) == {
        "battery": False, "percent": None, "power": "mains", "charging": False,
        "minutes_left": None, "warning": None}
    assert list(battery.facts(battery.read(ON_BATTERY))) == [
        "battery", "percent", "power", "charging", "minutes_left", "warning"]
    json.dumps(battery.facts(battery.read(ON_BATTERY)))


NOT_UNDERSTOOD = {
    "nothing at all": "",
    "another first line": "Currently drawing from 'Battery Power'\n",
    "on its battery with no battery line": "Now drawing from 'Battery Power'\n",
    "a power source it does not know": (
        "Now drawing from 'UPS Power'\n"
        " -InternalBattery-0 (id=4242424)\t73%; discharging; 4:41 remaining present: true\n"),
    "a state it does not know": (
        "Now drawing from 'Battery Power'\n"
        " -InternalBattery-0 (id=4242424)\t73%; resting; 4:41 remaining present: true\n"),
    "two battery lines": (
        "Now drawing from 'Battery Power'\n"
        " -InternalBattery-0 (id=4242424)\t73%; discharging; 4:41 remaining present: true\n"
        " -InternalBattery-1 (id=5353535)\t70%; discharging; 4:00 remaining present: true\n"),
    "a charge over 100": ON_BATTERY.replace("73%", "173%"),
    "a charge that is not a number": ON_BATTERY.replace("73%", "lots"),
    "a charge with a fraction": ON_BATTERY.replace("73%", "73.5%"),
    "a time that is not a time": ON_BATTERY.replace("4:41", "soon"),
    "minutes over 59": ON_BATTERY.replace("4:41", "4:71"),
    "a battery that is not present": ON_BATTERY.replace("present: true", "present: false"),
    "a line that is not a battery's": "Now drawing from 'AC Power'\nSomething new from macOS\n",
    "no tab before the charge": ON_BATTERY.replace("\t", " "),
}


@pytest.mark.parametrize("name", sorted(NOT_UNDERSTOOD))
def test_output_it_cannot_understand_is_refused_and_no_figure_guessed(name):
    with pytest.raises(battery.NotUnderstood):
        battery.read(NOT_UNDERSTOOD[name])


def test_the_battery_id_is_masked_wherever_the_output_is_shown():
    assert battery.masked(ON_BATTERY) == ON_BATTERY.replace("4242424", "…")
    assert "4242424" not in battery.masked(NOT_UNDERSTOOD["two battery lines"])
    assert "5353535" not in battery.masked(NOT_UNDERSTOOD["two battery lines"])
    assert battery.masked("no id here\n") == "no id here\n"


# Request 70 ("Settled" 96): macOS's Battery Warning line, and lines battery does not know after the
# battery's own line.

WARNED = ("Now drawing from 'Battery Power'\n"
          " -InternalBattery-0 (id=4242424)\t9%; discharging; 0:45 remaining present: true\n"
          "\tBattery Warning: Early\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_battery_warning_is_read_and_ends_the_line():
    reading = battery.read(WARNED)
    assert reading == battery.Reading(True, 9, "battery", False, 45, "Early")
    assert battery.line(reading) == ("Battery 9%, on battery, not charging, about 45 min left "
                                     "(macOS's estimate); macOS's battery warning: Early.")
    assert battery.passed_over(WARNED) == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_final_warning_and_its_spaces_trimmed():
    reading = battery.read(WARNED.replace("Warning: Early", "Warning:   Final  "))
    assert reading.warning == "Final"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_warning_follows_no_estimate_and_mains_power_too():
    no_estimate = WARNED.replace("0:45 remaining", "(no estimate)")
    assert battery.line(battery.read(no_estimate)) == (
        "Battery 9%, on battery, not charging, no estimate of the time left yet; macOS's battery "
        "warning: Early.")
    mains = WARNED.replace("Battery Power", "AC Power").replace("discharging", "charging")
    assert battery.line(battery.read(mains)) == ("Battery 9%, on mains power, charging; macOS's "
                                                 "battery warning: Early.")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_facts_for_json_give_the_warning_or_null():
    assert battery.facts(battery.read(WARNED)) == {
        "battery": True, "percent": 9, "power": "battery", "charging": False, "minutes_left": 45,
        "warning": "Early"}
    assert battery.facts(battery.read(ON_BATTERY))["warning"] is None
    assert battery.facts(battery.read(NO_BATTERY))["warning"] is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_line_it_does_not_know_after_the_battery_line_is_passed_over_and_given_back_masked():
    text = ON_BATTERY + "\tCharge held at 80% (id=777)  \n" + "\tBattery Warning: Early\n"
    reading = battery.read(text)
    assert reading == battery.Reading(True, 73, "battery", False, 281, "Early")
    assert battery.passed_over(text) == ["Charge held at 80% (id=…)"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_warning_line_with_no_word_is_a_line_it_does_not_know():
    text = ON_BATTERY + "\tBattery Warning:\n"
    assert battery.read(text).warning is None
    assert battery.passed_over(text) == ["Battery Warning:"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_nothing_is_passed_over_in_output_it_reads_as_before():
    assert battery.passed_over(ON_BATTERY) == []
    assert battery.passed_over(NO_BATTERY) == []
    assert battery.passed_over("") == []


# Guards: refused before the change and still refused after it (open question 135), so not marked.

@pytest.mark.parametrize("text", [
    ("Now drawing from 'Battery Power'\n\tBattery Warning: Early\n"
     " -InternalBattery-0 (id=4242424)\t9%; discharging; 0:45 remaining present: true\n"),
    "Now drawing from 'Battery Power'\n\tBattery Warning: Early\n",
    "Now drawing from 'AC Power'\nSomething new from macOS\n\tBattery Warning: Early\n",
])
def test_an_unknown_line_before_the_battery_line_or_no_battery_line_is_still_refused(text):
    with pytest.raises(battery.NotUnderstood):
        battery.read(text)
