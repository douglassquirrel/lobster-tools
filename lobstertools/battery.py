"""battery: say how the Mac's battery stands, and wait until it is low (Request 53 from bernstein;
PLAN.md "Settled" 91).

It only reads: it runs `pmset -g batt` (from run_pmset and nowhere else) and writes, changes and
stops nothing. What a session does about a low battery is that session's rules, not this command's.
The battery's own id number, which pmset prints, is never shown.
"""
import argparse
import collections
import json
import math
import os
import re
import subprocess
import sys
import time

PROG = "battery"
EXIT_OK, EXIT_USAGE, EXIT_CANNOT, EXIT_TIMEOUT = 0, 2, 4, 5
LIMIT = 10   # seconds pmset is given to answer
LEVEL = re.compile(r"[1-9][0-9]?\Z", re.ASCII)

Reading = collections.namedtuple("Reading", "battery percent power charging minutes_left warning",
                                 defaults=(None,))

SOURCES = {"Battery Power": "battery", "AC Power": "mains"}
CHARGING = {"discharging": False, "charging": True, "finishing charge": True, "charged": False,
            "AC attached; not charging": False}
FIRST = re.compile(r"Now drawing from '([^']*)'\Z")
BATTERY = re.compile(r"\s*-InternalBattery-\d+ \(id=\d+\)\t(\d{1,3})%; (.+) present: true\Z")
LEFT = re.compile(r"(.+); (?:(\d+):([0-5]\d) remaining|\(no estimate\))\Z")
ID = re.compile(r"\bid=\d+")
WARNING = re.compile(r"\s*Battery Warning:\s*(\S.*?)\s*\Z")      # Request 70: "Early", "Final"
ANOTHER_BATTERY = re.compile(r"\s*-InternalBattery-")
PASSED_OVER = "pmset printed a line battery does not know, passed over: %s"
PIECE = 5   # seconds: the longest it sleeps before reading the wall clock again


class NotUnderstood(Exception):
    """pmset printed something this command does not know how to read."""


def lines_of(text):
    lines = [line.rstrip("\r") for line in text.split("\n")]
    return [line for line in lines if line.strip()]


def read(text):
    """The Reading in what `pmset -g batt` printed; NotUnderstood rather than a guess. After the
    battery's own line, macOS's `Battery Warning: …` is read, a second battery is not understood,
    and any other line is passed over (passed_over names them; "Settled" 96)."""
    lines = lines_of(text)
    first = FIRST.match(lines[0]) if lines else None
    if not first or first.group(1) not in SOURCES:
        raise NotUnderstood()
    after = lines[2:]
    if any(ANOTHER_BATTERY.match(extra) for extra in after):
        raise NotUnderstood()
    warnings = [WARNING.match(extra).group(1) for extra in after if WARNING.match(extra)]
    power = SOURCES[first.group(1)]
    if len(lines) == 1:
        if power != "mains":
            raise NotUnderstood()
        return Reading(False, None, "mains", False, None)
    found = BATTERY.match(lines[1])
    if not found or int(found.group(1)) > 100:
        raise NotUnderstood()
    state, minutes = found.group(2), None
    timed = LEFT.match(state)
    if timed:
        state = timed.group(1)
        if timed.group(2) is not None:
            minutes = int(timed.group(2)) * 60 + int(timed.group(3))
    if state not in CHARGING:
        raise NotUnderstood()
    return Reading(True, int(found.group(1)), power, CHARGING[state],
                   minutes if power == "battery" else None, warnings[0] if warnings else None)


def passed_over(text):
    """The lines after the battery's own line that read() passes over, each trimmed and with the
    battery's id masked."""
    lines = lines_of(text)
    if len(lines) < 2 or not BATTERY.match(lines[1]):
        return []
    return [masked(extra.strip()) for extra in lines[2:] if not WARNING.match(extra)]


