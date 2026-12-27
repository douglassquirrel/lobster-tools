"""Read the Mac once: the 15-minute load and cores, the swap in use, the largest program, the disk's free room.

Memory is `top`'s MEM, macOS's physical footprint, which takes in the compressed part; its
CMPRS column is not used, since for a virtual machine it can exceed the footprint.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass
from datetime import timezone

from . import disk
from .mail import clock
from .once import Parser
from .shown import safe_name

PROG = "mac-state"
EXIT_OK, EXIT_UNKNOWN, EXIT_LOG, EXIT_STOPPED = 0, 1, 3, 130
TIME_LIMIT = 60
TOP_PATH, SYSCTL_PATH, PS_PATH = "/usr/bin/top", "/usr/sbin/sysctl", "/bin/ps"
TOP_ARGS = ["-l", "1", "-o", "mem", "-n", "5", "-stats", "pid,mem"]
SWAP_ARGS = ["-n", "vm.swapusage"]
NAME_LIMIT = 80
PATH_SIZE = 4096
platform = sys.platform
getloadavg = getattr(os, "getloadavg", None)
cpu_count = os.cpu_count

UNITS = {"B": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}
SIZE = re.compile(r"(\d+(?:\.\d+)?)([BKMGT])[+-]?")
SWAP = re.compile(r"total = (\S+)\s+used = (\S+)")


@dataclass
class Reading:
    """One reading of the Mac. A figure that could not be read is None."""

    load: float | None
    cores: int | None
    swap_used: int | None
    swap_total: int | None
    program: str | None
    program_bytes: int | None
    disk_free: int | None = None
    disk_total: int | None = None


def parse_size(text: str) -> int | None:
    """Bytes for a size as `top` and `sysctl` write it (2061M, 1.5G), or None."""
    found = SIZE.fullmatch(text)
    if not found:
        return None
    return int(float(found.group(1)) * UNITS[found.group(2)])


def parse_top(text: str) -> tuple[int, int] | None:
    """(pid, bytes) of the largest row under `PID MEM`, or None if any row cannot be read."""
    lines = iter(text.splitlines())
    for line in lines:
        if line.split() == ["PID", "MEM"]:
            break
    rows = []
    for line in lines:
        parts = line.split()
        if not parts:
            continue
        size = parse_size(parts[1]) if len(parts) == 2 else None
        if size is None or not parts[0].isdigit():
            return None
        rows.append((int(parts[0]), size))
    return max(rows, key=lambda row: row[1]) if rows else None


def parse_swap(text: str) -> tuple[int, int] | None:
    """(used, total) bytes from `sysctl -n vm.swapusage`, or None."""
    found = SWAP.search(text)
    if not found:
        return None
    total, used = parse_size(found.group(1)), parse_size(found.group(2))
    if total is None or used is None:
        return None
    return used, total


def optional_name(name: str | None) -> str | None:
    return None if name is None else safe_name(name)


def gb(size: int) -> float:
    """A size in bytes as GB, rounded to one decimal as shown."""
    return round(size / UNITS["G"], 1)


def optional_gb(size: int | None) -> float | None:
    return None if size is None else gb(size)


def word(value: object, fmt: str) -> str:
    """The figure in its format, or the word unknown when it could not be read."""
    return "unknown" if value is None else fmt.format(value)


def load_text(reading: Reading) -> str:
    load = word(reading.load, "{:.2f}")
    cores = "an unknown number of cores" if reading.cores is None else f"{reading.cores} cores"
    return f"load {load} (15 min average) on {cores}"


def swap_text(reading: Reading) -> str:
    if reading.swap_used is None or reading.swap_total is None:
        return "swap unknown"
    used, total = gb(reading.swap_used), gb(reading.swap_total)
    return f"swap {used:.1f} GB used of {total:.1f} GB"


def program_text(reading: Reading) -> str:
    if reading.program_bytes is None:
        return "largest program: unknown"
    name = "name unknown" if reading.program is None else safe_name(reading.program)
    return f"largest program: {name}, {gb(reading.program_bytes):.1f} GB"


def disk_text(reading: Reading) -> str:
    if reading.disk_free is None or reading.disk_total is None:
        return "disk unknown"
    return f"disk {gb(reading.disk_free):.1f} GB free of {gb(reading.disk_total):.1f} GB"


def line(reading: Reading) -> str:
    return "; ".join([load_text(reading), swap_text(reading), program_text(reading), disk_text(reading)])


def load_clause(reading: Reading, mark: float | None) -> str | None:
    if reading.load is None or mark is None:
        return None
    shown = round(reading.load, 2)
    if shown <= mark:
        return None
    return (f"the 15-minute average {shown:.2f} is {shown - mark:.2f} "
            f"over the load mark of {mark:g}")


def program_clause(reading: Reading, mark: float | None) -> str | None:
    if reading.program_bytes is None or mark is None:
        return None
    shown = gb(reading.program_bytes)
    if shown <= mark:
        return None
    if reading.program is None:
        who = "a program whose name is unknown"
    else:
        who = safe_name(reading.program)
    return (f"{who}, at {shown:.1f} GB, is {shown - mark:.2f} GB "
            f"over the program mark of {mark:g} GB")


def disk_clause(reading: Reading, mark: float | None) -> str | None:
    if reading.disk_free is None or mark is None:
        return None
    shown = gb(reading.disk_free)
    if shown >= mark:
        return None
    return f"the disk has {shown:.1f} GB free, {mark - shown:.2f} GB under the disk mark of {mark:g} GB"


def unchecked_clauses(reading: Reading, load_mark: float | None,
                      program_mark: float | None, disk_mark: float | None = None) -> list[str]:
    """A clause for each mark given whose figure could not be read, so it could not be checked."""
    clauses = []
    if load_mark is not None and reading.load is None:
        clauses.append(f"the load mark of {load_mark:g} (the 15-minute average is unknown)")
    if program_mark is not None and reading.program_bytes is None:
        clauses.append(f"the program mark of {program_mark:g} GB "
                       "(the largest program is unknown)")
    if disk_mark is not None and reading.disk_free is None:
        clauses.append(f"the disk mark of {disk_mark:g} GB (the free room is unknown)")
    return clauses


def tell(reading: Reading, load_mark: float | None, program_mark: float | None,
         disk_mark: float | None = None) -> str | None:
    clauses = [load_clause(reading, load_mark), program_clause(reading, program_mark),
               disk_clause(reading, disk_mark)]
    passed = [clause for clause in clauses if clause is not None]
    unchecked = unchecked_clauses(reading, load_mark, program_mark, disk_mark)
    parts = []
    if passed:
        parts.append("a mark is passed: " + "; ".join(passed))
    if unchecked:
        parts.append("a mark could not be checked: " + "; ".join(unchecked))
    if not parts:
        return None
    return "TELL SQUIRREL: the Mac's load: " + "; ".join(parts) + "."


def log_row(when: str, reading: Reading) -> str:
    columns = [
        when,
        word(reading.load, "{:.2f}"),
        word(reading.cores, "{}"),
        word(optional_gb(reading.swap_used), "{:.1f}"),
        word(optional_gb(reading.swap_total), "{:.1f}"),
        word(optional_name(reading.program), "{}"),
        word(optional_gb(reading.program_bytes), "{:.1f}"),
        word(optional_gb(reading.disk_free), "{:.1f}"),
    ]
    return "\t".join(columns) + "\n"


def as_dict(reading: Reading, said: str | None) -> dict[str, object]:
    return {
        "load_15_min": None if reading.load is None else round(reading.load, 2),
        "cores": reading.cores,
        "swap_used_gb": optional_gb(reading.swap_used),
        "swap_total_gb": optional_gb(reading.swap_total),
        "largest_program": optional_name(reading.program),
        "largest_program_gb": optional_gb(reading.program_bytes),
        "disk_free_gb": optional_gb(reading.disk_free),
        "disk_total_gb": optional_gb(reading.disk_total),
        "tell": said,
    }


class Unread(Exception):
    """One figure could not be read; the message says why."""


def run_program(args: list[str]) -> str:
    """What one of the three fixed readings prints. Any other argument list is refused."""
    ps = (len(args) == 5 and args[:4] == [PS_PATH, "-o", "ucomm=", "-p"] and args[4].isdigit())
    if not ps and args not in ([TOP_PATH] + TOP_ARGS, [SYSCTL_PATH] + SWAP_ARGS):
        raise ValueError("mac-state runs no such program: %r" % (args,))
    name = os.path.basename(args[0])
    # ps spoils letters beyond ASCII in the C locale; the other two write 5120,00M in some others.
    locale = "en_US.UTF-8" if ps else "C"
    try:
        done = subprocess.run(args, check=False, stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=TIME_LIMIT,
                              env=dict(os.environ, LC_ALL=locale))
    except FileNotFoundError:
        raise Unread("%s was not found" % name) from None
    except subprocess.TimeoutExpired:
        raise Unread("%s gave no answer in %d s" % (name, TIME_LIMIT)) from None
    except OSError as error:
        raise Unread("%s could not be run: %s" % (name, error.strerror)) from None
    if done.returncode != 0:
        raise Unread("%s ended with %d" % (name, done.returncode))
    return done.stdout


def library():
    """The Mac's system library, which holds proc_pidpath (libproc.h)."""
    return ctypes.CDLL(None)


