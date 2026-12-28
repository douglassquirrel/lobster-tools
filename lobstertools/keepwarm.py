"""keep-warm: wake a session before its prompt cache goes cold (Request 117 from bernstein; PLAN.md
"`keep-warm`"; open questions 155 to 157). Reads only, and no AI decides anything.

A session starts it as a background command; its returning wakes the session. It finds the session's
own transcript by CLAUDE_CODE_SESSION_ID (as `session-check model` does, never the newest file) and
keeps from it only the times of the session's requests and, for each turn, whether a person (or a peer)
began it, or a background command or a timer did. It prints nothing of the transcript but those times,
and writes nothing anywhere.
"""
import argparse
import calendar
import collections
import datetime
import json
import math
import os
import re
import shlex
import sys
import time

from lobstertools import config, context, model

PROG = "keep-warm"
EXIT_OK, EXIT_USAGE, EXIT_CANNOT, EXIT_IDLE, EXIT_USED = 0, 2, 3, 4, 5
QUIET = 50 * 60            # seconds without a request after which the session is woken
IDLE = 4 * 60 * 60         # seconds without a real turn after which it is not woken again
EVERY = 60                 # how often it looks at the transcript, in seconds

IDLE_LINE = ('Keep-warm: idle 4 hours. Mail bernstein "Idle: still needed?" and do not start me again '
             "until told.")
STOP_LINE = "Stop me before the handover: a session with a command still running is not archived."

STAMP = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.\d+)?Z\Z", re.ASCII)
REAL_ORIGINS = ("human", "peer")
REAL_TURNS = ("human", "peer", "sdk")
WAKE_TURNS = ("task_notification", "scheduled")


class CannotRead(Exception):
    """Why the transcript cannot be used."""


def seconds(text):
    """A transcript's time (UTC, with or without a fraction) as whole seconds since 1970, or None."""
    found = STAMP.match(text) if isinstance(text, str) else None
    if found is None:
        return None
    try:
        return calendar.timegm(datetime.datetime(*(int(part) for part in found.groups())).timetuple())
    except (ValueError, OverflowError):
        return None


def stamp(when):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when))


def turn_kind(row):
    """How a user row begins a turn: "real" (a person or a peer), "wake" (a background command's return
    or a timer, or any other mark that is not a person's), or None when it only carries a tool's result
    on, so belongs to the turn before it. Only the marks and the kinds of block are looked at, never
    the text."""
    origin = row.get("origin")
    kind = origin.get("kind") if isinstance(origin, dict) else None
    turn = row.get("turnOrigin")
    if kind == "task-notification" or turn in WAKE_TURNS:
        return "wake"
    if kind in REAL_ORIGINS or turn in REAL_TURNS:
        return "real"
    if kind or turn:
        return "wake"
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, list) and any(
            isinstance(block, dict) and block.get("type") == "tool_result" for block in content):
        return None
    return "real"


SHELL_MARKS = re.compile(r"[;|&<>$(){}`\n\r]")


def starts_keep_warm(block):
    """Whether a tool call is a Bash call of one simple command whose first word is this checkout's own
    keep-warm (Request 118): the tool's name and that word are all that is looked at, and a command with
    anything of the shell in it, or of another shape, is not taken for it."""
    if block.get("name") != "Bash":
        return False
    given = block.get("input")
    command = given.get("command") if isinstance(given, dict) else None
    if not isinstance(command, str) or SHELL_MARKS.search(command):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if not words:
        return False
    path = os.path.expanduser(words[0])
    return os.path.isabs(path) and os.path.realpath(path) == os.path.realpath(own_command())


def does_work(row):
    """Whether a reply holds a tool call (a block of the kind tool_use) that does not only start
    keep-warm again."""
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return isinstance(content, list) and any(
        isinstance(block, dict) and block.get("type") == "tool_use" and not starts_keep_warm(block)
        for block in content)


