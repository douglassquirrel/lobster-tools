"""disk: how much room the disk has, and a wait until it is low or falling fast (bernstein's Request 157; PLAN.md "The disk").

`room` is the one place that asks for the free room; job turn, session-check and mac-state use it too. When a wait returns it
says so first, and only then looks, for at most ten seconds, for what was written lately, in the temporary folders and in
~/projects only, and names it no deeper than two levels, adding up what is under each name: what it prints goes to a session, so
no other name is ever shown. It only reads: it writes no file, needs none, and deletes, moves and stops nothing, so it works on
a full disk."""
import collections
import contextlib
import heapq
import json
import math
import os
import shutil
import sys
import threading
import time

from lobstertools.guard import TEMPORARY
from lobstertools.once import Parser
from lobstertools.shown import put, safe_name

PROG = "disk"
EXIT_OK, EXIT_USAGE, EXIT_CANNOT, EXIT_TIMEOUT = 0, 2, 4, 5    # as battery's
EXIT_UNSAID = 6         # there was something to say and it could not be written
EXIT_STOPPED = 130
GB = 1024 ** 3
LOW_GB = 20             # job turn and session-check say the disk is getting full under this, unless DISK_LOW_GB is set
LATELY = 15 * 60        # seconds: a file written within this may be what is filling the disk
MOST_NAMES = 5
DEPTH = 2               # how many names below a place are shown: enough to tell the project, never a file inside it
SEARCH = 10             # seconds the search is given
GRACE = 2               # and these more, before a search held by one folder is given up on
PIECE = 5               # seconds: the longest it sleeps before reading the wall clock again, so a Mac's sleep is seen
TMP = "/private/tmp"
ONLY = "(only the temporary folders and ~/projects are looked in, to the names shown)"

Room = collections.namedtuple("Room", "free total")

clock = time.time
sleep = time.sleep
monotonic = time.monotonic
stat = os.stat


class Cannot(Exception):
    """The room on the disk cannot be read."""


def room(path):
    """The Room, in bytes, of the disk that PATH is on, or None when it cannot be asked: never a figure that is a guess."""
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    return Room(usage.free, usage.total) if usage.total else None       # some mounted folders say they have no size


def look():
    """The Room of the disk that holds the home folder."""
    home = os.path.expanduser("~")
    found = room(home)
    if found is None:
        raise Cannot("the room on the disk cannot be read for %s. Run `df -h` on it to see why." % home)
    return found


def gb(size):
    return "%.1f GB" % (size / GB)


def low_mark(conf):
    """(the mark in GB, what is wrong with its setting or None): LOBSTER_DISK_LOW_GB in the environment, else DISK_LOW_GB in
    CONF, the settings of ~/.lobster-tools.conf, else LOW_GB. A setting that is no number of GB never silences the mark."""
    name, text = "LOBSTER_DISK_LOW_GB", os.environ.get("LOBSTER_DISK_LOW_GB")
    if not text:
        name, text = "DISK_LOW_GB", conf.get("DISK_LOW_GB")
    if not text:
        return LOW_GB, None
    try:
        value = number(text)
    except ValueError:
        value = -1
    if value < 0:
        return LOW_GB, "%s: %r is not a number of GB; %d is used" % (name, text, LOW_GB)
    return value, None


def is_low(found, mark):
    return found.free < mark * GB


def line(found):
    return "Disk: %s free of %s" % (gb(found.free), gb(found.total))


# The wait

def met(seen, below, falling, within):
    """Why the newest of SEEN, (time, Room) pairs oldest first, meets a condition, or None. BELOW and FALLING are in GB."""
    found = seen[-1][1]
    if below is not None and found.free < below * GB:
        return "under the mark of %g GB" % below
    if falling is not None:
        fell = max(earlier.free for _, earlier in seen) - found.free
        if fell > falling * GB:
            return "down %s within %g minutes, more than the mark of %g GB" % (gb(fell), within, falling)
    return None


def wait(below, falling, within, timeout, every):
    """(Room, why) once a condition is met; None when TIMEOUT seconds pass first (0: never gives up)."""
    start = clock()
    seen = collections.deque()
    while True:
        found, looked = look(), clock()
        if seen and looked < seen[-1][0]:
            seen.clear()        # the clock went back: how long ago those looks were is not known
            start = min(start, looked)          # and the timeout is not stretched by what it went back
        seen.append((looked, found))
        while len(seen) > 1 and (falling is None or looked - seen[0][0] > within * 60):
            seen.popleft()
        why = met(seen, below, falling, within)
        if why:
            return found, why
        if timeout and looked - start >= timeout:
            return None
        due = looked + every
        if timeout:
            due = min(due, start + timeout)
        while True:             # as battery's: a clock gone back makes it look at once
            moment = clock()
            if moment >= due or moment < looked:
                break
            sleep(min(PIECE, due - moment))