def path_of(pid: int) -> str | None:
    """The path of the program's own file, which the program cannot write over, or None."""
    buffer = ctypes.create_string_buffer(PATH_SIZE)
    try:
        length = library().proc_pidpath(pid, buffer, PATH_SIZE)
    except (OSError, AttributeError):
        return None
    return buffer.value.decode("utf-8", "replace") if length > 0 else None


def program_name(pid: int) -> str:
    """The name of the program's file; where there is no path, ps's short one (ucomm, 16 letters).
    Never what the program calls itself (ps's comm): that can hold anything at all."""
    if pid == 0:
        return "kernel_task"
    path = path_of(pid)
    if path:
        name = path.rsplit("/", 1)[-1]
    else:
        name = run_program([PS_PATH, "-o", "ucomm=", "-p", str(pid)]).strip()
    if not name:
        raise Unread("ps gave no name")
    return name[:NAME_LIMIT]


def read_mac() -> tuple[Reading, list[str]]:
    """One reading, and a sentence for each figure that could not be read."""
    problems = []
    reading = Reading(None, cpu_count(), None, None, None, None)
    try:
        reading.load = getloadavg()[2]
    except (OSError, TypeError):
        problems.append("the load average could not be read")
    if reading.cores is None:
        problems.append("the number of cores could not be read")
    try:
        largest = parse_top(run_program([TOP_PATH] + TOP_ARGS))
        if largest is None:
            raise Unread("top printed no table this can read")
        pid, reading.program_bytes = largest
        try:
            reading.program = program_name(pid)
        except Unread as why:
            problems.append("the largest program's name could not be read: %s" % why)
    except Unread as why:
        problems.append("the largest program could not be read: %s" % why)
    try:
        swap = parse_swap(run_program([SYSCTL_PATH] + SWAP_ARGS))
        if swap is None:
            raise Unread("sysctl printed nothing this can read")
        reading.swap_used, reading.swap_total = swap
    except Unread as why:
        problems.append("the swap could not be read: %s" % why)
    found = disk.room(os.path.expanduser("~"))
    if found is None:
        problems.append("the free room of the disk could not be read")
    else:
        reading.disk_free, reading.disk_total = found.free, found.total
    return reading, problems


