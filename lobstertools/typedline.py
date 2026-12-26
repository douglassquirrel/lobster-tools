"""Type a printed line as it stands, to see that the shell finds the program and the program
understands the words. For another project's tests only (gardener's Request 89): copy this file, which
needs nothing else, and keep these lines at its top.

    type_line(line, str(tmp_path), Parser(my_parse))              # found by the shell, the words to your parser
    done = type_line(line, str(tmp_path), DryRun(of=(CLAW,)))     # typed by /bin/sh with --dry-run added
    type_line(line, str(tmp_path), Harmless(of=(CLAW,)))          # typed as it stands: you vouch for it

Nothing runs unless you choose how it is made safe, and DryRun and Harmless run only a program that
lies at, or under, a path you name in `of=`. A DryRun line with `--` in it is refused: the flag would
be a plain word after it, as it is to a program that hands all its words on (choose a Parser). The
line is typed in the folder you give (a new, empty one), with no variable of the test's, a PATH of the
system's folders alone and that folder as HOME (or `home=`); programs may leave things there, as
macOS's python3 leaves a Library. `sudo`, `ssh`, shells and other things that run something else, and
any name given in `never=`, are never run: a Parser looks at their words. A line that cannot be typed
safely (two commands, a pipe, a redirection, `$`, a second line, a word such as NAME or <file> to fill
in) is refused whole. Failed (an AssertionError) says "not found", "not understood" (argparse's exit 2
with "usage:") or "crashed" (a traceback). Exit 2 without "usage:" is Refused, since it cannot be told:
give `misread=` for what your command means. Any other exit code is taken as understood.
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
    """The line was not run: it cannot be typed safely, or nothing was chosen or vouched for. Or, after a
    run, it cannot be told whether the words were understood."""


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


class Harmless:
    """Type the line as it stands: you vouch that a program at, or under, a path in `of` does no harm."""

    def __init__(self, of=()):
        # one path given without its comma is one path, not a tuple of its letters, the first of them "/"
        paths = (of,) if isinstance(of, (str, os.PathLike)) else of
        self.of = tuple(os.fspath(path) for path in paths)


class DryRun(Harmless):
    """Type the line with `flag` added at its end: you vouch that such a program then does nothing."""

    def __init__(self, of=(), flag="--dry-run"):
        super().__init__(of)
        self.flag = flag


def vouched_for(path, of, folder):
    """Whether the program's path, as typed from `folder`, is one in `of` or lies under one."""
    for root in of:
        if not os.path.isabs(root) or not os.path.normpath(root).strip("/"):
            raise Refused("of= must name a whole path of your command's own, not %r" % root)
    full = os.path.normpath(os.path.join(folder, path))
    return any(full == root or full.startswith(root + "/") for root in map(os.path.normpath, of))


def judge(done, misread, line):
    """Failed or Refused unless the run shows that the program was found and understood the words."""
    if done.returncode in (126, 127):
        raise Failed("not found: %s\n%s" % (line, done.stderr))
    if done.returncode and "Traceback (most recent call last)" in done.stderr:
        raise Failed("crashed: %s\n%s" % (line, done.stderr))
    if misread is not None:
        if misread(done.returncode, done.stdout, done.stderr):
            raise Failed("not understood: %s\n%s" % (line, done.stderr))
    elif done.returncode == 2:
        if "usage:" in done.stderr.lower():
            raise Failed("not understood: %s\n%s" % (line, done.stderr))
        raise Refused("exit 2 with no usage line, so it cannot be told whether it was understood: "
                      "say with misread= what your command means by it: %s\n%s" % (line, done.stderr))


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
    """The path of the program the shell finds for `word`; Failed where it finds none."""
    done = _shell(["/bin/sh", "-c", 'command -v -- "$1"', "sh", word], folder, env, timeout, line)
    if done.returncode == 0:
        if "/" in done.stdout:
            return done.stdout.rstrip("\n")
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


def type_line(line, folder, check=None, *, home=None, never=(), literal=(), misread=None,
              timeout=30):
    """Type `line` in `folder`, made safe as `check` says. Returns Typed; raises Refused or Failed."""
    words = split(line, literal)
    if check is None:
        raise Refused("nothing was chosen for this line, so it was not run: %s" % line)
    env = {"PATH": PATH, "HOME": home or folder, "LANG": "en_US.UTF-8"}
    program = words[0]
    if program.startswith("~/"):
        program = os.path.join(env["HOME"], program[2:])
    if not isinstance(check, Parser):
        check_may_run(words, program, check, never, line)
    found = find(program, folder, env, timeout, line)
    if isinstance(check, Parser):
        rest = words[1:]
        if os.path.basename(program) == "sudo":
            rest = past_sudo(rest, line)
            find(rest[0], folder, env, timeout, line)
            rest = rest[1:]
        check.ask(line, rest)
        return Typed(None, "", "")
    if not vouched_for(found, check.of, folder):
        raise Refused("%s was not vouched for, so it was not run: give of=(your command's path), or "
                      "choose a Parser: %s" % (found, line))
    command = line + " " + shlex.quote(check.flag) if isinstance(check, DryRun) else line
    done = _shell(["/bin/sh", "-c", command], folder, env, timeout, line)
    judge(done, misread, line)
    return Typed(done.returncode, done.stdout, done.stderr)


def check_may_run(words, program, check, never, line):
    """Refused where the line names something that is never run, or a DryRun's flag could be only a word.
    The whole list counts for the program and for what follows `--`; `sudo` and `ssh` count anywhere."""
    barred = set(NEVER) | set(never)
    after = words[words.index("--") + 1:] if "--" in words else []
    named = [word for word in [program] + after if os.path.basename(word) in barred]
    named += [word for word in words[1:] if os.path.basename(word) in ("sudo", "ssh")]
    if named:
        raise Refused("%s is never run: choose a Parser for this line: %s" % (named[0], line))
    if isinstance(check, DryRun) and "--" in words:
        raise Refused("after -- a flag is only a word, so a dry run cannot be had: choose a Parser "
                      "for this line: %s" % line)