def line(reading):
    """The one line `status` prints and `wait` returns with."""
    if not reading.battery:
        return "No battery: this Mac runs on mains power only."
    text = "Battery %d%%, on %s, %s" % (
        reading.percent, "battery" if reading.power == "battery" else "mains power",
        "charging" if reading.charging else "not charging")
    if reading.power == "battery" and reading.minutes_left is None:
        text += ", no estimate of the time left yet"
    elif reading.power == "battery":
        hours, minutes = divmod(reading.minutes_left, 60)
        left = "%d h %d min" % (hours, minutes) if hours else "%d min" % minutes
        text += ", about %s left (macOS's estimate)" % left
    if reading.warning:
        text += "; macOS's battery warning: %s" % reading.warning
    return text + "."


def facts(reading):
    """The same facts as the line, as fields, for --json."""
    return dict(reading._asdict())


def masked(text):
    """What pmset printed, with the battery's id number left out."""
    return ID.sub("id=…", text)


def low(reading, below):
    """Whether the Mac is on its battery with the charge under `below` (under, not at)."""
    return reading.battery and reading.power == "battery" and reading.percent < below


def wait_below(look, clock, sleep, below, timeout, every):
    """The first Reading that is low; None when `timeout` seconds pass first (0: never gives up).

    It looks every `every` seconds by the wall clock `clock`, sleeping in pieces of PIECE seconds
    at most and reading the clock after each: so when the Mac has slept, and the clock has passed
    the time of the next look, it looks at once. It always looks once more before giving up. A
    clock that has gone backwards makes it look at once too. Whatever look() raises ends the wait.
    """
    start = clock()
    while True:
        reading = look()
        looked = clock()
        if low(reading, below):
            return reading
        if timeout and looked - start >= timeout:
            return None
        due = looked + every
        if timeout:
            due = min(due, start + timeout)
        while True:
            moment = clock()
            if moment >= due or moment < looked:
                break
            sleep(min(PIECE, due - moment))


class Cannot(Exception):
    """The battery cannot be read; str() is what to tell the person."""


def run_pmset():
    """What `pmset -g batt` prints. The one place battery runs a program, and the one program."""
    try:
        done = subprocess.run(["pmset", "-g", "batt"], check=False, stdin=subprocess.DEVNULL,
                              capture_output=True, env=dict(os.environ, LC_ALL="C"), timeout=LIMIT)
    except FileNotFoundError:
        raise Cannot("pmset was not found, so the battery cannot be read. This command is for a "
                     "session on the Mac, where pmset is in /usr/bin: check that /usr/bin is on "
                     "PATH.") from None
    except subprocess.TimeoutExpired:
        raise Cannot("`pmset -g batt` did not answer in %g seconds, so the battery cannot be "
                     "read. Try again." % LIMIT) from None
    except OSError as error:
        raise Cannot("pmset could not be run (%s), so the battery cannot be read."
                     % (error.strerror or error)) from None
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Cannot("`pmset -g batt` failed (exit %d%s), so the battery cannot be read. Run "
                     "`pmset -g batt` yourself to see why."
                     % (done.returncode, ": " + masked(said[0]) if said else ""))
    return done.stdout.decode("utf-8", "replace")


def look(told=None):
    """One look at the battery: a Reading, or Cannot. Each line passed over is named on standard
    error unless it is in TOLD, the lines already named in this run, to which it is added."""
    if platform != "darwin":
        raise Cannot("this command is for a session on the Mac: it reads the battery with macOS's "
                     "pmset, and this machine is not a Mac (it is %s). Run it from a session on "
                     "the Mac." % platform)
    text = run_pmset()
    told = set() if told is None else told
    try:
        reading = read(text)
        for extra in passed_over(text):
            if extra not in told:
                told.add(extra)
                sys.stderr.write("%s: %s\n" % (PROG, PASSED_OVER % extra))
        return reading
    except NotUnderstood:
        shown = [line for line in masked(text).splitlines() if line.strip()] or ["(nothing)"]
        raise Cannot("could not understand what `pmset -g batt` printed, so no figure is given. "
                     "It printed:\n%s\nIf macOS has changed what it prints, ask lobster-tools to "
                     "teach battery the new form." % "\n".join("    " + line for line in shown)
                     ) from None