class Scanner:
    """What a transcript says of its session's requests, read a chunk at a time. last_request is the
    time of the newest reply that is not a helper agent's; last_real the time of the newest real
    turn's message or reply. A wake turn counts as real from its first reply that makes a tool call.
    Nothing of the text is kept."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.last_request = self.last_real = None
        self.turn, self.worked, self.partial = "real", False, b""

    def feed(self, data):
        lines = (self.partial + data).split(b"\n")
        self.partial = lines.pop()          # a line the app is still writing, or nothing
        for line in lines:
            self.read(line)

    def read(self, line):
        if b'"user"' not in line and b'"assistant"' not in line:
            return
        try:
            row = json.loads(line)
        except ValueError:
            return
        if not isinstance(row, dict) or row.get("isSidechain"):
            return
        at = seconds(row.get("timestamp"))
        if row.get("type") == "user":
            turn = turn_kind(row)
            if turn is None:
                return
            self.turn, self.worked = turn, False
            if turn == "real" and at is not None:
                self.last_real = at if self.last_real is None else max(self.last_real, at)
        elif row.get("type") == "assistant" and at is not None:
            self.last_request = at if self.last_request is None else max(self.last_request, at)
            if self.turn == "wake" and does_work(row):
                self.worked = True
            if self.turn != "wake" or self.worked:
                self.last_real = at if self.last_real is None else max(self.last_real, at)


def decide(scan, now):
    """"idle" (four hours since a real turn), "quiet" (fifty minutes since a request) or "wait"."""
    real = scan.last_real if scan.last_real is not None else scan.last_request
    if now - real >= IDLE:
        return "idle"
    if now - scan.last_request >= QUIET:
        return "quiet"
    return "wait"


READINGS = os.path.join(".bernstein", "usage-readings.jsonl")
OTHER_ACCOUNT = ("keep-warm: CLAUDE_CONFIG_DIR is %s, not the first Claude account's folder, and the allowance readings are "
                 "that account's alone: no stop at 100%% here.")
Reading = collections.namedtuple("Reading", "time time_at weekly resets resets_at")


def readings_path(home):
    """The readings file: USAGE_READINGS in ~/.lobster-tools.conf, else bernstein-tools' own default."""
    try:
        conf = config.read_conf(home)
    except config.ConfigError:
        conf = {}
    return conf.get("USAGE_READINGS") or os.path.join(home, READINGS)


def not_the_first_account(env, home):
    """The line to say when this session is on an account other than the first, else None. The readings file holds the
    first account's figures alone (bernstein-tools' README) and its lines name no account, so another account's week is
    not known here and is not judged by them."""
    folder = config.claude_folder(env, home)
    if os.path.realpath(folder) == os.path.realpath(os.path.join(home, ".claude")):
        return None
    return OTHER_ACCOUNT % folder


def as_reading(line):
    """A Reading from one line of the readings file, or None when it is not one: JSON of an object with
    `weekly` (a finite number) and `resets` (a time). `time` is kept when it is a time."""
    try:
        row = json.loads(line)
    except ValueError:
        return None
    if not isinstance(row, dict):
        return None
    weekly, resets_at = row.get("weekly"), seconds(row.get("resets"))
    if (isinstance(weekly, bool) or not isinstance(weekly, (int, float)) or not math.isfinite(weekly)
            or resets_at is None):
        return None
    time_at = seconds(row.get("time"))
    return Reading(stamp(time_at) if time_at is not None else None, time_at, weekly, stamp(resets_at),
                   resets_at)


def newest_reading(path):
    """(Reading, None) from the newest line of the readings file that is one, or (None, why) in words for
    --dry-run. The file is read from its end, a block at a time, and no further than it must."""
    if not os.path.exists(path):
        return None, "none there"
    lines = context.lines_from_the_end(path)
    seen = False
    try:
        for line in lines:
            if not line.strip():
                continue
            seen = True
            found = as_reading(line)
            if found is not None:
                return found, None
    except OSError as problem:
        return None, "could not be read (%s)" % problem.strerror
    finally:
        lines.close()
    return None, "no line with weekly and resets" if seen else "empty"


def used_up(reading, at):
    """Whether the reading shows the week used up: 100 or more, and its week not over."""
    return reading.weekly >= 100 and reading.resets_at > at


def used_lines(time_text, resets_text):
    return ["Keep-warm: the weekly allowance is used up (reading of %s). Do not start me again until it "
            "resets at %s." % (time_text or "an unknown time", resets_text),
            "Tell Squirrel this line in chat."]


def quiet_line(command):
    return 'Keep-warm: quiet 50 minutes. Answer "warm" and start me again: %s' % command


def own_command():
    """The exact command that starts this program again."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), PROG)


class Look:
    """Reads what a transcript has gained since the last look, and all of it again when it is smaller."""

    def __init__(self, path, scan):
        self.path, self.scan, self.offset = path, scan, 0

    def __call__(self):
        try:
            with open(self.path, "rb") as handle:
                size = os.fstat(handle.fileno()).st_size
                if size < self.offset:
                    self.scan.reset()
                    self.offset = 0
                handle.seek(self.offset)
                data = handle.read(size - self.offset)
        except OSError as problem:
            raise CannotRead("the transcript could not be read (%s)" % problem.strerror) from None
        self.offset += len(data)
        self.scan.feed(data)


now = time.time
sleep = time.sleep


def ago(then, at):
    minutes = max(0, int((at - then) // 60))
    return "%d minute%s ago" % (minutes, "" if minutes == 1 else "s")


def would(verdict):
    return {"wait": "would wait", "quiet": "would exit 0: quiet 50 minutes",
            "idle": "would exit 4: idle 4 hours",
            "used": "would exit 5: the weekly allowance is used up"}[verdict]


def judge(scan, reading, at):
    """"used", "idle", "quiet" or "wait": the weekly allowance first, then the transcript's times."""
    if reading is not None and used_up(reading, at):
        return "used"
    return decide(scan, at)


