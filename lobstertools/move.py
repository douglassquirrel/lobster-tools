"""move-history: move old history out of a diary or plan, and prove nothing is lost (Request 92 from
bernstein; PLAN.md "`move-history`"; "Settled" 101). It writes two files, each as a new copy renamed
into place: the history first, then, once that has been read back and checked, the file itself. It
asks git only reading questions, through check.py's run_git."""
import argparse
import os
import stat
import sys
import tempfile

from lobstertools import check, history, mail, message, sizes, whole

PROG = "move-history"
EXIT_OK, EXIT_FAILED, EXIT_REFUSED = 0, 1, 2


class Failure(Exception):
    """Something went wrong once the writing had begun; FILE is as it was."""


def read(path):
    with open(path, "rb") as handle:
        return handle.read()


class Place:
    """A file as named on the command line: its real path, inside the project, and how it is shown."""

    def __init__(self, given, project):
        self.real = os.path.realpath(given)
        self.shown = os.path.relpath(self.real, project)
        if self.shown == os.pardir or self.shown.startswith(os.pardir + os.sep):
            raise history.Refused("%s is outside the project's folder %s" % (given, project))
        self.exists = os.path.lexists(self.real)
        if self.exists and not os.path.isfile(self.real):
            raise history.Refused("%s: not a file" % self.shown)

    def read(self):
        return read(self.real)


def ask_git(folder, args, shown):
    try:
        return check.run_git(folder, args)
    except check.NoGit:
        raise history.Refused("git is not installed, so nothing would hold %s as it was"
                              % shown) from None
    except check.GitSilent:
        raise history.Refused("git gave no answer about %s" % shown) from None


def held_by_git(place):
    """Refuse unless git tracks PLACE and holds it exactly as it is now."""
    folder, name = os.path.split(place.real)
    answers = []
    for args in (["ls-files", "-z"], ["status", "--porcelain=v2", "-z", "--ignored"]):
        code, out, error = ask_git(folder, args + ["--", ":(literal)" + name], place.shown)
        if code:
            raise history.Refused("git cannot say whether %s is committed (%s)"
                                  % (place.shown, error))
        answers.append(out)
    if not answers[0] or answers[1]:
        raise history.Refused("%s has changes git does not hold: commit it first" % place.shown)


def not_ignored(place, project):
    code, _, error = ask_git(project, ["check-ignore", "-q", "--", place.shown], place.shown)
    if code == 0:
        raise history.Refused("git ignores %s, so it would never hold the history" % place.shown)
    if code != 1:
        raise history.Refused("git cannot say whether it ignores %s (%s)" % (place.shown, error))


def one_entry_of_items(args, lines, entry):
    """Refuse, saying why and the way by hand, a diary whose one entry is dated list items
    (Request 128): it would never shrink, and "Nothing to move" would not say why."""
    items = history.dated_items(lines, entry)
    if items >= history.DATED_ITEMS_MIN:
        raise history.Refused(
            'only one entry, "%s" (lines %d-%d, %s bytes), and it holds %d list items that start with '
            "a time or a date; move-history does not move list items (where one ends, and its year "
            "when it gives none, would be guesses), and the newest entry always stays: give the "
            "lines to move with move-history plan %s --to %s --lines A-B"
            % (history.short(entry.heading), entry.start + 1, entry.end,
               history.size(lines, entry), items, args.file, args.to))


def chosen(args, lines):
    """The ranges of LINES to move, in order; or a sentence saying why there is nothing to move."""
    if args.verb == "plan":
        return history.ordered([history.section(lines, name) for name in args.section]
                               + [history.line_range(text, len(lines)) for text in args.lines]), None
    found = history.entries(lines)
    if args.before:
        count = history.before(found, args.before)
        why = "no entry is older than %s, or only the newest is" % args.before
    else:
        count = history.all_but(found, lines, args.keep_bytes)
        why = ("the entries come to %s bytes or fewer, or there is only one"
               % sizes.thousands(args.keep_bytes))
    if not count and len(found) == 1:
        one_entry_of_items(args, lines, found[0])
    history.in_order(found, count)
    return [(found[0].start, found[count].start)] if count else [], why


