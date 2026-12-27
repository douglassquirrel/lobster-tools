"""disk: how much room the disk has, and a wait until it is low or falling fast (bernstein's Request 157; PLAN.md "The disk").

`room` is the one place that asks for the free room; job turn, session-check and mac-state use it too. When a wait returns it
says so first, and only then looks, for at most ten seconds, for the largest files written lately in the temporary folders and
the home folder. It only reads: it writes no file, needs none, and deletes, moves and stops nothing, so it works on a full disk."""
import collections
import heapq
import json
import math
import os
import shutil
import sys
import threading
import time

from lobstertools.once import Parser
from lobstertools.shown import safe_name

PROG = "disk"
EXIT_OK, EXIT_USAGE, EXIT_CANNOT, EXIT_TIMEOUT = 0, 2, 4, 5    # as battery's
GB = 1024 ** 3
LOW_GB = 20             # job turn and session-check say the disk is getting full under this, unless DISK_LOW_GB is set
LATELY = 15 * 60        # seconds: a file written within this may be what is filling the disk
MOST_FILES = 5
SEARCH = 10             # seconds the search for those files is given
GRACE = 2               # and these more, before a search held by one folder is given up on
OTHERS = ("Containers", "Group Containers")      # in ~/Library, other apps' data: macOS asks the person first, and waits
PIECE = 5               # seconds: the longest it sleeps before reading the wall clock again, so a Mac's sleep is seen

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
    return Room(usage.free, usage.total)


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
    text = os.environ.get("LOBSTER_DISK_LOW_GB") or conf.get("DISK_LOW_GB")
    if not text:
        return LOW_GB, None
    try:
        value = number(text)
    except ValueError:
        value = -1
    if value < 0:
        return LOW_GB, "DISK_LOW_GB: %r is not a number of GB; %d is used" % (text, LOW_GB)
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
        seen.append((looked, found))
        while falling is not None and looked - seen[0][0] > within * 60:
            seen.popleft()
        if falling is None:
            while len(seen) > 1:
                seen.popleft()
        why = met(seen, below, falling, within)
        if why:
            return found, why
        if timeout and looked - start >= timeout:
            return None
        due = looked + every
        if timeout:
            due = min(due, start + timeout)
        while clock() < due:
            sleep(min(PIECE, due - clock()))


# The likely cause

def places():
    """Where a runaway file is most likely to be, the temporary folders first."""
    found = ["/private/tmp", os.environ.get("TMPDIR"), os.path.expanduser("~")]
    return [path for path in found if path and os.path.isdir(path)]


def largest(roots, since, seconds, best=None):
    """([(bytes on the disk, time written, path)] of the MOST_FILES largest files under ROOTS written since SINCE, largest
    first; whether it stopped for want of time). Links are not followed and no other disk is entered; what cannot be read, or
    has gone, is passed over, and so are other apps' folders. BEST, where given, fills as it goes."""
    others = {os.path.join(os.path.expanduser("~"), "Library", name) for name in OTHERS}
    deadline = monotonic() + seconds
    best, seen = [] if best is None else best, set()
    for root in roots:
        try:
            device = stat(root).st_dev
        except OSError:
            continue
        folders = [root]
        while folders:
            if monotonic() > deadline:
                return sorted(best, reverse=True), True
            try:
                with os.scandir(folders.pop()) as entries:
                    inside = list(entries)
            except OSError:
                continue
            for entry in inside:
                try:
                    about = stat(entry.path, follow_symlinks=False)
                except OSError:
                    continue
                if about.st_dev != device or (about.st_dev, about.st_ino) in seen:
                    continue
                if entry.is_dir(follow_symlinks=False) and entry.path not in others:
                    seen.add((about.st_dev, about.st_ino))
                    folders.append(entry.path)
                elif entry.is_file(follow_symlinks=False) and about.st_mtime >= since:
                    seen.add((about.st_dev, about.st_ino))
                    heapq.heappush(best, (about.st_blocks * 512, about.st_mtime, entry.path))
                    if len(best) > MOST_FILES:
                        heapq.heappop(best)
    return sorted(best, reverse=True), False


def search(roots, since, seconds):
    """`largest`, in a thread of its own, so that a folder that never answers (a disk that hangs, a question macOS wants
    answered) cannot hold the wait: after SECONDS and GRACE, what has been found so far is given, as cut short."""
    best, done = [], []
    worker = threading.Thread(target=lambda: done.append(largest(roots, since, seconds, best)), daemon=True)
    worker.start()
    worker.join(seconds + GRACE)
    return done[0] if done else (sorted(best, reverse=True), True)     # sorted copies first: the thread may still add


def size_said(size):
    return gb(size) if size >= GB // 10 else "%d MB" % round(size / 1024 ** 2)


def cause():
    """The lines that name the likely cause."""
    roots = places()
    files, cut = search(roots, clock() - LATELY, SEARCH)
    if files:
        lines = ["Largest files written in the last %d minutes:" % (LATELY // 60)]
        lines += ["  %s  %s  %s" % (size_said(size), time.strftime("%H:%MZ", time.gmtime(written)), safe_name(path))
                  for size, written, path in files]
    else:
        lines = ["No file written in the last %d minutes was found where it looked: %s"
                 % (LATELY // 60, ", ".join(map(safe_name, roots)))]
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
        description="Wait until a condition is met, print which, then name the largest files written in the last 15 minutes "
                    "in the temporary folders and the home folder (searched for 10 seconds at most). Exit 0; 5 at the "
                    "timeout, with nothing on standard output; 4 when the room cannot be read. Give --below, or --falling "
                    "with --within, or both. Made to be run as a background command.")
    waiting.add_argument("--below", type=number, metavar="GB", help="return when less than GB is free")
    waiting.add_argument("--falling", type=number, metavar="GB", help="return when more than GB went within --within")
    waiting.add_argument("--within", type=number, metavar="MINUTES", help="the time --falling looks back over")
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
        if args.timeout < 0:
            waiting.error("--timeout must be a number of seconds from 0 up, not %g" % args.timeout)
    return args


def main(argv=None):
    args = parse(argv)
    try:
        if args.verb == "status":
            found = look()
            print(json.dumps({"free_gb": round(found.free / GB, 1), "total_gb": round(found.total / GB, 1)})
                  if args.json else line(found))
            return EXIT_OK
        reached = wait(args.below, args.falling, args.within, args.timeout, args.every)
    except Cannot as problem:
        sys.stderr.write("%s: %s\n" % (PROG, problem))
        return EXIT_CANNOT
    except KeyboardInterrupt:
        return 130
    if reached is None:
        sys.stderr.write("%s: nothing to report: in %g seconds no condition was met. Run it again to keep watching.\n"
                         % (PROG, args.timeout))
        return EXIT_TIMEOUT
    print("%s: %s" % (line(reached[0]), reached[1]), flush=True)        # the warning first: the search may take a while
    for text in cause():
        print(text)
    return EXIT_OK