def readings_words(path, reading, why, at):
    """The --dry-run line about the readings file."""
    if reading is None:
        return "%s: readings %s: %s; no exit 5" % (PROG, path, why)
    when = "(no time)" if reading.time is None else "%s (%s)" % (reading.time, ago(reading.time_at, at))
    if reading.resets_at <= at:
        end = "its week has ended, so it is ignored"
    else:
        end = "would exit 5" if used_up(reading, at) else "would not exit 5"
    return "%s: readings %s: newest %s, weekly %g, resets %s; %s" % (
        PROG, path, when, reading.weekly, reading.resets, end)


def dry_run(path, scan, other, readings):
    """OTHER is the line for another account than the first, whose readings file is then not opened."""
    moment = now()
    real = scan.last_real if scan.last_real is not None else scan.last_request
    print("%s: transcript %s" % (PROG, path))
    print("%s: last request %s (%s)" % (PROG, stamp(scan.last_request), ago(scan.last_request, moment)))
    print("%s: last real turn %s (%s)" % (PROG, stamp(real), ago(real, moment)))
    reading, why = (None, None) if other else newest_reading(readings)
    print(other or readings_words(readings, reading, why, moment))
    print("%s: %s" % (PROG, would(judge(scan, reading, moment))))
    return EXIT_OK


HELP = """\
Wake this session before its prompt cache goes cold. Start it as a background command (the
app's run-in-background) and leave it running: its returning is what wakes the session.
It looks at this session's own transcript (found by CLAUDE_CODE_SESSION_ID) every minute, reading
only the times of its requests, never any text, and writes nothing anywhere.

exit 0  no request for 50 minutes: prints a line; answer "warm" and start it again.
exit 4  no real turn for 4 hours (only wakes of its own, answered with text): prints a line; mail
        bernstein "Idle: still needed?" and do not start it again until told.
exit 3  the transcript cannot be found or read, or has no request yet; the reason is on stderr.
exit 2  an argument it does not know (a shortened flag included).
exit 5  the weekly allowance is used up: the newest reading in the readings file (USAGE_READINGS in
        ~/.lobster-tools.conf, default ~/.bernstein/usage-readings.jsonl) shows weekly 100 or more and its
        week not over; prints a line to tell Squirrel, and do not start it again until the week resets.
        No file, an empty or an unreadable one, or no reading that parses: it carries on as before.
        The first Claude account only, since the readings are its own: where CLAUDE_CONFIG_DIR names
        another folder than ~/.claude there is no exit 5, and a first line says so.

A real turn is one a person or a peer began, or a wake in which the session made a tool call other than
starting keep-warm again (a Bash call running this program by its own path).
Stop it before the handover: the app does not archive a session with a command still running.
"""


def parse(argv):
    parser = argparse.ArgumentParser(
        prog=PROG, allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter,
        description=HELP)
    parser.add_argument("--dry-run", action="store_true",
                        help="print the transcript's path, the time of its last request and of its last "
                             "real turn, and what it would do now, then exit 0 at once")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse(argv)
    home = os.path.expanduser("~")
    try:
        path, _ = model.transcript_path(os.environ, home)
        scan = Scanner()
        look = Look(path, scan)
        look()
        if scan.last_request is None:
            raise CannotRead("the transcript holds no request yet")
        other = not_the_first_account(os.environ, home)
        readings = None if other else readings_path(home)
        if args.dry_run:
            return dry_run(path, scan, other, readings)
        if other:
            print(other, flush=True)
        while True:
            reading = None if other else newest_reading(readings)[0]
            verdict = judge(scan, reading, now())
            if verdict == "used":
                print("\n".join(used_lines(reading.time, reading.resets)))
                return EXIT_USED
            if verdict == "quiet":
                print(quiet_line(own_command()))
                print(STOP_LINE)
                return EXIT_OK
            if verdict == "idle":
                print(IDLE_LINE)
                return EXIT_IDLE
            sleep(EVERY)
            look()
    except (model.CannotTell, CannotRead) as why:
        sys.stderr.write("%s: %s.\n" % (PROG, why))
        return EXIT_CANNOT
