"""move-history's pure parts (Request 92 from bernstein; PLAN.md "`move-history`"; "Settled" 101):
reading a diary's or plan's lines, headings and dates, choosing what moves, the line left behind, and
putting the original together again. Nothing here reads or writes a file. session-check uses `notes`
and `holds` to count what was moved. Everything is bytes, split at newlines only, as `wc -l` counts."""
import collections
import datetime
import hashlib
import json
import re

STANDS = "Where things stand"
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")
DAY_MONTH = re.compile(r"\b(\d{1,2}) (%s) (\d{4})\b" % "|".join(MONTHS))
ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
# At the left margin only: Markdown allows one to three spaces, but such a line is in practice
# the wrapped text of a list item that happens to begin with a "#".
HEADING = re.compile(r"(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*\Z")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)\Z")
ITEM = re.compile(r"(\d+)\. ")
RANGE = re.compile(r"(\d+)(?:-(\d+))?\Z")
NOTE = re.compile(r"Moved by move-history on (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ): (\d+) lines? "
                  r"\(\d+ bytes\) to lines (\d+)-(\d+) of (\"(?:[^\"\\]|\\.)*\"), "
                  r"SHA-256 ([0-9a-f]{64})\.")
NUMBERED = ("Settled", "open questions")        # the headings whose items' numbers are cited
LONGEST = 80                                    # of a heading shown in a line

Heading = collections.namedtuple("Heading", "line level text")
Entry = collections.namedtuple("Entry", "start end date heading")
Note = collections.namedtuple("Note", "line when count first last path digest")


class Refused(Exception):
    """Nothing is written: what was asked would lose something, or cannot be told."""


def split(data):
    """DATA's lines, each with its newline; the last may have none. Joined, they are DATA."""
    parts = data.split(b"\n")
    found = [part + b"\n" for part in parts[:-1]]
    return found + [parts[-1]] if parts[-1] else found


def text_of(line):
    return line.decode("utf-8", "replace").rstrip("\r\n")


def outside_blocks(lines):
    """(index, text) of each line that is not in a code block, nor a fence of one."""
    opened = None
    for index, line in enumerate(lines):
        text = text_of(line)
        fence = FENCE.match(text)
        if opened:
            mark = opened[1]
            if fence and fence[1][0] == mark[0] and len(fence[1]) >= len(mark) \
                    and not fence[2].strip():
                opened = None
        elif fence and not (fence[1][0] == "`" and "`" in fence[2]):
            opened = (index, fence[1])
        else:
            yield index, text
    if opened:
        raise Refused("the code block opened on line %d is never closed, so the headings after it "
                      "cannot be told" % (opened[0] + 1))


def headings(lines):
    found = []
    for index, text in outside_blocks(lines):
        match = HEADING.match(text)
        if match:
            found.append(Heading(index, len(match[1]), match[2]))
    return found


def date_in(text):
    """The first date in TEXT, as `10 October 2026` or `2026-10-10`; None when there is none."""
    written = []
    for match in DAY_MONTH.finditer(text):
        written.append((match.start(), int(match[3]), MONTHS.index(match[2]) + 1, int(match[1])))
    for match in ISO.finditer(text):
        written.append((match.start(), int(match[1]), int(match[2]), int(match[3])))
    for _, year, month, day in sorted(written):
        try:
            return datetime.date(year, month, day)
        except ValueError:
            continue
    return None


def end_of(found, heading, total):
    """Where HEADING's section ends: at the next heading of its level or higher."""
    return next((h.line for h in found if h.line > heading.line and h.level <= heading.level), total)


NEITHER = ('no "## Log" heading, and no "## " heading with a date; entries are headings, and a dated '
           "list item is not taken (where one ends, and its year when it gives none, would be "
           "guesses): give the lines to move with move-history plan FILE --lines A-B")
LOG_SAID = ('entries: the "###" headings under "## Log"; the dated "## " headings outside it are not '
            'entries')
DATED_SAID = 'entries: the dated "## " headings (there is no "## Log")'


def logs_in(found):
    return [h for h in found if h.level == 2 and re.match(r"log\b", h.text, re.IGNORECASE)]


def dated_level_two(found):
    """The `## ` headings with a date in them, "Where things stand" never one, with their dates."""
    pairs = [(h, date_in(h.text)) for h in found if h.level == 2 and not h.text.startswith(STANDS)]
    return [(h, date) for h, date in pairs if date]


def layout_line(lines):
    """The line a diary run prints to say which headings are its entries, where that could be
    in doubt (Request 126); None for a diary with `## Log` and nothing else dated at its level."""
    found = headings(lines)
    dated = dated_level_two(found)
    if logs_in(found):
        return LOG_SAID if dated else None
    return DATED_SAID if dated else None


