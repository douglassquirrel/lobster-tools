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
