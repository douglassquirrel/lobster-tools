"""Type a printed line as it stands, to see that the shell finds the program and the program
understands the words. For another project's tests only (gardener's Request 89): copy this file, which
needs nothing else, and keep these lines at its top.

    done = type_line(line, str(tmp_path), DryRun())      # typed by /bin/sh with --dry-run added
    type_line(line, str(tmp_path), Parser(my_parse))     # found by the shell, the words to your parser
    type_line(line, str(tmp_path), Harmless())           # typed as it stands: you vouch for it

Nothing runs unless you choose how it is made safe. The line is typed in the folder you give (a new,
empty one), with no variable of the test's, a PATH of the system's folders alone and that folder as
HOME (or `home=`); programs may leave things there, as macOS's python3 leaves a Library. `sudo`, `ssh`, shells and other things that run something else, and any name given
in `never=`, are never run: a Parser looks at their words. A line that cannot be typed safely (two
commands, a pipe, a redirection, `$`, a second line, a place to fill in such as NAME or <file>) is
refused whole. Failed (an AssertionError) says "not found" or "not understood"; any other exit code
is taken as understood. Not understood is argparse's way: exit 2 with "usage:" on standard error;
give `misread=` for a command that says it otherwise.
"""
from __future__ import annotations

import contextlib
import io
import os
import re
import shlex
import subprocess
from collections import namedtuple

PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
NEVER = ("sudo", "ssh", "su", "doas", "sh", "bash", "zsh", "env", "xargs", "nohup", "nice", "time",
         "eval", "exec", "command", "open", "osascript")
SUDO_TAKES_A_VALUE = ("-u", "-g", "-p", "-C", "-h", "-D", "-R", "-T", "-U", "-r", "-t")
PLACE = re.compile(r"[A-Z][A-Z_]{2,}")

Typed = namedtuple("Typed", "code out err")   # code is None where nothing was run


class Refused(Exception):
    """The line was not run: it cannot be typed safely, or nothing was chosen for it."""


class Failed(AssertionError):
    """The line was typed, and the program was not found or did not understand the words."""


class Parser:
    """Run nothing: hand the words after the program to `parse`, which raises where it cannot read
    them (as argparse's parse_args does)."""

    def __init__(self, parse):
        self.parse = parse

    def ask(self, line, words):
        said = io.StringIO()
        try:
            with contextlib.redirect_stderr(said), contextlib.redirect_stdout(said):
                self.parse(words)
        except SystemExit as exit_:
            if exit_.code not in (None, 0):
                raise Failed("not understood: %s\n%s" % (line, said.getvalue())) from None
        except Exception as error:   # noqa: BLE001  (the caller's parser may raise anything)
            raise Failed("not understood: %s\n%r" % (line, error)) from None


class DryRun:
    """Type the line with `flag` added at its end: you vouch that the program then does nothing."""

    def __init__(self, flag="--dry-run"):
        self.flag = flag


class Harmless:
    """Type the line as it stands: you vouch that the program at that path does no harm."""


def usage_error(code, out, err):
    return code == 2 and "usage:" in err.lower()


def split(line, literal=()):
    """The words a shell would read in `line`, or Refused where it is more than one plain command."""
    if "\n" in line or "\r" in line:
        raise Refused("more than one line: %r" % line)
    if "$" in line or "`" in line:
        raise Refused("the shell would run or fill in something ($ or a backquote): %s" % line)
    reader = shlex.shlex(line, posix=True, punctuation_chars=True)
    reader.whitespace_split, reader.commenters = True, ""
    try:
        words = list(reader)
    except ValueError as error:
        raise Refused("cannot be read as a shell reads it (%s): %s" % (error, line)) from None
    if not words:
        raise Refused("an empty line")
    for word in words:
        if word and set(word) <= set("();<>|&") or word.startswith("#"):
            raise Refused("more than one plain command (%s): %s" % (word, line))
        if PLACE.fullmatch(word) and word not in literal:
            raise Refused("a place to fill in (%s); name it in literal= if it is meant as it "
                          "stands: %s" % (word, line))
    return words


def _shell(args, folder, env, timeout, line):
    try:
        return subprocess.run(args, cwd=folder, env=env, check=False, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Failed("did not end in %g s: %s" % (timeout, line)) from None


def find(word, folder, env, timeout, line):
    """Failed unless the shell finds `word` as a program."""
    done = _shell(["/bin/sh", "-c", 'command -v -- "$1"', "sh", word], folder, env, timeout, line)
    if done.returncode == 0:
        if "/" in done.stdout:
            return
        raise Refused("%s is a word of the shell itself, not a program: %s" % (word, line))
    there = os.path.isfile(os.path.join(folder, word)) and "/" in word
    raise Failed("not found: %s\n%s %s" % (line, word,
                                          "is there and may not be run" if there else
                                          "is no program the shell finds"))


def past_sudo(words, line):
    """The words after sudo's own options."""
    while words and words[0].startswith("-"):
        words = words[2 if words[0] in SUDO_TAKES_A_VALUE else 1:]
    if not words:
        raise Failed("not understood: %s\nsudo is given no program" % line)
    return words


def type_line(line, folder, check=None, *, home=None, never=(), literal=(), misread=usage_error,
              timeout=30):
    """Type `line` in `folder`, made safe as `check` says. Returns Typed; raises Refused or Failed."""
    words = split(line, literal)
    if check is None:
        raise Refused("nothing was chosen for this line, so it was not run: %s" % line)
    env = {"PATH": PATH, "HOME": home or folder, "LANG": "en_US.UTF-8"}
    program = words[0]
    if program.startswith("~/"):
        program = os.path.join(env["HOME"], program[2:])
    barred = set(NEVER) | set(never)
    outer = os.path.basename(program) in barred
    if not isinstance(check, Parser):
        inside = [word for word in words if os.path.basename(word) in barred]
        if outer or inside:
            raise Refused("%s is never run: choose a Parser for this line: %s"
                          % ((inside or [program])[0], line))
    find(program, folder, env, timeout, line)
    if isinstance(check, Parser):
        rest = words[1:]
        if os.path.basename(program) == "sudo":
            rest = past_sudo(rest, line)
            find(rest[0], folder, env, timeout, line)
            rest = rest[1:]
        check.ask(line, rest)
        return Typed(None, "", "")
    command = line if isinstance(check, Harmless) else line + " " + shlex.quote(check.flag)
    done = _shell(["/bin/sh", "-c", command], folder, env, timeout, line)
    if done.returncode in (126, 127):
        raise Failed("not found: %s\n%s" % (line, done.stderr))
    if misread(done.returncode, done.stdout, done.stderr):
        raise Failed("not understood: %s\n%s" % (line, done.stderr))
    return Typed(done.returncode, done.stdout, done.stderr)
