"""What fits in what a session is shown of a start hook's output.

Claude Code shows 10,000 characters; of a longer output only the first 2,000 and the name of a file with the rest (tried,
25 December 2026). Sizes here are bytes of UTF-8, never fewer than the characters. Also: names made fit to print, and a line
printed whatever the output's encoding."""
import sys

ROOM = 9500                 # a margin is left for a line printed after the rest is made
LEAST_HANDOVER = 2000       # the lists of mail are shortened until a handover has at least this
FEWER = (None, 20, 8, 3)    # how many messages of each list to show: all, or, when that is too long, the next
LINE = 200


def size(text):
    return len(text.encode("utf-8", "replace"))


def cut_line(line, room=LINE):
    """LINE, or as much of it as goes in ROOM bytes."""
    if size(line) <= room:
        return line
    return line.encode("utf-8", "replace")[:room - 3].decode("utf-8", "ignore") + "..."


def cut(text, room):
    """TEXT, or as many of its lines, from the first, as go in ROOM bytes with a line that says how many are not shown."""
    if size(text) <= room:
        return text
    lines = text.splitlines(keepends=True)
    room -= 80              # for the line that says so
    kept, used = [], 0
    while used + size(lines[len(kept)]) <= room:
        used += size(lines[len(kept)])
        kept.append(lines[len(kept)])
    left = len(lines) - len(kept)
    if room - used > LINE and size(lines[len(kept)]) > LINE:       # a line too long for any room: its beginning
        kept.append(cut_line(lines[len(kept)], room - used) + "\n")
    return "".join(kept) + "[cut here: %d of its %d lines are not shown]\n" % (left, len(lines))


def few(lines, most, more):
    """LINES, or when MOST is given the first MOST of them, each cut, and how many there are besides (MORE: the command
    that lists them)."""
    if most is None:
        return lines
    left = len(lines) - most
    return [cut_line(line) for line in lines[:most]] + (["... and %d more: %s" % (left, more)] if left > 0 else [])


def safe_name(name):
    """NAME with each character that is not printable made a question mark."""
    return "".join(char if char.isprintable() else "?" for char in name)


def put(text):
    """Print TEXT, with a ? for each letter the output's encoding cannot write."""
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "ascii"
        print(text.encode(encoding, "replace").decode(encoding))