platform = sys.platform
clock = time.time
sleep = time.sleep


def parse(argv):
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Say how the Mac's battery stands, or wait until it is low. It only reads: it "
                    "runs `pmset -g batt` and writes, changes and stops nothing. For a session on "
                    "the Mac.")
    verbs = parser.add_subparsers(dest="verb", metavar="VERB", required=True)
    status = verbs.add_parser(
        "status", help="one line: the charge, battery or mains power, charging or not, and "
                       "macOS's estimate of the time left",
        description="Print one line: the charge as a percentage, whether the Mac is on its "
                    "battery or on mains power, whether it is charging, and, on battery, macOS's "
                    "own estimate of the time left when it gives one. Exit 0; exit 4 when the "
                    "battery cannot be read.")
    status.add_argument("--json", action="store_true",
                        help="the same facts as fields: battery, percent, power (battery or "
                             "mains), charging, minutes_left")
    wait = verbs.add_parser(
        "wait", help="wait until the Mac is on its battery with the charge under a level",
        description="Wait until the Mac is on its battery and the charge is under N per cent, "
                    "then print the line `status` prints and exit 0; at once if that is so "
                    "already. On mains power it goes on waiting, whatever the charge. At the "
                    "timeout: exit 5, and nothing on standard output. Exit 4 when the battery "
                    "cannot be read, or the Mac has none. After the Mac has slept it looks again "
                    "at once. Made to be run as a background command, as lobster-mail wait is. It "
                    "does nothing about a low battery but say so.")
    wait.add_argument("--below", required=True, metavar="N",
                      help="the level: a whole number from 1 to 99 (under it, not at it)")
    wait.add_argument("--timeout", type=float, default=2700, metavar="SECONDS",
                      help="give up after this long, exit 5 (default 2700, 45 minutes; 0 never "
                           "gives up)")
    wait.add_argument("--every", type=float, default=60, metavar="SECONDS",
                      help="how often it looks (default 60; 1 or more)")
    args = parser.parse_args(argv)
    if args.verb == "wait":
        if not LEVEL.match(args.below):
            wait.error("--below must be a whole number from 1 to 99, not %r" % args.below)
        args.below = int(args.below)
        if not 1 <= args.every < math.inf:
            wait.error("--every must be a number of seconds from 1 up, not %g" % args.every)
        if not 0 <= args.timeout < math.inf:
            wait.error("--timeout must be a number of seconds from 0 up, not %g" % args.timeout)
    return args


def fail(message):
    sys.stderr.write("%s: %s\n" % (PROG, message))
    return EXIT_CANNOT


def main(argv=None):
    args = parse(argv)
    if args.verb == "status":
        try:
            reading = look()
        except Cannot as problem:
            return fail(problem)
        print(json.dumps(facts(reading)) if args.json else line(reading))
        return EXIT_OK
    looks, told = [], set()

    def counted():
        looks.append(None)
        reading = look(told)
        if not reading.battery:
            raise Cannot("this Mac has no battery, so `wait` could never return. `battery status` "
                         "says what it runs on.")
        return reading

    try:
        reading = wait_below(counted, clock, sleep, args.below, args.timeout, args.every)
    except Cannot as problem:
        fail(problem)
        if len(looks) > 1:
            fail("stopped waiting at look %d; start it again once the battery can be read."
                 % len(looks))
        return EXIT_CANNOT
    if reading is None:
        sys.stderr.write("%s: nothing to report: in %g seconds the Mac was never on its battery "
                         "with the charge under %d%%. Run it again to keep watching.\n"
                         % (PROG, args.timeout, args.below))
        return EXIT_TIMEOUT
    print(line(reading))
    return EXIT_OK