def dated_entries(lines, found):
    """With no `## Log` (the non-code and feeler layout): each dated `## ` heading with all that
    follows it, to the next one or a `# ` heading; one with no date goes with the one before it,
    and all before the first dated one stays."""
    dated = dated_level_two(found)
    if not dated:
        raise Refused(NEITHER)
    first = dated[0][0].line
    end = next((h.line for h in found if h.level == 1 and h.line > first), len(lines))
    dated = [(h, date) for h, date in dated if h.line < end]
    edges = [h.line for h, _ in dated] + [end]
    return [Entry(edges[n], edges[n + 1], date, heading.text)
            for n, (heading, date) in enumerate(dated)]


def entries(lines):
    """The entries under `## Log`, in the file's order: each dated `###` heading with all that
    follows it. One with no date goes with the one before it; those before the first date, with
    the first dated one. With no `## Log`, the dated `## ` headings (`dated_entries`)."""
    found = headings(lines)
    logs = logs_in(found)
    if not logs:
        return dated_entries(lines, found)
    if len(logs) > 1:
        raise Refused('"## Log" is there twice, on lines %d and %d'
                      % (logs[0].line + 1, logs[1].line + 1))
    end = end_of(found, logs[0], len(lines))
    starts = [h for h in found if h.level == 3 and logs[0].line < h.line < end]
    if not starts:
        raise Refused('no "###" entry under "## Log"')
    dated = [(h, date_in(h.text)) for h in starts]
    dated = [(h, date) for h, date in dated if date]
    if not dated:
        raise Refused('no entry under "## Log" has a date in its heading')
    edges = [starts[0].line] + [h.line for h, _ in dated[1:]] + [end]
    return [Entry(edges[n], edges[n + 1], date, heading.text)
            for n, (heading, date) in enumerate(dated)]


LIST_ITEM = re.compile(r"\s*(?:[-*+]|\d+[.)])\s+(.*)")
TIME_OR_DATE = re.compile(r"\b\d{1,2}:\d{2}Z?\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2} (?:%s)"
                          % "|".join(month[:3] for month in MONTHS))
DATED_ITEMS_MIN = 10   # a diary's one entry holding this many dated list items is refused (Request 128)


def dated_items(lines, entry):
    """How many list items in ENTRY start, within their first 30 characters, with a time or a date
    (`15:38`, `22 Dec`, `2026-12-22`); lines in code blocks are not counted."""
    count = 0
    for index, text in outside_blocks(lines):
        if entry.start <= index < entry.end:
            item = LIST_ITEM.match(text)
            if item and TIME_OR_DATE.search(item[1][:30]):
                count += 1
    return count


def before(found, date):
    """How many entries from the top are older than DATE; the newest always stays."""
    count = next((n for n, entry in enumerate(found) if entry.date >= date), len(found))
    return min(count, len(found) - 1)


def all_but(found, lines, most):
    """How many entries from the top go so that those kept come to MOST bytes or fewer; the newest
    is kept whatever its size."""
    count, total = len(found) - 1, size(lines, found[-1])
    while count and total + size(lines, found[count - 1]) <= most:
        count -= 1
        total += size(lines, found[count])
    return count


def size(lines, entry):
    return sum(map(len, lines[entry.start:entry.end]))


def in_order(found, count):
    """Refuse when the dates run backwards among the first COUNT entries and the one after them."""
    if not count:
        return
    for older, newer in zip(found[:count], found[1:count + 1]):
        if newer.date < older.date:
            raise Refused('the dates run backwards: "%s" (line %d) comes before "%s" (line %d), so '
                          "which entries are the newest is a guess; give the lines to move with "
                          "move-history plan FILE --lines A-B"
                          % (short(older.heading), older.start + 1, short(newer.heading),
                             newer.start + 1))


def short(text):
    return text if len(text) <= LONGEST else text[:LONGEST] + "…"


def section(lines, name):
    """(start, end) of the one section whose heading is NAME, or failing that begins with it."""
    found = headings(lines)
    wanted = re.sub(r"\A#{1,6}[ \t]+", "", name).strip()
    named = [h for h in found if h.text == wanted]
    if not named and wanted:
        named = [h for h in found if h.text.startswith(wanted)]
    if not named:
        raise Refused('no heading is or begins "%s"' % wanted)
    if len(named) > 1:
        raise Refused('"%s" is %d headings, on lines %s: give more of it, or --lines A-B'
                      % (wanted, len(named), " and ".join(str(h.line + 1) for h in named)))
    return named[0].line, end_of(found, named[0], len(lines))


def line_range(text, total):
    """`A-B` or `A`, counted from 1 with both ends in it, as (start, end)."""
    match = RANGE.match(text)
    if not match:
        raise Refused('--lines "%s": give A-B, two line numbers' % text)
    first, last = int(match[1]), int(match[2] or match[1])
    if first < 1:
        raise Refused("--lines %s: lines are counted from 1" % text)
    if last < first:
        raise Refused("--lines %s ends before it begins" % text)
    if last > total:
        raise Refused("--lines %s: the file has %d lines" % (text, total))
    return first - 1, last


def ordered(ranges):
    ranges = sorted(ranges)
    for one, two in zip(ranges, ranges[1:]):
        if two[0] < one[1]:
            raise Refused("lines %d-%d and %d-%d overlap" % (one[0] + 1, one[1], two[0] + 1, two[1]))
    return ranges