def sensible(lines, ranges, shown):
    """Refuse a move that takes "Where things stand", leaves nothing, or cuts a code block."""
    history.protect(lines, ranges)
    left, at = [], 0
    for start, end in ranges:
        left += lines[at:start]
        at = end
        try:
            history.headings(lines[start:end])
        except history.Refused:
            raise history.Refused("lines %d-%d: a code block would be cut in two"
                                  % (start + 1, end)) from None
    if not b"".join(left + lines[at:]).strip():
        raise history.Refused("nothing would be left in %s" % shown)


def measure(data):
    return "%s lines, %s bytes" % (sizes.thousands(len(history.split(data))),
                                   sizes.thousands(len(data)))


def account(file, to, was, old, move):
    """What moves and the sizes before and after, the same for a dry run as for a real one."""
    lines = history.split(was)
    said = []
    for start, end, names, items in move.parts:
        what = ['"%s"' % history.short(name) for name in dict.fromkeys(names[:1] + names[-1:])]
        what = [" to ".join(what)] if what else []
        what += [history.cited(items)] if history.cited(items) else []
        said.append("lines %d-%d (%s, %s bytes)%s" % (
            start + 1, end, "%s line%s" % (sizes.thousands(end - start), "" if end - start == 1 else "s"),
            sizes.thousands(sum(map(len, lines[start:end]))), ": " + "; ".join(what) if what else ""))
    said.append("%s: %s before; %s after" % (file.shown, measure(was), measure(move.kept)))
    said.append("%s: %s; %s after" % (to.shown, measure(old) + " before" if to.exists else "new",
                                      measure(move.history)))
    return said


def write_copy(place, data, mode):
    """DATA in a new file beside PLACE, on the disk, with MODE; its path. On a failure the partial
    copy stays and is named: nothing is ever deleted."""
    temp = None
    try:
        folder, name = os.path.split(place.real)
        os.makedirs(folder, exist_ok=True)
        descriptor, temp = tempfile.mkstemp(prefix=".%s.%s-" % (name, PROG), suffix=".partial",
                                            dir=folder)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, mode)
    except OSError as error:
        raise Failure("cannot write %s: %s%s" % (place.shown, error.strerror or error,
                                                 partial(temp))) from None
    return temp


def partial(temp):
    return "; the partial copy is left at %s" % temp if temp else ""


def put(place, temp):
    try:
        os.replace(temp, place.real)
    except OSError as error:
        raise Failure("cannot replace %s: %s%s" % (place.shown, error.strerror or error,
                                                   partial(temp))) from None


def carry_out(file, to, was, old, move):
    """The history, read back and checked; then FILE, if it is still as it was read."""
    mode = stat.S_IMODE(os.stat(file.real).st_mode)
    both = "%s and %s are as they were" % (file.shown, to.shown)
    try:
        temp = write_copy(to, move.history, mode)
        if (to.read() if os.path.lexists(to.real) else b"") != old:
            raise Failure("%s changed while this ran%s" % (to.shown, partial(temp)))
        put(to, temp)
    except (Failure, OSError) as failure:
        raise Failure("%s. %s" % (failure, both)) from None
    try:
        temp = write_copy(file, move.kept, mode)
        written, beside = to.read(), read(temp)
        if written != move.history or history.together(beside, written, move.written) != was:
            raise Failure("%s does not read back as it was written%s" % (to.shown, partial(temp)))
        if file.read() != was:
            raise Failure("%s changed while this ran%s" % (file.shown, partial(temp)))
        put(file, temp)
    except (Failure, OSError) as failure:
        raise Failure("%s. %s is untouched; %s holds a copy of what was to move. %s"
                      % (failure, file.shown, to.shown, way_back(to))) from None




def way_back(to):
    if to.exists:
        return ("Put it back with `git checkout -- %s` (from the project's folder) before you run "
                "this again" % to.shown)
    return "%s is new: move it out of the way before you run this again" % to.shown


def a_date(text):
    if not (history.ISO.fullmatch(text) or history.DAY_MONTH.fullmatch(text)) \
            or history.date_in(text) is None:
        raise argparse.ArgumentTypeError("%r: give a date, as 2026-12-19 or \"19 December 2026\""
                                         % text)
    return history.date_in(text)