def say(message: str) -> None:
    sys.stderr.write("%s: %s\n" % (PROG, message))


def parse(argv):
    parser = Parser(
        prog=PROG, formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Read the Mac once and print one line: the load over 15 minutes and the cores, "
                    "the swap in\nuse and its total, the largest program by memory, by name "
                    "only, and the room free on the\ndisk of the home folder. It stops, restarts and "
                    "sends nothing. Exit 0, also past a mark;\n1 when a figure is unknown; 2 for a wrong "
                    "argument; 3 when the log could not be written.\nFor a Mac. The three marks have "
                    "no default: with none given it tells nobody.")
    parser.add_argument("--load-mark", metavar="N",
                        help="a second line, TELL SQUIRREL, when the load is over N")
    parser.add_argument("--program-mark", metavar="GB",
                        help="the same when the largest program holds more than GB")
    parser.add_argument("--disk-mark", metavar="GB",
                        help="the same when less than GB is free on the disk")
    parser.add_argument("--log", metavar="FILE",
                        help="add the figures to FILE as one tab-separated line, time in UTC")
    parser.add_argument("--json", action="store_true",
                        help="the same facts as fields, on one line")
    parser.add_argument("--dry-run", action="store_true",
                        help="read and print, and add nothing to the log")
    args = parser.parse_args(argv)
    for name in ("load_mark", "program_mark", "disk_mark"):
        text = getattr(args, name)
        if text is None:
            continue
        try:
            value = float(text)
        except ValueError:
            value = math.nan
        if not 0 < value < math.inf:
            parser.error("--%s must be a number above 0, not %r" % (name.replace("_", "-"), text))
        setattr(args, name, value)
    return args


