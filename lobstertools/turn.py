"""job turn: run one command when no other holds the turn, over every project that shares the folder (PLAN.md
"`job turn`").

A place in the queue is a file in DIR/NAME/places/, locked by the `job turn` that took it for as long as that program
lives. The system drops the lock when the program ends, however it ends, so whether a place is still held is never
guessed from a process number or a command line. Files of places are used again and never deleted. The command is started by
secrets.run_command, never through a shell: with the caller's own streams, or with pipes where its output is kept.
"""
import contextlib
import fcntl
import io
import json
import os
import select
import signal
import sys
import time
from datetime import datetime

from lobstertools import config, disk, durations, job, kept_output, onmac, passes
from lobstertools.cleancopy import LOCAL, CannotCopy, CleanCopy
from lobstertools.each import Stop
from lobstertools.kept_output import KEEPS
from lobstertools.secrets import PASSED_ON, UNDER_SECRETS, Refusal, run_command

WAITING, RUNNING, ENDED, GIVEN_UP, PASSED_OVER = "waiting", "running", "ended", "given up", "passed over"
FINISHED = (ENDED, GIVEN_UP, PASSED_OVER)
# How a run came to start; kept in the record. "at most" (beside another, its time to wait passed) is only of older versions.
TURN, AT_MOST, UNDER = "turn", "at most", "under"
EXIT_FOLDER = 125                                      # as env and nohup end when they themselves fail
INSIDE = "LOBSTER_JOB_TURN"                            # set for the command: the queue whose turn it runs in
HOME_FOLDER = os.path.join("~", ".lobster-tools", "turns")
UNDER_UNLESS_SET = "5m"
EVERY = 1
SAY_WAIT = 5
now = time.monotonic
sleep = time.sleep


def load():
    """The Mac's load over the last minute."""
    return os.getloadavg()[0]


def say(text):
    """One line of job turn's own on stderr. A reader that has gone, or takes nothing, costs the line and never the run."""
    try:
        if not can_take(sys.stderr):
            return
        sys.stderr.write("job turn: %s\n" % text)
        sys.stderr.flush()
    except OSError:
        sys.stderr = io.StringIO()