def protect(lines, ranges):
    """Refuse a range that would move any line of "Where things stand"."""
    found = headings(lines)
    for heading in found:
        if not heading.text.lower().startswith(STANDS.lower()):
            continue
        start, end = heading.line, end_of(found, heading, len(lines))
        if any(a < end and start < b for a, b in ranges):
            raise Refused('"%s" is lines %d-%d, and is never moved' % (STANDS, start + 1, end))


def numbers(lines, ranges):
    """The numbers of the items in RANGES under a heading beginning "Settled" or "Open questions"."""
    found, under, marks = {name: [] for name in NUMBERED}, None, {h.line: h for h in headings(lines)}
    for index, text in outside_blocks(lines):
        if index in marks:
            under = next((n for n in NUMBERED
                          if marks[index].text.lower().startswith(n.lower())), None)
        item = ITEM.match(text)
        if under and item and any(a <= index < b for a, b in ranges):
            found[under].append(int(item[1]))
    return found


def spans(found):
    """1, 2, 3, 8 as "1-3, 8"."""
    runs = []
    for number in sorted(set(found)):
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return ", ".join(str(a) if a == b else "%d-%d" % (a, b) for a, b in runs)


def plural(count, word):
    return "%d %s%s" % (count, word, "" if count == 1 else "s")


def held(names):
    """What was moved, by its headings: one, or how many with the first and the last."""
    if len(names) < 2:
        return "".join('"%s"' % short(name) for name in names)
    return '%d headings, "%s" to "%s"' % (len(names), short(names[0]), short(names[-1]))


def cited(found):
    """The numbers moved, as `"Settled" 1-3; open questions 7`; empty when there are none."""
    said = [("Settled", '"Settled" %s'), ("open questions", "open questions %s")]
    return "; ".join(form % spans(found[name]) for name, form in said if found.get(name))


def note(when, moved, first, path, names, found):
    """The line left in place of MOVED (lines): when, how many, to which lines of PATH, their
    checksum, the headings among them and the numbers ("Settled" 101, question 149)."""
    data = b"".join(moved)
    said = ["Moved by move-history on %s: %s (%d bytes) to lines %d-%d of %s, SHA-256 %s."
            % (when, plural(len(moved), "line"), len(data), first, first + len(moved) - 1,
               json.dumps(path, ensure_ascii=False), hashlib.sha256(data).hexdigest())]
    if names:
        said.append("It held %s." % held(names))
    if cited(found):
        said.append("%s." % cited(found))
    return (" ".join(said) + "\n").encode("utf-8", "surrogateescape")


def notes(lines):
    """Each line move-history left among LINES, read back."""
    found = []
    for index, line in enumerate(lines):
        match = NOTE.match(line.decode("utf-8", "surrogateescape"))
        if not match:
            continue
        try:                                    # a damaged line is not one of ours
            datetime.datetime.strptime(match[1], "%Y-%m-%dT%H:%M:%SZ")
            path = json.loads(match[5])
        except ValueError:
            continue
        found.append(Note(index, match[1], int(match[2]), int(match[3]), int(match[4]), path,
                          match[6]))
    return found


def moved_lines(history, left):
    """The bytes the line LEFT says HISTORY (bytes) holds, or None when it does not hold them. A
    last line moved without a newline may have been given one by a later addition."""
    part = b"".join(split(history)[left.first - 1:left.last])
    for data in (part, part[:-1]):
        if hashlib.sha256(data).hexdigest() == left.digest:
            return data
    return None


def holds(history, left):
    return moved_lines(history, left) is not None


def together(kept, history, written):
    """The original: KEPT with each line of WRITTEN, and the blank one after it, put back as the
    lines of HISTORY it stands for. None when HISTORY does not hold them."""
    lines, whole, at = split(kept), [], 0
    for left in written:
        data = moved_lines(history, left)
        if data is None:
            return None
        whole += lines[at:left.line] + [data]
        at = left.line + 2
    return b"".join(whole + lines[at:])


class Move:
    """RANGES of LINES gone to the end of OLD (the history as it is, empty when new): what is KEPT,
    the new HISTORY, the Notes WRITTEN and the PARTS moved, as (start, end, headings, numbers)."""

    def __init__(self, lines, ranges, old, path, when):
        found = headings(lines)
        kept, at, self.parts, self.written = [], 0, [], []
        history = old + b"\n" if old and not old.endswith(b"\n") else old
        for start, end in ranges:
            names = [h.text for h in found if start <= h.line < end]
            items = numbers(lines, [(start, end)])
            kept += lines[at:start]
            left = note(when, lines[start:end], history.count(b"\n") + 1, path, names, items)
            self.written.append(notes([left])[0]._replace(line=len(kept)))
            kept += [left, b"\n"]
            history += b"".join(lines[start:end])
            self.parts.append((start, end, names, items))
            at = end
        self.kept, self.history = b"".join(kept + lines[at:]), history
