"""A length of time as a person writes it, on the command line or in a setting: 90s, 10m, 1h."""
import argparse
import re

WRITTEN = re.compile(r"([0-9]+(?:\.[0-9]+)?)([smh])\Z")
SECONDS = {"s": 1, "m": 60, "h": 3600}


class BadLength(ValueError):
    pass


def parse(text):
    """TEXT in seconds; BadLength, saying what to write, for anything but a number above 0 and its unit."""
    found = WRITTEN.match(text)
    seconds = float(found[1]) * SECONDS[found[2]] if found else 0
    if not seconds:
        raise BadLength("%r is not a length of time: give a number above 0 and s, m or h, such as 90s, 10m or 1h"
                        % text)
    return seconds


def argument(text):
    """`parse` as an argparse type, whose refusal keeps its words."""
    try:
        return parse(text)
    except BadLength as error:
        raise argparse.ArgumentTypeError(error) from None