def can_take(stream):
    """False when STREAM is a descriptor that takes nothing for SAY_WAIT seconds; a stream with none takes all."""
    try:
        fd = stream.fileno()
    except (OSError, AttributeError):
        return True
    return bool(select.select([], [fd], [], SAY_WAIT)[1])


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
    """Written over what was there and then cut to length, so that a write refused by a full disk does not empty the place."""
    data = (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8", "surrogateescape")
    done = 0
    while done < len(data):
        done += os.pwrite(fd, data[done:], done)
    os.ftruncate(fd, len(data))


def read_entry(path):
    """What a place's file says; one that cannot be read, cut short as it was written, counts as ended unless it is held."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as handle:
            entry = json.load(handle)
        if isinstance(entry["number"], int) and entry["state"]:
            return entry
    except (ValueError, KeyError, TypeError):
        pass
    return {"number": 0, "state": ENDED, "unreadable": True}


# A place whose program is there but whose file cannot be read: whose it is is not known, so it is waited for.
UNREADABLE_HELD = {"number": 0, "state": RUNNING, "how": TURN, "project": "(unknown)",
                   "command": "(its place cannot be read)", "asked": "?", "started": "?", "pid": "?"}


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
            entry, held = read_entry(path), job.locked(path)
            if held and entry.get("unreadable"):
                entry = UNREADABLE_HELD
            found.append(dict(entry, path=path, held=held))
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

    def start(self, place, short=float("inf")):
        """Start PLACE if none is in its way, or in any case when it is a short one. An --under run is in the way once
        it has run for more than SHORT seconds. Returns whether it started, the places in the way, and those passed
        over: left by a program that is gone."""
        with self.books():
            places = self.places()
            before = in_the_way(places, place.number, short)
            if before and place.entry["how"] != UNDER:
                return False, before, []
            gone = [other for other in places if left_behind(other)]
            for other in gone:
                with open(other["path"], "r+b") as handle:
                    write_entry(handle.fileno(), dict(read_entry(other["path"]), state=PASSED_OVER))
            place.write(state=RUNNING, started=job.stamp())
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
                kept_output.write_whole(fd, (json.dumps(line, ensure_ascii=False) + "\n").encode("utf-8", "surrogateescape"))
            finally:
                os.close(fd)


def left_behind(place):
    return not place["held"] and place["state"] not in FINISHED


def in_the_way(places, number, short=float("inf")):
    """The places that the one with NUMBER waits for: those still held that came before it or already run, so that one
    long run goes at a time. An --under run counts once it has run for more than SHORT seconds."""
    def counts(place):
        if place["how"] == UNDER:
            return running_for(place) > short
        return place["number"] < number or (place["state"] == RUNNING and place["number"] != number)

    return [place for place in places if place["held"] and counts(place)]


def running_for(place):
    """The seconds since a place's program started its command; 0 when that is not known."""
    try:
        began, moment = (datetime.fromisoformat(stamp) for stamp in (place["started"], job.stamp()))
    except (KeyError, TypeError, ValueError):
        return 0
    return (moment - began).total_seconds()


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


def still_waiting(waited, before):
    """The line for a run whose most to wait has passed."""
    running = next((place for place in before if place["state"] == RUNNING), None)
    text = "waited %s, the most asked for, and still waiting: one long run at a time" % job.length(waited)
    if running is None:
        return text
    return "%s; %s (process %s; if it hangs, a person must stop it)" % (text, doing(running), running["pid"])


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
    queue = args.queue or getattr(args, "on", None) or job.DEFAULT_QUEUE
    if args.dir:
        return Turns(os.path.abspath(args.dir), queue)
    top = settings.get("TURNS_DIR") or os.path.expanduser(HOME_FOLDER)
    if not os.path.isabs(top):
        raise job.Failure(job.EXIT_USAGE, "TURNS_DIR: %r is not a full path, so each project would have a queue of its "
                                          "own; write it whole, from /" % top)
    return Turns(os.path.normpath(top), queue)


def confs(folder):
    """Where a lobster.conf may stand, from FOLDER up, nearest first."""
    while True:
        yield os.path.join(folder, "lobster.conf")
        if os.path.dirname(folder) == folder:
            return
        folder = os.path.dirname(folder)


def read_settings(path):
    with open(path, encoding="utf-8") as handle:
        return config.parse_conf(handle.read(), "")


def kind_of(folder):
    """KIND in the nearest lobster.conf from FOLDER up, or None."""
    for path in confs(folder):
        try:
            return read_settings(path).get("KIND")
        except FileNotFoundError:
            continue
        except (OSError, ValueError, config.ConfigError):
            return None
    return None


def working_folder():
    """The folder this run is in, or "." when it is gone already: nothing there can be read, so nothing is kept."""
    try:
        return os.getcwd()
    except OSError:
        return "."


def project_of(folder):
    """SELF in the nearest lobster.conf from FOLDER up, else FOLDER's own name."""
    for path in confs(folder):
        try:
            name = read_settings(path).get("SELF")
        except (OSError, ValueError, config.ConfigError):
            continue
        if name:
            return name
    return os.path.basename(folder) or folder


def keep_setting(folder):
    """What the nearest lobster.conf that speaks of KEEP_OUTPUT asks, as (keep, why not). Output is kept only where one says
    yes. WHY NOT is given when one says no or another word, or cannot be read; (False, None) when none speaks of it."""
    for path in confs(folder):
        try:
            value = read_settings(path).get("KEEP_OUTPUT")
        except FileNotFoundError:
            continue
        except (OSError, ValueError, config.ConfigError) as error:
            return False, "%s cannot be read (%s), so nothing is kept" % (path, error)
        if value == "yes":
            return True, None
        if value == "no":
            return False, "lobster.conf says KEEP_OUTPUT=no: nothing is kept"
        if value is not None:
            return False, "lobster.conf says KEEP_OUTPUT=%r, which is neither yes nor no: nothing is kept" % value
    return False, None


# The run

def take_turn(args, command):
    """Wait for the turn, run COMMAND in it, and return its exit code."""
    settings = Settings()
    turns = turns_of(args, settings)
    at_most = args.at_most or settings.length("TURN_AT_MOST")
    under = settings.length("TURN_UNDER", UNDER_UNLESS_SET)
    how = UNDER if args.under and args.under <= under else TURN
    inside = os.environ.get(INSIDE) == turns.path
    folder = working_folder()       # asked once, now: it may be gone by the time the turn comes
    if os.environ.get(KEEPS) == "yes":          # what is asked here could not be done: the outer turn keeps it all
        off = None if args.no_output else keep_setting(folder)[1]
        if args.no_output or off:
            asked = "--no-output:" if args.no_output else "this folder asks that nothing is kept (%s), but" % off
            raise job.Failure(job.EXIT_USAGE, "%s the job turn this one is inside keeps all that is printed; "
                              "give --no-output to that one" % asked)
    if args.on is None and (args.needs is not None or args.or_here or args.named):
        raise job.Failure(job.EXIT_USAGE, "--needs, --or-here and --with go with --on NAME only")
    if args.on is not None and args.clean is None:
        raise job.Failure(job.EXIT_USAGE, "--on sends one commit: name it with --clean COMMIT")
    clean, argv, remote = None, command, None
    if args.clean is not None:
        try:
            clean = CleanCopy(args.clean, folder)
            if args.on is None:
                argv, left = clean.command(command), clean.left()
            else:
                left, remote = [], onmac.Remote(args.on, settings.get, kind_of(folder), clean, command, args.needs,
                                                args.named)
        except CannotCopy as why:
            raise job.Failure(job.EXIT_USAGE, "--clean: %s" % why) from None
        except onmac.Refused as why:
            raise job.Failure(job.EXIT_USAGE, str(why)) from None
    if args.dry_run:
        return foresee(turns, command, under, at_once=inside or how == UNDER, clean=clean, remote=remote)
    if clean:
        for text in left:
            say(text)
    if inside:
        say("inside a turn already: running at once")
        say_if_disk_low(settings)
        suite = suite_of(args, folder, clean)
        with stops_passed_on() as stop:
            code = remote.run(say, stop) if remote else run(argv, turns, stop, clean)
        return told_of(suite, code)
    if args.under and how == TURN:
        say("--under %s is more than TURN_UNDER (%s), so it takes its turn"
            % (short_length(args.under), short_length(under)))
    project = args.project or project_of(folder)
    with stops_passed_on() as stop:
        with usable(turns):
            place = turns.enter(project, job.shown(command), how)
        state = GIVEN_UP
        try:
            with usable(turns):
                waited = wait_for_turn(turns, place, at_most, under, stop)
            if waited is None:
                say("stopped while waiting: the place is given up, the command not run")
                return 128 + stop.signum
            state = ENDED
            if not remote:
                say_if_disk_low(settings)
            kept, told = keeping(args.no_output, turns, place.number, project, folder)
            if kept:
                with contextlib.suppress(OSError), turns.books():
                    place.write(output=kept.path)       # so that the file is known while the run goes on
            suite = suite_of(args, folder, clean)
            try:
                def run_it():
                    return remote.run(say, stop, kept) if remote else run(argv, turns, stop, clean, kept, told)

                code = told_of(suite, recorded(turns, place, waited, run_it, clean, kept, remote))
            finally:
                if kept:
                    kept.report()
        finally:
            turns.leave(place, state)
    if remote and args.or_here and code == onmac.NO_ANSWER and not remote.started and stop.signum is None:
        say("running it here instead, as --or-here asks")
        args.on = args.needs = args.queue = None
        args.named = []                     # --clean here copies the whole tree
        args.clean = clean.commit           # the commit that was to be sent, whatever its name stands for by now
        args.or_here = False
        return take_turn(args, command)
    return code


def suite_of(args, folder, clean):
    """What watches the repository for a run its caller says is the whole suite (--suite), else None."""
    return passes.Suite(args.project or project_of(folder), folder, clean, say) if args.suite else None


def told_of(suite, code):
    if suite:
        suite.ended(code, job.stamp())
    return code


def say_if_disk_low(settings):
    """One line when the disk of the working folder has little room left. It only says so: the command begins all the same."""
    mark, wrong = disk.low_mark(settings.conf)
    if wrong:
        say(wrong)
    found = disk.room(".")      # not os.getcwd(): the folder may have gone while it waited
    if found is None:
        say("the free room of the disk is not known: the command begins all the same")
    elif disk.is_low(found, mark):
        say("only %s free on the disk of this folder, under %g GB: the command begins all the same"
            % (disk.gb(found.free), mark))


def keeping(no_output, turns, number, project, folder):
    """(Where this run's output is to be kept, or None with the reason said; what the command is told of it)."""
    chosen = {KEEPS: "no"}              # somebody chose that nothing is kept: a turn inside this one keeps nothing either
    if no_output:
        say("--no-output: nothing of what the command prints is kept")
        return None, chosen
    if os.environ.get(UNDER_SECRETS):
        say("under secrets run: nothing is kept, so that no value is written to disk")
        return None, {}
    if os.environ.get(KEEPS) == "no":
        say("the job turn this one is inside keeps nothing: nothing is kept")
        return None, chosen
    keep, off = keep_setting(folder)
    if off:
        say(off)
        return None, chosen
    if not keep:
        if os.environ.get(KEEPS) != "yes":      # inside a turn that keeps, that one has it all: nothing to say
            say("nothing is kept: no lobster.conf here says KEEP_OUTPUT=yes")
        return None, {}
    if kept_output.at_terminal():
        say("at a terminal: the command has it as it is, and nothing is kept")
        return None, {}
    try:
        return kept_output.Kept(turns.folder("outputs"), number, project, say), {KEEPS: "yes"}
    except OSError as error:
        say("the output is not kept: %s" % (error.strerror or error))
        return None, {}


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


def wait_for_turn(turns, place, at_most, short, stop):
    """Wait until PLACE has started; the seconds waited, or None when a stop came first. Once AT_MOST seconds have passed
    it says so, and waits on: a second long run beside the first would make both slower, and the next wait longer."""
    began, said, overdue = now(), None, False
    while True:
        if stop.signum is not None:
            return None
        waited = now() - began
        started, before, gone = turns.start(place, short)
        for other in gone:
            if other["how"] != UNDER:
                say(passed_over(other))
        if started:
            if said:
                say("the turn is yours after %s" % job.length(waited))
            return waited
        line = why_waiting(before)
        if line != said:
            say(line)
            said = line
        if at_most is not None and waited >= at_most and not overdue:
            say(still_waiting(waited, before))
            overdue = True
        sleep(EVERY)


def recorded(turns, place, waited, run_it, clean, kept, remote=None):
    """What RUN_IT returns, the command's exit code, with a line for the run added to the record."""
    load_start, began = load(), now()
    code = run_it()
    try:
        turns.record({"ended": job.stamp(), "project": place.entry["project"], "command": place.entry["command"],
                      "how": place.entry["how"], "waited": round(waited), "took": round(now() - began), "exit": code,
                      "load_start": round(load_start, 2), "load_end": round(load(), 2),
                      **({"commit": clean.commit} if clean else {}), **(remote.extra() if remote else {}),
                      **({"output": kept.path} if kept and kept.pumps else {}),
                      **({"output_part": True} if kept and kept.pumps and kept.part else {})})
    except OSError as error:
        say("this run is not recorded: %s: %s" % (turns.runs, error.strerror or error))
    return code


def run(command, turns, stop, clean, kept=None, told=None):
    """Run COMMAND here or, with CLEAN, in a copy of its commit made for this run alone; its exit code."""
    if clean is None:
        if stop.signum is not None:         # it came while there was no command to tell of it
            return 128 + stop.signum
        return start_command(command, turns, stop, kept=kept, told=told)
    try:
        with clean.made(say, lambda: stop.times) as folder:
            if stop.signum is not None:         # it came while the copy was made
                return 128 + stop.signum
            say("commit %s, in %s" % (clean.commit, folder))
            return start_command(command, turns, stop, folder, kept, told)
    except CannotCopy as why:
        say("no copy of commit %s: %s; the command is not run" % (clean.commit, why))
        return EXIT_FOLDER if stop.signum is None else 128 + stop.signum


def start_command(command, turns, stop, folder=None, kept=None, told=None):
    env = dict(os.environ, **{INSIDE: turns.path}, **(told or {}))
    if folder:          # nothing of the caller's may send the command's git back to the project's own repository
        env = {name: value for name, value in dict(env, PWD=folder).items() if name not in LOCAL}
    try:
        return run_command(command, env, None, stop.relay, cwd=folder, kept=kept)
    except Refusal as refused:
        say(str(refused))
        return refused.code


def foresee(turns, command, short, at_once, clean, remote=None):
    where = ", in a copy of commit %s" % clean.commit if clean else ""
    if remote:
        print("Would run on %s, commit %s: %s" % (remote.where(), clean.commit, job.shown(command)))
        with usable(turns):
            before = in_the_way(turns.look(), float("inf"), short)
        if before and not at_once:
            print(why_waiting(before))
        return job.EXIT_OK
    with usable(turns):
        before = in_the_way(turns.look(), float("inf"), short)
    if before and not at_once:
        print("Would run in its turn%s: %s\n%s" % (where, job.shown(command), why_waiting(before)))
    else:
        print("Would run at once%s: %s" % (where, job.shown(command)))
    return job.EXIT_OK