def ends_mid_line(fd: int) -> bool:
    """True when the file has something in it and does not end with a line break."""
    found = os.fstat(fd)
    if not stat.S_ISREG(found.st_mode) or not found.st_size:
        return False
    os.lseek(fd, -1, os.SEEK_END)
    return os.read(fd, 1) != b"\n"


def add_to_log(path: str, reading: Reading) -> bool:
    """One row, in one write (as `append` in diary.py), on a line of its own."""
    when = clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o666)
        try:
            row = (b"\n" if ends_mid_line(fd) else b"") + log_row(when, reading).encode("utf-8")
            written = os.write(fd, row)
        finally:
            os.close(fd)
    except OSError as error:
        say("the reading was not added to %s: %s. Give a file in a folder that exists and can be "
            "read and written." % (path, error.strerror))
        return False
    if written != len(row):
        say("only part of the reading was added to %s: %d of the row's %d bytes are at its end. "
            "Is the disk full?" % (path, written, len(row)))
        return False
    return True


def main(argv=None):
    args = parse(argv)
    if platform != "darwin":
        say("this reads a Mac and this is not one: run it on the Mac, not in a virtual machine.")
        return EXIT_UNKNOWN
    try:
        return report(args)
    except KeyboardInterrupt:
        say("stopped.")
        return EXIT_STOPPED
    except OSError as error:
        say("stopped by an error: %s." % (error.strerror or error))
        return EXIT_UNKNOWN


def put(text: str) -> None:
    """Print, with a ? for each letter the output's encoding cannot write."""
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "ascii"
        print(text.encode(encoding, "replace").decode(encoding))


def report(args) -> int:
    reading, problems = read_mac()
    said = tell(reading, args.load_mark, args.program_mark, args.disk_mark)
    if args.json:
        put(json.dumps(as_dict(reading, said)))
    else:
        put(line(reading))
        if said:
            put(said)
    sys.stdout.flush()   # before the log, which may hang: the lines are what matters
    for problem in problems:
        say(problem)
    if args.log is not None and args.dry_run:
        say("dry run: nothing was added to %s" % args.log)
    elif args.log is not None and not add_to_log(args.log, reading):
        return EXIT_LOG
    return EXIT_UNKNOWN if problems else EXIT_OK