# The likely cause

def inside(path, folder):
    return path == folder or path.startswith(folder + os.sep)


def places():
    """(folder, the name it is shown by) of each place looked in, and no other. $TMPDIR is taken for the account's own temporary
    folder only where it lies in one of the system's (it can be set to anything)."""
    found = [(TMP, TMP)]
    own = os.environ.get("TMPDIR")
    if own:
        own = os.path.realpath(own)
        if not inside(own, os.path.realpath(TMP)) and any(inside(own, os.path.realpath(each)) for each in TEMPORARY):
            found.append((own, "$TMPDIR"))
    found.append((os.path.join(os.path.expanduser("~"), "projects"), "~/projects"))
    return [(path, shown) for path, shown in found if os.path.isdir(path)]


def top(names):
    """[(bytes on the disk, time written last, name)] of the MOST_NAMES largest of NAMES, largest first."""
    return heapq.nlargest(MOST_NAMES, ((size, written, name) for name, (size, written) in names.items()))


def largest(roots, since, seconds, names=None):
    """(what was written since SINCE under ROOTS, as `top` gives it; whether it stopped for want of time; how many folders
    could not be read). Links are not followed, no other disk is entered, and the folder of secret sets is passed over: a
    set's name is nobody else's to read. NAMES, where given, fills as it goes."""
    passed = os.path.join(os.path.expanduser("~"), "projects", "secrets")
    deadline = monotonic() + seconds
    names, seen, unread, cut = {} if names is None else names, set(), 0, False
    for number_done, (root, shown) in enumerate(roots):
        # each place has its share of what time is left, so that a slow one cannot keep the next from being looked in
        now = monotonic()
        share_ends = now + (deadline - now) / (len(roots) - number_done)
        try:
            device = stat(root).st_dev
        except OSError:
            unread += 1
            continue
        folders = [root]
        over = False
        while folders and not over:
            try:
                with os.scandir(folders.pop()) as entries:
                    held = list(entries)
            except FileNotFoundError:
                continue
            except OSError:
                unread += 1
                continue
            for entry in held:
                if monotonic() > share_ends:          # asked at each entry: one huge folder must not take every share
                    over = cut = True
                    break
                try:
                    about = stat(entry.path, follow_symlinks=False)
                except OSError:
                    continue
                if about.st_dev != device or (about.st_dev, about.st_ino) in seen:
                    continue
                if entry.is_dir(follow_symlinks=False) and entry.path != passed:
                    seen.add((about.st_dev, about.st_ino))
                    folders.append(entry.path)
                elif entry.is_file(follow_symlinks=False) and about.st_mtime >= since:
                    seen.add((about.st_dev, about.st_ino))
                    name = "/".join([shown] + os.path.relpath(entry.path, root).split(os.sep)[:DEPTH])
                    size, written = names.get(name, (0, 0))
                    names[name] = (size + about.st_blocks * 512, max(written, about.st_mtime))
    return top(names), cut, unread


def search(roots, since, seconds):
    """`largest`, in a thread of its own, so that a folder that never answers (a disk that hangs, a question the system wants
    answered) cannot hold the wait: after SECONDS and GRACE, what has been found so far is given, as cut short."""
    names, done = {}, []
    worker = threading.Thread(target=lambda: done.append(largest(roots, since, seconds, names)), daemon=True)
    worker.start()
    worker.join(seconds + GRACE)
    return done[0] if done else (top(names.copy()), True, 0)        # a copy: the thread may still add


def size_said(size):
    return gb(size) if size >= GB // 10 else "%d MB" % round(size / 1024 ** 2)


