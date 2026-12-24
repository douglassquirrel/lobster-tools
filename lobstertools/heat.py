"""heat: say how hot the Mac is by macOS's own level, and wait until it reaches a level (Request 123;
PLAN.md "`heat`").

It only reads: it writes, changes and stops nothing, and starts no program of its own. The level is
macOS's thermal pressure level, read through its notification library, notify(3), which is in every
Mac's system library: heat registers for the level's name once, reads the level through that
registration, and sleeps until macOS says it changed. The registration comes before the first
reading, so a change between a reading and the sleep is not missed. The battery is read by battery.py.
"""
import argparse
import collections
import ctypes
import json
import math
import os
import re
import select
import sys
import time

from lobstertools import battery
from lobstertools.once import Parser

PROG = "heat"
EXIT_OK, EXIT_CANNOT, EXIT_TIMEOUT, EXIT_STOPPED = 0, 4, 5, 130
KEY = b"com.apple.system.thermalpressurelevel"
WORDS = ("nominal", "moderate", "heavy", "trapping", "sleeping")   # OSThermalNotification.h, the Mac's
LEVEL = re.compile(r"[0-4]\Z", re.ASCII)
AGAIN = 60   # seconds without a notice before the level is read again all the same

Reading = collections.namedtuple("Reading", "level power percent")


class Cannot(Exception):
    """The heat level cannot be read; str() is what to tell the person."""


def library():
    """The Mac's system library, which holds notify(3)."""
    return ctypes.CDLL(None)


def wait_for_notice(fd, seconds):
    """Sleep until macOS says the level changed (True) or `seconds` pass (False)."""
    if not select.select([fd], [], [], seconds)[0]:
        return False
    if not os.read(fd, 4096):
        raise Cannot("macOS stopped sending notices of the heat level, so the wait has ended. Start "
                     "it again.")
    return True


platform = sys.platform
clock = time.time


class Thermometer:
    """One registration for the level's name: level() reads it, pause() waits for a change."""

    def __init__(self):
        if platform != "darwin":
            raise Cannot("this command is for a session on the Mac: it reads macOS's own heat level, "
                         "and this machine is not a Mac (it is %s). Run it from a session on the Mac."
                         % platform)
        fd, token = ctypes.c_int(-1), ctypes.c_int(-1)
        try:
            calls = library()
            register, self.get_state = (calls.notify_register_file_descriptor,
                                        calls.notify_get_state)
        except (OSError, AttributeError) as error:
            raise Cannot("macOS's notification library could not be used (%s), so the heat level "
                         "cannot be read." % error) from None
        register.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.c_int,
                             ctypes.POINTER(ctypes.c_int)]
        self.get_state.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint64)]
        checked(register(KEY, ctypes.byref(fd), 0, ctypes.byref(token)))
        self.fd, self.token = fd.value, token.value

    def level(self):
        state = ctypes.c_uint64()
        checked(self.get_state(self.token, ctypes.byref(state)))
        if state.value >= len(WORDS):
            raise Cannot("macOS gave %d as the heat level, which is not one of the five it has on a "
                         "Mac (0 to 4), so no level is given." % state.value)
        return state.value

    def pause(self, seconds):
        wait_for_notice(self.fd, seconds)


def checked(status):
    if status != 0:
        raise Cannot("macOS's notification service would not give the heat level (status %d), so it "
                     "cannot be read. Try again." % status)


def wait_until(look, pause, now, reached, timeout):
    """(level, True) at the first look where reached(level); (level, False) when `timeout` seconds
    pass first by the wall clock (0: never gives up), after one last look. pause(seconds) may return
    early, when the level is said to have changed."""
    start = now()
    while True:
        level = look()
        if reached(level):
            return level, True
        left = start + timeout - now() if timeout else AGAIN
        if left <= 0:
            return level, False
        pause(min(AGAIN, left))


def with_power(level):
    """The Reading for `level`, with what battery.py says of the power. When the battery cannot be
    read, the reason goes to standard error and the heat is still given."""
    try:
        found = battery.look()
    except battery.Cannot as problem:
        say("the heat was read, but not the battery: %s" % problem)
        return Reading(level, None, None)
    return Reading(level, found.power, found.percent)


