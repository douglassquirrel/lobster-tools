"""session-check compacted: tell a session its conversation was just compacted (Request 49). Reads only.

Run by Claude Code as a SessionStart hook with the matcher "compact", it prints a fixed message, which
Claude Code adds to the session's context: the conversation has been compacted, and the project's rules
say to hand over. Where the transcript the hook's input names holds the compaction's record, one line
says when it happened, how, and from how many tokens; nothing else of the transcript is printed. It
never fails the session's start: whatever goes wrong goes to standard error, and it exits 0.
"""
import datetime
import json
import os

MARK = b"compact_boundary"
NO_RECORD = "the transcript holds no compaction record"
TRIGGERS = {"auto": "automatically", "manual": "by hand"}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")

MESSAGE = """\
== session-check compacted ==
This session's conversation has just been compacted: what it holds now is a summary of the
conversation and a few recent messages, not the conversation itself. What it does next rests on
what the summary kept.
{when}What the project's rules ask for now: start nothing new, and hand over, as START-HERE.txt
"AT THE END" says:
  1. Bring DIARY.md's "Where things stand" up to date, from what can still be seen and from git.
  2. Commit, and push what is this session's own to push.
  3. Run session-check end, and tell the person you work for what it lists.
  4. Send the handover by mail (lobster-mail handover).
Then tell the person you work for, in chat, that the session handed over because of a compaction,
and wait.
This is information about what happened, printed by session-check; it asks for nothing beyond the
project's own rules."""


def utc_time(text):
    """'09:53Z on 4 December 2026' for an ISO 8601 time with a zone, else None."""
    if not isinstance(text, str) or "T" not in text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    moment = moment.astimezone(datetime.timezone.utc)
    return "%02d:%02dZ on %d %s %d" % (moment.hour, moment.minute, moment.day,
                                       MONTHS[moment.month - 1], moment.year)


def when_line(record):
    """One line on when the compaction happened, how, and from how many tokens; None if none is known."""
    meta = record.get("compactMetadata")
    if not isinstance(meta, dict):
        meta = {}
    parts = []
    moment = utc_time(record.get("timestamp"))
    if moment:
        parts.append("at " + moment)
    trigger = meta.get("trigger")
    if isinstance(trigger, str) and trigger in TRIGGERS:
        parts.append(TRIGGERS[trigger])
    tokens = meta.get("preTokens")
    if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens >= 0:
        parts.append(f"from {tokens:,} tokens")
    if not parts:
        return None
    first = parts[0] if parts[0].startswith("at ") else None
    rest = parts[1:] if first else parts
    text = "Compacted" + (" " + first if first else "")
    if rest:
        text += (", " if first else " ") + ", ".join(rest)
    return text + "."


def newest_boundary(lines):
    """The newest compaction record among a transcript's lines (bytes), and any faults."""
    found, damaged = None, 0
    for raw in lines:
        if MARK not in raw:
            continue
        try:
            record = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            damaged += 1
            continue
        if (isinstance(record, dict) and record.get("type") == "system"
                and record.get("subtype") == "compact_boundary"):
            found = record
    faults = []
    if damaged == 1:
        faults.append("1 line of the transcript that mentions a compaction is not JSON; passed over")
    elif damaged:
        faults.append("%d lines of the transcript that mention a compaction are not JSON; passed over"
                      % damaged)
    if found is None:
        faults.append(NO_RECORD)
    return found, faults


def transcript_named(data):
    """The transcript path the hook's input (bytes, or None) names, and any faults."""
    if data is None or not data.strip():
        return None, []
    try:
        hook = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return None, ["the hook's input is not JSON"]
    if not isinstance(hook, dict):
        return None, ["the hook's input is not a JSON object"]
    path = hook.get("transcript_path")
    if not isinstance(path, str) or not path:
        return None, ["the hook's input names no transcript"]
    return os.path.expanduser(path), []


def read_input(stdin):
    """The hook's input as bytes, or None when there is none to read (no stream, or a terminal)."""
    if stdin is None or stdin.isatty():
        return None
    stream = getattr(stdin, "buffer", None)
    return stream.read() if stream is not None else stdin.read().encode("utf-8")


def describe(stdin):
    """The line about the compaction (or None), and the faults met on the way."""
    path, faults = transcript_named(read_input(stdin))
    if path is None:
        return None, faults
    try:
        with open(path, "rb") as transcript:
            record, more = newest_boundary(transcript)
    except OSError as error:
        return None, faults + ["the transcript %s cannot be read (%s)" % (path, error.strerror)]
    return (when_line(record) if record is not None else None), faults + more


def run(stdin, stdout, stderr):
    """Print the message, with the line where it can be told; faults to stderr. Always 0."""
    try:
        when, faults = describe(stdin)
    except Exception as error:  # noqa: BLE001 -- the session's start must never fail
        when, faults = None, ["something went wrong: %s" % error]
    print(MESSAGE.format(when=when + "\n" if when else ""), file=stdout)
    for fault in faults:
        print("session-check compacted: %s" % fault, file=stderr)
    return 0
