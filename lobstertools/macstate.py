"""Read the Mac once: the 15-minute load and cores, the swap in use, the largest program.

Memory is `top`'s MEM, macOS's physical footprint, which takes in the compressed part; its
CMPRS column is not used, since for a virtual machine it can exceed the footprint.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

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


def tell(reading: Reading, load_mark: float | None, program_mark: float | None) -> str | None:
    clauses = [load_clause(reading, load_mark), program_clause(reading, program_mark)]
    passed = [clause for clause in clauses if clause is not None]
    if not passed:
        return None
    return "TELL SQUIRREL: the Mac's load is past a mark: " + "; ".join(passed) + "."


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