def cause():
    """The lines that name the likely cause."""
    found, cut, unread = search(places(), clock() - LATELY, SEARCH)
    if found:
        lines = ["Largest written in the last %d minutes %s:" % (LATELY // 60, ONLY)]
        lines += ["  %s  %s  %s" % (size_said(size), time.strftime("%H:%MZ", time.gmtime(written)), safe_name(name))
                  for size, written, name in found]
    else:
        lines = ["Nothing written in the last %d minutes was found %s." % (LATELY // 60, ONLY)]
    if unread:
        lines.append("Folders that could not be read: %d." % unread)
    if cut:
        lines.append("The search was stopped after %d seconds: there may be others." % SEARCH)
    return lines


# The command

def number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(text)
    return value


def parse(argv):
    parser = Parser(prog=PROG, description="Say how much room the disk that holds the home folder has, and wait until it "
                                          "is low or falling fast. It only reads, and works on a full disk.")
    verbs = parser.add_subparsers(dest="verb", metavar="{status,wait}")
    verbs.required = True
    status = verbs.add_parser("status", help="print the room free and the whole",
                              description="Print one line: the room free and the whole, in GB. Exit 4 when it cannot be read.")
    status.add_argument("--json", action="store_true", help='print {"free_gb": …, "total_gb": …}')
    waiting = verbs.add_parser(
        "wait", help="wait until the room is low or falling fast",
        description="Wait until a condition is met, print which, then name what was written in the last 15 minutes: the five "
                    "largest, in the temporary folders and ~/projects only, no deeper than two names (searched for 10 seconds "
                    "at most). Exit 0; 5 at the timeout, with nothing on standard output; 4 when the room cannot be read; 6 "
                    "when the line cannot be written. Give --below, or --falling with --within, or both. Made to be run as a "
                    "background command.")
    waiting.add_argument("--below", type=number, metavar="GB", help="return when less than GB is free")
    waiting.add_argument("--falling", type=number, metavar="GB", help="return when more than GB went within --within")
    waiting.add_argument("--within", type=number, metavar="MINUTES",
                         help="the time --falling looks back over, at least twice --every")
    waiting.add_argument("--timeout", type=number, default=2700, metavar="SECONDS",
                         help="give up after this long, exit 5 (default 2700, 45 minutes; 0 never gives up)")
    waiting.add_argument("--every", type=number, default=10, metavar="SECONDS",
                         help="how often it looks (default 10; 1 or more)")
    args = parser.parse_args(argv)
    if args.verb == "wait":
        if args.below is None and args.falling is None:
            waiting.error("give --below GB, or --falling GB with --within MINUTES, or both")
        if (args.falling is None) != (args.within is None):
            waiting.error("--falling and --within go together")
        for name in ("below", "falling", "within"):
            value = getattr(args, name)
            if value is not None and value <= 0:
                waiting.error("--%s must be over 0, not %g" % (name, value))
        if args.every < 1:
            waiting.error("--every must be 1 or more, not %g" % args.every)
        if args.within is not None and args.within * 60 < 2 * args.every:
            waiting.error("--within must be at least twice --every (%g seconds), or a fall cannot be seen" % (2 * args.every))
        if args.timeout < 0:
            waiting.error("--timeout must be a number of seconds from 0 up, not %g" % args.timeout)
    return args


def say(message):
    with contextlib.suppress(OSError):
        sys.stderr.write("%s: %s\n" % (PROG, message))


def drop_output():
    """Send what is still to be written to nowhere, so that Python does not fail on it again as it ends."""
    with contextlib.suppress(OSError, ValueError, AttributeError):
        out = sys.stdout.fileno()
        os.dup2(os.open(os.devnull, os.O_WRONLY), out)


def act(args):
    if args.verb == "status":
        found = look()
        put(json.dumps({"free_gb": round(found.free / GB, 1), "total_gb": round(found.total / GB, 1)})
            if args.json else line(found))
        sys.stdout.flush()
        return EXIT_OK
    reached = wait(args.below, args.falling, args.within, args.timeout, args.every)
    if reached is None:
        say("nothing to report: at none of its looks in %g seconds was a condition met. Run it again to keep watching."
            % args.timeout)
        return EXIT_TIMEOUT
    put("%s: %s" % (line(reached[0]), reached[1]))
    sys.stdout.flush()          # the warning first: the search may take a while
    for text in cause():
        put(text)
    sys.stdout.flush()
    return EXIT_OK


def main(argv=None):
    args = parse(argv)
    try:
        return act(args)
    except Cannot as problem:
        say("%s%s" % (problem, " The watch has ended." if args.verb == "wait" else ""))
        return EXIT_CANNOT
    except KeyboardInterrupt:
        return EXIT_STOPPED
    except OSError as error:
        drop_output()
        say("the line could not be written (%s). Is the disk full?" % (error.strerror or error))
        return EXIT_UNSAID
