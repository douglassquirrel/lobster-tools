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


def test_the_facts_for_json_say_what_the_line_says():
    assert battery.facts(battery.read(ON_BATTERY)) == {
        "battery": True, "percent": 73, "power": "battery", "charging": False, "minutes_left": 281}
    assert battery.facts(battery.read(CHARGING)) == {
        "battery": True, "percent": 80, "power": "mains", "charging": True, "minutes_left": None}
    assert battery.facts(battery.read(NO_BATTERY)) == {
        "battery": False, "percent": None, "power": "mains", "charging": False,
        "minutes_left": None}
    assert list(battery.facts(battery.read(ON_BATTERY))) == [
        "battery", "percent", "power", "charging", "minutes_left"]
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
