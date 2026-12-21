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
import datetime
import json
import os
import re
import shlex
import sys
import time

from lobstertools import model

PROG = "keep-warm"
EXIT_OK, EXIT_USAGE, EXIT_CANNOT, EXIT_IDLE = 0, 2, 3, 4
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
            "idle": "would exit 4: idle 4 hours"}[verdict]


def dry_run(path, scan):
    moment = now()
    real = scan.last_real if scan.last_real is not None else scan.last_request
    print("%s: transcript %s" % (PROG, path))
    print("%s: last request %s (%s)" % (PROG, stamp(scan.last_request), ago(scan.last_request, moment)))
    print("%s: last real turn %s (%s)" % (PROG, stamp(real), ago(real, moment)))
    print("%s: %s" % (PROG, would(decide(scan, moment))))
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
exit 5 is not used: the weekly allowance cannot be read by a program (PLAN.md, question 156).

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
    try:
        path, _ = model.transcript_path(os.environ, os.path.expanduser("~"))
        scan = Scanner()
        look = Look(path, scan)
        look()
        if scan.last_request is None:
            raise CannotRead("the transcript holds no request yet")
        if args.dry_run:
            return dry_run(path, scan)
        while True:
            verdict = decide(scan, now())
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
