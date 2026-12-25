"""A length of time given on the command line or in a setting: 90s, 10m, 1h."""
import pytest

WAITING = pytest.mark.xfail(strict=True, reason="waiting for the code")


@WAITING
@pytest.mark.parametrize("text, seconds", [("90s", 90), ("10m", 600), ("1h", 3600), ("1.5m", 90)])
def test_a_length_of_time_is_a_number_and_its_unit(text, seconds):
    from lobstertools import durations
    assert durations.parse(text) == seconds


@WAITING
@pytest.mark.parametrize("text", ["", "10", "10x", "-5m", "m", "10 m", "0m", "0.0s", "1e3s", "١m", "10m\n"])
def test_anything_else_is_refused_with_what_to_write(text):
    from lobstertools import durations
    with pytest.raises(durations.BadLength) as refused:
        durations.parse(text)
    assert str(refused.value) == ("%r is not a length of time: give a number above 0 and s, m or h, such as 90s, "
                                  "10m or 1h" % text)