def named(level):
    return "%d (%s)" % (level, WORDS[level])


def line(reading):
    """The one line `status` prints and `wait` returns with."""
    if reading.power is None:
        power = "battery or mains power not known"
    else:
        power = "on battery" if reading.power == "battery" else "on mains power"
        power += ", no battery" if reading.percent is None else ", charge %d%%" % reading.percent
    return "Heat level %d, %s; %s." % (reading.level, WORDS[reading.level], power)


def facts(reading):
    """The same facts as the line, as fields, for --json."""
    return {"level": reading.level, "name": WORDS[reading.level], "power": reading.power,
            "percent": reading.percent}


def say(message):
    sys.stderr.write("%s: %s\n" % (PROG, message))


LEVELS = "0 nominal, 1 moderate, 2 heavy, 3 trapping, 4 sleeping"


def parse(argv):
    parser = Parser(
        prog=PROG, formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Say how hot the Mac is by macOS's own level, or wait until it reaches a level.\n"
                    "The levels: %s.\nIt only reads, and does nothing about the heat but say so. For "
                    "a session on the Mac." % LEVELS)
    verbs = parser.add_subparsers(dest="verb", metavar="VERB", required=True)
    status = verbs.add_parser(
        "status", help="one line: the level, and battery or mains power with the charge",
        description="Print one line: the heat level with its name, and whether the Mac is on its "
                    "battery or on mains power, with the charge. Exit 0; exit 4 when the level "
                    "cannot be read.")
    status.add_argument("--json", action="store_true",
                        help="the same facts as fields: level, name, power (battery, mains or "
                             "null), percent")
    wait = verbs.add_parser(
        "wait", help="wait until the level is at or above, or below, a level",
        description="Wait until the heat level is LEVEL or more, or under LEVEL, then print the line "
                    "`status` prints and exit 0; at once if it is so already. At the timeout: exit "
                    "5, and nothing on standard output. Exit 4 when the level cannot be read. It "
                    "sleeps until macOS says the level changed. Made to be run as a background "
                    "command. The levels: %s." % LEVELS)
    which = wait.add_mutually_exclusive_group(required=True)
    which.add_argument("--at-or-above", metavar="LEVEL", help="return at LEVEL or hotter (0 to 4)")
    which.add_argument("--below", metavar="LEVEL", help="return when cooler than LEVEL (1 to 4)")
    wait.add_argument("--timeout", type=float, default=2700, metavar="SECONDS",
                      help="give up after this long, exit 5 (default 2700, 45 minutes; 0 never "
                           "gives up)")
    args = parser.parse_args(argv)
    if args.verb == "wait":
        for option, value in (("--at-or-above", args.at_or_above), ("--below", args.below)):
            if value is not None and not LEVEL.match(value):
                wait.error("%s must be a whole number from 0 to 4 (%s), not %r"
                           % (option, LEVELS, value))
        if args.below == "0":
            wait.error("--below 0 could never be: 0 is the lowest level")
        if not 0 <= args.timeout < math.inf:
            wait.error("--timeout must be a number of seconds from 0 up, not %g" % args.timeout)
    return args


def run_wait(args):
    if args.below is None:
        wanted = int(args.at_or_above)
        never = "%s or more" % named(wanted)

        def reached(level):
            return level >= wanted
    else:
        wanted = int(args.below)
        never = "under %s" % named(wanted)

        def reached(level):
            return level < wanted
    thermometer = Thermometer()
    level, done = wait_until(thermometer.level, thermometer.pause, clock, reached, args.timeout)
    if not done:
        say("nothing to report: in %g seconds the level was never %s; it is now %d, %s. Run it again "
            "to keep watching." % (args.timeout, never, level, WORDS[level]))
        return EXIT_TIMEOUT
    print(line(with_power(level)))
    return EXIT_OK


def main(argv=None):
    args = parse(argv)
    try:
        if args.verb == "wait":
            return run_wait(args)
        reading = with_power(Thermometer().level())
    except Cannot as problem:
        say(problem)
        return EXIT_CANNOT
    except KeyboardInterrupt:
        say("stopped.")
        return EXIT_STOPPED
    print(json.dumps(facts(reading)) if args.json else line(reading))
    return EXIT_OK