def a_size(text):
    number = sizes.parse_limit(text)
    if number is None:
        raise argparse.ArgumentTypeError("%r: give a whole number of bytes, such as 60000" % text)
    return number


def build_parser():
    parser = argparse.ArgumentParser(
        prog=PROG, allow_abbrev=False,
        description="Move old history out of a diary or plan to the end of a history file, byte for "
                    "byte, and prove nothing is lost: the history is written and checked before the "
                    "file is replaced. Both files must be committed first. Exit 0: done, or nothing "
                    "to move; 1: it went wrong while writing, and FILE is untouched; 2: refused, "
                    "nothing written.")
    verbs = parser.add_subparsers(dest="verb", required=True)
    diary = verbs.add_parser("diary", allow_abbrev=False, help="move the oldest entries of ## Log",
                             description="Move the oldest entries (### headings with a date) from the "
                                         "top of ## Log. The newest entry always stays.")
    which = diary.add_mutually_exclusive_group(required=True)
    which.add_argument("--before", metavar="DATE", type=a_date,
                       help="move the entries older than DATE (2026-12-19 or \"19 December 2026\")")
    which.add_argument("--keep-bytes", metavar="N", type=a_size,
                       help="keep the newest whole entries that come to N bytes or fewer")
    plan = verbs.add_parser("plan", allow_abbrev=False, help="move the sections or lines named",
                            description="Move the sections or the lines named, as many as are given.")
    plan.add_argument("--section", metavar="HEADING", action="append", default=[],
                      help="the section with this heading, or the only one that begins so, to the "
                           "next heading of its level or higher (may be given again)")
    plan.add_argument("--lines", metavar="A-B", action="append", default=[],
                      help="lines A to B, counted from 1, both moved (may be given again)")
    for verb in (diary, plan):
        verb.add_argument("file", metavar="FILE", help="the diary or plan")
        verb.add_argument("--to", metavar="HISTORY", required=True,
                          help="the history file, such as old/DIARY-history.md: added to when it is "
                               "there, made when it is not")
        verb.add_argument("--project", metavar="DIR", default=os.curdir,
                          help="the project's folder, which must hold both files (default: the "
                               "folder you are in)")
        verb.add_argument("--dry-run", action="store_true",
                          help="check everything and say what would move; write nothing")
    return parser


def run(args):
    project = os.path.realpath(args.project)
    file, to = Place(args.file, project), Place(args.to, project)
    if not file.exists:
        raise history.Refused("%s: no such file" % file.shown)
    if file.real == to.real or (to.exists and os.path.samefile(file.real, to.real)):
        raise history.Refused("FILE and --to are the same file")
    was, old = file.read(), to.read() if to.exists else b""
    held_by_git(file)
    if to.exists:
        held_by_git(to)
    else:
        not_ignored(to, project)
    lines = history.split(was)
    ranges, why = chosen(args, lines)
    layout = history.layout_line(lines) if args.verb == "diary" else None
    if layout:
        print(layout)
    if not ranges:
        print("Nothing to move: %s. Nothing written." % why)
        return EXIT_OK
    sensible(lines, ranges, file.shown)
    move = history.Move(lines, ranges, old, to.shown, message.format_date(mail.clock()))
    said = account(file, to, was, old, move)
    if not args.dry_run:
        with whole.held_back():         # a stop between the two files would have the history moved twice on a second run
            carry_out(file, to, was, old, move)
    print("\n".join(said))
    if args.dry_run:
        print("Dry run: nothing written.")
    else:
        print("Moved. Checked: what moved and what was kept, put together, are the original.\n"
              "Commit both files now, so that git holds the move.")
    return EXIT_OK


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.verb == "plan" and not args.section + args.lines:
        parser.error("plan: give --section HEADING or --lines A-B")
    try:
        return run(args)
    except history.Refused as refused:
        print("%s: %s; nothing written" % (PROG, refused), file=sys.stderr)
        return EXIT_REFUSED
    except OSError as error:
        print("%s: %s: %s; nothing written" % (PROG, error.filename, error.strerror),
              file=sys.stderr)
        return EXIT_REFUSED
    except Failure as failure:
        print("%s: %s" % (PROG, failure), file=sys.stderr)
        return EXIT_FAILED
