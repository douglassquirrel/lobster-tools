"""session-check context: how full a session's context window is, from its transcript (Request 79;
PLAN.md "`session-check context`"; "Settled" 97). Reads only.

lines_from_the_end, newest_reply, stamp, figures_of and percent are bernstein-tools' own reading,
taken over on 15 December 2026 from its `bernstein/context.py` (the conductor's `conduct status`) at
Squirrel's word, so that this claw owns the checker and `conduct` can call it (lobster-tools'
Request 04 asks it to); until it does, the two copies must give the same figures. What is written
here: finding the transcript by its id under ~/.claude/projects, the window setting, the line and
the refusals. Nothing of the transcript is printed but the figures and the time of the reply.
"""
import datetime
import json
import os
import re

from lobstertools import model

BLOCK = 1 << 20     # a transcript can be many megabytes, and the newest reply is near its end

FIGURES = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
WINDOW = 1000000
WINDOW_FROM, WINDOW_TO = 1000, 100000000
NUMBER = re.compile(r"[0-9]+", re.ASCII)


class CannotTell(Exception):
    """Why the figure cannot be told."""


def lines_from_the_end(path, block=BLOCK):
    """The lines of a file as bytes, the last first, reading a block at a time from its end."""
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        at, tail = f.tell(), b""
        while at > 0:
            size = min(block, at)
            at -= size
            f.seek(at)
            lines = (f.read(size) + tail).split(b"\n")
            tail = lines[0]         # perhaps only the end of a line that begins in an earlier block
            yield from reversed(lines[1:])
        yield tail


def newest_reply(path, block=BLOCK):
    """The newest reply in a transcript that is not a sub-agent's, as the line holds it, or None. A line
    that is not JSON is passed over: the app may be half-way through writing the last one."""
    for line in lines_from_the_end(path, block):
        if b"assistant" not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("type") == "assistant" and not row.get("isSidechain"):
            return row
    return None


def stamp(when):
    """A transcript's time as lobster-mail's UTC stamp, to the second, or None when it is not one."""
    if not isinstance(when, str):
        return None
    for form in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return f"{datetime.datetime.strptime(when, form):%Y-%m-%dT%H:%M:%SZ}"
        except ValueError:
            continue
    return None


def figures_of(row):
    """(tokens in use, the time they are true for) from a reply, or None when it is not the shape expected."""
    try:
        usage, when = row["message"]["usage"], row["timestamp"]
        counts = [usage[key] for key in FIGURES]
    except (KeyError, TypeError):
        return None
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in counts) or sum(counts) == 0:
        return None
    made = stamp(when)
    return None if made is None else (sum(counts), made)


def percent(tokens, window):
    """tokens as a whole percentage of window, a half rounded up."""
    return (200 * tokens + window) // (2 * window)


def line(tokens, window, share, as_of):
    return f"Context: {tokens:,} of {window:,} tokens ({share}%), from the reply of {as_of}"


def whole(text, low, high):
    """TEXT as a whole number from LOW to HIGH (ASCII digits only), or None."""
    if not isinstance(text, str) or not NUMBER.fullmatch(text):
        return None
    number = int(text)
    return number if low <= number <= high else None


def window_of(flag, conf):
    """The window: the flag (already a number), else CONTEXT_WINDOW in ~/.lobster-tools.conf, else a
    million. ValueError, saying why, when the setting is not a whole number from 1,000 to 100,000,000."""
    if flag is not None:
        return flag
    if "CONTEXT_WINDOW" not in conf:
        return WINDOW
    number = whole(conf["CONTEXT_WINDOW"], WINDOW_FROM, WINDOW_TO)
    if number is None:
        raise ValueError("CONTEXT_WINDOW in ~/.lobster-tools.conf is %r, not a whole number from "
                         "1,000 to 100,000,000" % conf["CONTEXT_WINDOW"])
    return number


def find(session, home, own):
    """The one transcript with SESSION's id under HOME/.claude/projects. Never the newest of a
    folder: two sessions in one folder would be confused. OWN: it is this session's, found by
    CLAUDE_CODE_SESSION_ID, else one named with --transcript."""
    if not model.SESSION.match(session):
        raise CannotTell("CLAUDE_CODE_SESSION_ID is not of the form this command knows" if own else
                         "the transcript's id is not of the form this command knows (letters, "
                         "digits and hyphens)")
    projects = os.path.join(home, ".claude", "projects")
    try:
        folders = sorted(os.listdir(projects))
    except OSError:
        folders = []
    paths = [os.path.join(projects, folder, session + ".jsonl") for folder in folders]
    found = [path for path in paths if os.path.isfile(path)]
    of = "of this session" if own else "named " + session
    if not found:
        raise CannotTell("no transcript %s was found in %s" % (of, projects))
    if len(found) > 1:
        raise CannotTell("%d transcripts %s were found in %s" % (len(found), of, projects))
    return found[0]


def read(transcript, env, home):
    """(tokens, as_of) of the newest reply of this session's transcript, or of TRANSCRIPT's (an id)."""
    if transcript is None:
        session = env.get("CLAUDE_CODE_SESSION_ID")
        if not session:
            raise CannotTell("CLAUDE_CODE_SESSION_ID is not set, so this session's transcript "
                             "cannot be found (give --transcript ID)")
        path = find(session, home, own=True)
    else:
        path = find(transcript, home, own=False)
    try:
        row = newest_reply(path)
    except OSError as problem:
        raise CannotTell("the transcript could not be read (%s)" % problem.strerror) from None
    if row is None:
        raise CannotTell("the transcript has no reply yet")
    found = figures_of(row)
    if found is None:
        raise CannotTell("the newest reply holds no usage figures this command knows")
    return found
