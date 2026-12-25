"""job turn: run one command when no other holds the turn, over every project that shares the folder (PLAN.md
"`job turn`").

A place in the queue is a file in DIR/NAME/places/, locked by the `job turn` that took it for as long as that program
lives. The system drops the lock when the program ends, however it ends, so whether a place is still held is never
guessed from a process number or a command line. Files are used again and never deleted. The command is started by
secrets.run_command, with this terminal and never through a shell.
"""
import contextlib
import fcntl
import json
import os
import signal
import sys
import time

from lobstertools import config, durations, job
from lobstertools.each import Stop
from lobstertools.secrets import PASSED_ON, Refusal, run_command

WAITING, RUNNING, ENDED, GIVEN_UP, PASSED_OVER = "waiting", "running", "ended", "given up", "passed over"
FINISHED = (ENDED, GIVEN_UP, PASSED_OVER)
TURN, AT_MOST, UNDER = "turn", "at most", "under"      # how a run came to start; kept in the record
EXIT_FOLDER = 125                                      # as env and nohup end when they themselves fail
INSIDE = "LOBSTER_JOB_TURN"                            # set for the command: the queue whose turn it runs in
HOME_FOLDER = os.path.join("~", ".lobster-tools", "turns")
UNDER_UNLESS_SET = "5m"
EVERY = 1
now = time.monotonic
sleep = time.sleep


def load():
    """The Mac's load over the last minute."""
    return os.getloadavg()[0]


def say(text):
    sys.stderr.write("job turn: %s\n" % text)
    sys.stderr.flush()


# The places of a queue

class Place:
    """A place this program holds: its open, locked file and what the file says."""

    def __init__(self, fd, entry):
        self.fd, self.entry = fd, entry

    @property
    def number(self):
        return self.entry["number"]

    def write(self, **changes):
        self.entry.update(changes)
        write_entry(self.fd, self.entry)


