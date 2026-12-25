"""diary: add an entry to a diary with the date and time read from the clock, never typed (PLAN.md "`diary add`").
The diary is only ever added to, in one write; what was there stays, byte for byte."""
import datetime
import os
import re
import sys

from lobstertools import history, once

PROG = "diary"
EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2
LIST_LINE = re.compile(r"\s*(?:[-*+]|\d+[.)])\s|\s+\S")      # a list item, or a line that carries one on


class Failure(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def clock():
    """Now, in UTC; LOBSTER_DIARY_NOW fixes it for the tests."""
    fixed = os.environ.get("LOBSTER_DIARY_NOW")
    now = datetime.datetime.fromisoformat(fixed) if fixed else datetime.datetime.now(datetime.timezone.utc)
    return now.astimezone(datetime.timezone.utc)


def entry_of(raw, title):
    """The text of an entry as given on standard input, with no blank lines round it; Failure if it will not do."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Failure(EXIT_USAGE, "the entry is not UTF-8; nothing written") from None
    text = re.sub(r"\A(?:[ \t]*\n)+", "", text).rstrip()
    if not text:
        raise Failure(EXIT_USAGE, "the entry is empty (it is read from standard input); nothing written")
    count = text.count("\n") + 1
    if title is None and count > 1:
        raise Failure(EXIT_USAGE, "without --title an entry is one line, and this has %d; nothing written (give --title "
                                  "TEXT, or put it on one line)" % count)
    if title is not None and not title.strip():
        raise Failure(EXIT_USAGE, "the title is empty; nothing written")
    if title is not None and len(title.splitlines()) > 1:
        raise Failure(EXIT_USAGE, "the title is more than one line; nothing written")
    return text


def first_line(lines, title, text, now):
    """The heading, or the list line, that carries the time; a list line under a heading of today needs no day."""
    headings, time = history.headings(lines), now.strftime("%H:%MZ")
    moment = "%d %s %d, %s" % (now.day, history.MONTHS[now.month - 1], now.year, time)
    if title is None:
        dates = [date for date in (history.date_in(heading.text) for heading in headings) if date]
        return "- %s: %s" % (time if dates and dates[-1] == now.date() else moment, text)
    return "%s %s — %s" % ("###" if history.logs_in(headings) else "##", moment, title.strip())


def gap(lines, title):
    """What goes between the diary's last line and the entry: a newline if that line has none, then a blank line,
    unless one is there or a list line follows another."""
    if not lines:
        return ""
    last = history.text_of(lines[-1])
    newline = "" if lines[-1].endswith(b"\n") else "\n"
    follows = title is None and LIST_LINE.match(last)
    return newline + ("" if not last.strip() or follows else "\n")


def read_diary(path):
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as error:
        raise Failure(EXIT_USAGE, "%s cannot be read: %s; nothing written (run it in the project's folder, or give "
                                  "--diary FILE)" % (path, error.strerror or error)) from None
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise Failure(EXIT_USAGE, "%s is not UTF-8; nothing written" % path) from None
    return data


def append(path, added):
    """Add the bytes to the end of the file in one write."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND)
    except OSError as error:
        raise Failure(EXIT_FAILED, "%s cannot be written: %s; nothing written" % (path, error.strerror or error)) from None
    try:
        written, why = os.write(fd, added), "the disk took only part of it"
    except OSError as error:
        written, why = 0, error.strerror or error
    finally:
        os.close(fd)
    if written != len(added):
        raise Failure(EXIT_FAILED, "%s could not be written: %s; %s" % (
            path, why, "nothing written" if not written else
            "%d of the entry's %d bytes are at its end: look there before trying again" % (written, len(added))))


def add(args, stdin):
    text = entry_of((stdin or sys.stdin.buffer).read(), args.title)
    data = read_diary(args.diary)
    lines = history.split(data)
    try:
        first = first_line(lines, args.title, text, clock())
        added = gap(lines, args.title) + first + ("\n" if args.title is None else "\n\n%s\n" % text)
        history.headings(history.split(data + added.encode("utf-8")))      # a code block left open would hide what follows
    except history.Refused as refused:
        raise Failure(EXIT_USAGE, "%s; nothing written" % refused) from None
    if not args.dry_run:
        append(args.diary, added.encode("utf-8"))
    print(first)
    return EXIT_OK


def parse(argv):
    parser = once.Parser(prog=PROG, allow_abbrev=False,
                         description="Add an entry to a project's diary, with the date and time read from the clock.")
    verbs = parser.add_subparsers(dest="verb", metavar="{add}")
    verbs.required = True
    text = ("Add the entry on standard input to the end of the diary, the time (UTC) read from the clock, and print the "
            "line that carries it. With --title, a heading and the text under it; without, one line, with the day too "
            "unless the diary's last dated heading is of today. The diary is only added to.")
    sub = verbs.add_parser("add", help=text, description=text, allow_abbrev=False)
    sub.add_argument("--title", metavar="TEXT", help="make it a heading entry: ## 25 December 2026, 00:52Z — TEXT (### in "
                                                     "a diary with a ## Log heading)")
    sub.add_argument("--diary", metavar="FILE", default="DIARY.md",
                     help="the diary (default: DIARY.md in the working folder)")
    sub.add_argument("--dry-run", action="store_true", help="print the line it would write; write nothing")
    return parser.parse_args(argv)


def main(argv=None, stdin=None):
    args = parse(argv)
    try:
        return add(args, stdin)
    except Failure as failure:
        sys.stderr.write("%s: %s\n" % (PROG, failure))
        return failure.code
