"""Read the Mac once: the 15-minute load and cores, the swap in use, the largest program.

Memory is `top`'s MEM, macOS's physical footprint, which takes in the compressed part; its
CMPRS column is not used, since for a virtual machine it can exceed the footprint.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass
from datetime import timezone

from .mail import clock
from .once import Parser

PROG = "mac-state"
EXIT_OK, EXIT_UNKNOWN, EXIT_LOG = 0, 1, 3
TIME_LIMIT = 60
TOP = ["top", "-l", "1", "-o", "mem", "-n", "5", "-stats", "pid,mem"]
SWAPUSAGE = ["sysctl", "-n", "vm.swapusage"]
COLUMNS = ("ucomm=", "comm=")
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


def safe_name(name: str) -> str:
    """The name with each character that is not printable made a question mark."""
    return "".join(char if char.isprintable() else "?" for char in name)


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


def line(reading: Reading) -> str:
    return "; ".join([load_text(reading), swap_text(reading), program_text(reading)])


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


def unchecked_clauses(reading: Reading, load_mark: float | None,
                      program_mark: float | None) -> list[str]:
    """A clause for each mark given whose figure could not be read, so it could not be checked."""
    clauses = []
    if load_mark is not None and reading.load is None:
        clauses.append(f"the load mark of {load_mark:g} (the 15-minute average is unknown)")
    if program_mark is not None and reading.program_bytes is None:
        clauses.append(f"the program mark of {program_mark:g} GB "
                       "(the largest program is unknown)")
    return clauses


def tell(reading: Reading, load_mark: float | None, program_mark: float | None) -> str | None:
    clauses = [load_clause(reading, load_mark), program_clause(reading, program_mark)]
    passed = [clause for clause in clauses if clause is not None]
    unchecked = unchecked_clauses(reading, load_mark, program_mark)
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
        "tell": said,
    }


class Unread(Exception):
    """One figure could not be read; the message says why."""


def run_program(args: list[str]) -> str:
    """What one of the three fixed readings prints. Any other argument list is refused."""
    ps = (len(args) == 5 and args[:2] == ["ps", "-o"] and args[2] in COLUMNS
          and args[3] == "-p" and args[4].isdigit())
    assert args in (TOP, SWAPUSAGE) or ps, "mac-state runs no such program: %r" % (args,)
    try:
        done = subprocess.run(args, check=False, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, errors="replace", timeout=TIME_LIMIT,
                              env=dict(os.environ, LC_ALL="C"))
    except FileNotFoundError:
        raise Unread("%s was not found" % args[0]) from None
    except subprocess.TimeoutExpired:
        raise Unread("%s gave no answer in %d s" % (args[0], TIME_LIMIT)) from None
    except OSError as error:
        raise Unread("%s could not be run: %s" % (args[0], error.strerror)) from None
    if done.returncode != 0:
        raise Unread("%s ended with %d" % (args[0], done.returncode))
    return done.stdout


def own_name(short: str, long: str) -> str:
    """The program's name from `ps`: `short` is the real one, cut at 16 letters (ucomm); `long`
    (comm) is whole but is whatever the program last wrote over it, so it is used only when it
    begins as the real one does, and then without its folders and anything like an option."""
    whole = long.strip().rsplit("/", 1)[-1].split(" -")[0]
    cut = len(short.encode("utf-8")) >= 15
    return whole if whole == short or (cut and whole.startswith(short)) else short


def program_name(pid: int) -> str:
    short = run_program(["ps", "-o", COLUMNS[0], "-p", str(pid)]).strip()
    if not short:
        raise Unread("ps gave no name")
    try:
        long = run_program(["ps", "-o", COLUMNS[1], "-p", str(pid)])
    except Unread:
        return short
    return own_name(short, long)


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
        largest = parse_top(run_program(TOP))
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
        swap = parse_swap(run_program(SWAPUSAGE))
        if swap is None:
            raise Unread("sysctl printed nothing this can read")
        reading.swap_used, reading.swap_total = swap
    except Unread as why:
        problems.append("the swap could not be read: %s" % why)
    return reading, problems


def say(message: str) -> None:
    sys.stderr.write("%s: %s\n" % (PROG, message))


def parse(argv):
    parser = Parser(
        prog=PROG, formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Read the Mac once and print one line: the load over 15 minutes and the cores, "
                    "the swap in\nuse and its total, and the largest program by memory, by name "
                    "only. It stops, restarts and\nsends nothing. Exit 0, also past a mark; 1 when "
                    "a figure is unknown; 2 for a wrong argument;\n3 when the log could not be "
                    "written. For a Mac.\nThe two marks have no default: with none given it "
                    "tells nobody.")
    parser.add_argument("--load-mark", metavar="N",
                        help="a second line, TELL SQUIRREL, when the load is over N")
    parser.add_argument("--program-mark", metavar="GB",
                        help="the same when the largest program holds more than GB")
    parser.add_argument("--log", metavar="FILE",
                        help="add the figures to FILE as one tab-separated line, time in UTC")
    parser.add_argument("--json", action="store_true",
                        help="the same facts as fields, on one line")
    parser.add_argument("--dry-run", action="store_true",
                        help="read and print, and add nothing to the log")
    args = parser.parse_args(argv)
    for name in ("load_mark", "program_mark"):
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
    reading, problems = read_mac()
    said = tell(reading, args.load_mark, args.program_mark)
    if args.json:
        print(json.dumps(as_dict(reading, said)))
    else:
        print(line(reading))
        if said:
            print(said)
    for problem in problems:
        say(problem)
    if args.log is not None and args.dry_run:
        say("dry run: nothing was added to %s" % args.log)
    elif args.log is not None and not add_to_log(args.log, reading):
        return EXIT_LOG
    return EXIT_UNKNOWN if problems else EXIT_OK