def write_entry(fd, entry):
    os.ftruncate(fd, 0)
    os.pwrite(fd, (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8", "surrogateescape"), 0)


def read_entry(path):
    """What a place's file says; one that cannot be read, cut short as it was written, counts as ended."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as handle:
            entry = json.load(handle)
        if isinstance(entry["number"], int) and entry["state"]:
            return entry
    except (ValueError, KeyError, TypeError):
        pass
    return {"number": 0, "state": ENDED}


class Turns(job.Queue):
    """The queue of turns in TOP/NAME: its places, and the record of runs. `books` is held while places are read and
    changed, so no two programs ever see the turn free at once."""

    def __init__(self, top, name):
        super().__init__(top, name)
        self.runs = os.path.join(self.path, "runs.jsonl")

    def make(self):
        os.makedirs(self.folder("places"), exist_ok=True)

    def places(self):
        """Every place, lowest number first: what its file says, its path, and whether its program still holds it."""
        found = []
        for name in sorted(os.listdir(self.folder("places"))):
            path = self.folder("places", name)
            found.append(dict(read_entry(path), path=path, held=job.locked(path)))
        return sorted(found, key=lambda place: place["number"])

    def look(self):
        """The places, for one who only looks: makes nothing when there is no queue yet."""
        if not os.path.isdir(self.folder("places")):
            return []
        with self.books():
            return self.places()

    def enter(self, project, command, how=TURN):
        """Take a place at the end, in a finished place's file when there is one."""
        with self.books():
            places = self.places()
            path = next((place["path"] for place in places if not place["held"] and place["state"] in FINISHED),
                        self.folder("places", "%04d" % (len(places) + 1)))
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
            fcntl.flock(fd, fcntl.LOCK_EX)
            place = Place(fd, {"number": max((place["number"] for place in places), default=0) + 1,
                               "project": project, "command": command, "pid": os.getpid(), "asked": job.stamp()})
            place.write(state=WAITING, how=how)
        return place

    def start(self, place, beside=False):
        """Start PLACE if none is before it, or in any case when BESIDE or a short one. Returns whether it started,
        the places before it, and those passed over: left by a program that is gone."""
        with self.books():
            places = self.places()
            before = in_the_way(places, place.number)
            if before and not beside and place.entry["how"] == TURN:
                return False, before, []
            gone = [other for other in places if left_behind(other)]
            for other in gone:
                with open(other["path"], "r+b") as handle:
                    write_entry(handle.fileno(), dict(read_entry(other["path"]), state=PASSED_OVER))
            place.write(state=RUNNING, started=job.stamp(),
                        how=AT_MOST if before and place.entry["how"] == TURN else place.entry["how"])
        return True, before, gone

    def leave(self, place, state):
        """Give PLACE back. A file that cannot be written is let go all the same: the next turn passes it over."""
        with contextlib.suppress(OSError), self.books():
            place.write(state=state)
        os.close(place.fd)

    def record(self, line):
        """Add LINE to the record, whole, in one write."""
        with self.books():
            fd = os.open(self.runs, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
            try:
                os.write(fd, (json.dumps(line, ensure_ascii=False) + "\n").encode("utf-8", "surrogateescape"))
            finally:
                os.close(fd)


def left_behind(place):
    return not place["held"] and place["state"] not in FINISHED


def in_the_way(places, number):
    """The places that the one with NUMBER waits for: those still held before it, but for a short one."""
    return [place for place in places if place["held"] and place["number"] < number and place["how"] != UNDER]


# What is said

def doing(place):
    """What a held place's program is doing, since when, and its command."""
    if place["state"] == WAITING:
        text = "is waiting since %s" % place["asked"]
    else:
        text = {TURN: "has the turn since %s", AT_MOST: "runs beside, its --at-most passed, since %s",
                UNDER: "runs without a turn, as short, since %s"}[place["how"]] % place["started"]
    return "%s %s: %s" % (place["project"], text, place["command"])


def why_waiting(before):
    """The line for a wait: how many are before, and those running, or the first when none has started yet."""
    running = [place for place in before if place["state"] == RUNNING]
    return "waiting: %d before this; %s" % (len(before), "; ".join(map(doing, running or before[:1])))


def passed_over(place):
    since = ("was waiting since %s" % place["asked"] if place["state"] == WAITING
             else "had the turn since %s" % place["started"])
    return "passed over %s, whose program is gone (it %s): %s" % (place["project"], since, place["command"])


def listing(turns):
    """job list --turns: who has the turn, who waits, and whose program is gone."""
    with usable(turns, so=""):
        places = [place for place in turns.look() if place["held"] or left_behind(place)]
    if not places:
        print("Turns %s (%s): nobody has the turn or waits" % (turns.name, turns.path))
        return job.EXIT_OK
    print("Turns %s (%s):" % (turns.name, turns.path))
    for place in places:
        print("  %s" % (doing(place) if place["held"] else
                        "%s: its program is gone; the next turn passes it over: %s"
                        % (place["project"], place["command"])))
    print("Each run is a line in %s" % turns.runs)
    return job.EXIT_OK


# The settings

class Settings:
    """TURNS_DIR, TURN_AT_MOST and TURN_UNDER: LOBSTER_NAME in the environment, else ~/.lobster-tools.conf."""

    def __init__(self):
        try:
            self.conf = config.read_conf(os.path.expanduser("~"))
        except (config.ConfigError, OSError, ValueError) as error:
            raise job.Failure(job.EXIT_USAGE, "~/.lobster-tools.conf cannot be read: %s" % error) from None

    def get(self, name, default=None):
        return os.environ.get("LOBSTER_" + name) or self.conf.get(name) or default

    def length(self, name, default=None):
        text = self.get(name, default)
        try:
            return text and durations.parse(text)
        except durations.BadLength as error:
            raise job.Failure(job.EXIT_USAGE, "%s: %s" % (name, error)) from None


def turns_of(args, settings):
    top = args.dir or settings.get("TURNS_DIR") or os.path.expanduser(HOME_FOLDER)
    return Turns(os.path.abspath(top), args.queue)


def project_of(folder):
    """SELF in the nearest lobster.conf from FOLDER up, else FOLDER's own name."""
    above = folder
    while True:
        try:
            with open(os.path.join(above, "lobster.conf"), encoding="utf-8") as handle:
                name = config.parse_conf(handle.read(), "").get("SELF")
            if name:
                return name
        except (OSError, ValueError, config.ConfigError):
            pass
        if os.path.dirname(above) == above:
            return os.path.basename(folder) or folder
        above = os.path.dirname(above)


# The run

def take_turn(args, command):
    """Wait for the turn, run COMMAND in it, and return its exit code."""
    settings = Settings()
    turns = turns_of(args, settings)
    at_most = args.at_most or settings.length("TURN_AT_MOST")
    under = settings.length("TURN_UNDER", UNDER_UNLESS_SET)
    how = UNDER if args.under and args.under <= under else TURN
    inside = os.environ.get(INSIDE) == turns.path
    if args.dry_run:
        return foresee(turns, command, at_once=inside or how == UNDER)
    if inside:
        say("inside a turn already: running at once")
        with stops_passed_on() as stop:
            return run(command, turns, stop)
    if args.under and how == TURN:
        say("--under %s is more than TURN_UNDER (%s), so it takes its turn"
            % (short_length(args.under), short_length(under)))
    project = args.project or project_of(os.getcwd())
    with stops_passed_on() as stop:
        with usable(turns):
            place = turns.enter(project, job.shown(command), how)
        state = GIVEN_UP
        try:
            with usable(turns):
                waited = wait_for_turn(turns, place, at_most, stop)
            if waited is None:
                say("stopped while waiting: the place is given up, the command not run")
                return 128 + stop.signum
            state = ENDED
            return recorded(turns, place, waited, lambda: run(command, turns, stop))
        finally:
            turns.leave(place, state)


def short_length(seconds):
    """A length of time as it is written on the command line: 90s, 3m, 2h."""
    for size, unit in ((3600, "h"), (60, "m")):
        if seconds % size == 0:
            return "%d%s" % (seconds // size, unit)
    return "%gs" % seconds


@contextlib.contextmanager
def stops_passed_on():
    """SIGTERM, SIGINT and SIGHUP kept, and passed on to the command once there is one, as each does it."""
    stop = Stop()
    before = {signum: signal.signal(signum, stop.handle) for signum in PASSED_ON}
    try:
        yield stop
    finally:
        for signum, handler in before.items():
            signal.signal(signum, handler)


@contextlib.contextmanager
def usable(turns, so="; the command is not run"):
    try:
        yield
    except OSError as error:
        raise job.Failure(EXIT_FOLDER, "cannot use the folder of turns %s: %s%s (--dir or TURNS_DIR names another folder)"
                          % (turns.top, error.strerror or error, so)) from None


def wait_for_turn(turns, place, at_most, stop):
    """Wait until PLACE has started; the seconds waited, or None when a stop came first."""
    began, said = now(), None
    while True:
        if stop.signum is not None:
            return None
        waited = now() - began
        passed = at_most is not None and waited >= at_most
        started, before, gone = turns.start(place, beside=passed)
        for other in gone:
            if other["how"] != UNDER:
                say(passed_over(other))
        if started:
            if place.entry["how"] == AT_MOST:
                say("waited %s, the most asked for: running beside %s"
                    % (job.length(waited), "; ".join("%(project)s: %(command)s" % other for other in before)))
            elif said:
                say("the turn is yours after %s" % job.length(waited))
            return waited
        line = why_waiting(before)
        if line != said:
            say(line)
            said = line
        sleep(EVERY if at_most is None else min(EVERY, at_most - waited))


def recorded(turns, place, waited, run_it):
    """What RUN_IT returns, the command's exit code, with a line for the run added to the record."""
    load_start, began = load(), now()
    code = run_it()
    try:
        turns.record({"ended": job.stamp(), "project": place.entry["project"], "command": place.entry["command"],
                      "how": place.entry["how"], "waited": round(waited), "took": round(now() - began), "exit": code,
                      "load_start": round(load_start, 2), "load_end": round(load(), 2)})
    except OSError as error:
        say("this run is not recorded: %s: %s" % (turns.runs, error.strerror or error))
    return code


def run(command, turns, stop):
    try:
        return run_command(command, dict(os.environ, **{INSIDE: turns.path}), None, stop.relay)
    except Refusal as refused:
        say(str(refused))
        return refused.code


def foresee(turns, command, at_once):
    with usable(turns):
        before = in_the_way(turns.look(), float("inf"))
    if before and not at_once:
        print("Would run in its turn: %s\n%s" % (job.shown(command), why_waiting(before)))
    else:
        print("Would run at once: %s" % job.shown(command))
    return job.EXIT_OK
