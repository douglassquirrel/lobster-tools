"""session-check: the facts a session checks at its start and its end (Request 16).

It reads the project's folder, its lobster.conf and the mailbox's sent/ copies, and runs git only
through run_git, with reading verbs only (PLAN.md "Settled" 43; `stash` only as `stash list`,
"Settled" 46). It writes one thing: at the start, claws.py records in the project's own claws-seen/
a copy of each claw's FOR-USERS.md as it was shown ("Settled" 92). Nothing else, anywhere.
At the end, in a tools project, it lists code committed before its tests (order.py; "Settled" 93).
At both, it measures files in git, the history, CLAUDE.md, LOBSTER-RULES.md and the Claude Code memory
against limits (sizes.py; "Settled" 98, 99).
"""
import argparse
import functools
import json
import os
import re
import subprocess
import sys
from collections import namedtuple

from lobstertools import (
    claws,
    compacted,
    config,
    context,
    disk,
    history,
    mail,
    message,
    model,
    order,
    passes,
    sizes,
)
from lobstertools.cleancopy import LOCAL

Finding = namedtuple("Finding", "kind text")     # kind: first, problem, cannot, notice, fact

EXIT_OK, EXIT_TELL, EXIT_USAGE, EXIT_CANNOT = 0, 1, 2, 3

DIARY_IN_BODY = re.compile(r"DIARY\.md\W*(?:\w+\W+){0,6}?(\d[\d,]*)\s+lines\b")


def handover_diary_lines(headers, body):
    """The diary's length the last handover gave: its Diary-Lines header, failing that the first
    "N lines" within a few words after "DIARY.md" in its body, failing that None."""
    value = (headers or {}).get("Diary-Lines", "")
    if value.isdigit():
        return int(value)
    match = DIARY_IN_BODY.search(body.decode("utf-8", "replace"))
    return int(match.group(1).replace(",", "")) if match else None


def folder_list(value):
    """FOLDERS as bernstein-tools writes it (Request 21, "Settled" 55): folders separated by colons,
    each part trimmed and an empty one passed over; a line with no colon is one path, spaces and
    all."""
    value = (value or "").strip()
    if ":" not in value:
        return [value] if value else []
    return [part.strip() for part in value.split(":") if part.strip()]


def expected_folders(conf, session, home, mail_root):
    """(what, path) for each folder this session should be able to reach."""
    folders = folder_list(conf.get("FOLDERS"))
    if session == "mac":
        found = [("FOLDERS %s" % path, path) for path in folders]
        return found + ([("the mail root", mail_root)] if mail_root else [])
    mnt = os.path.join(home, "mnt")
    found = [("SISTER %s" % name, os.path.join(mnt, name))
             for name in (conf.get("SISTER") or "").split()]
    found += [("CLAWS %s" % name, os.path.join(mnt, name))
              for name in (conf.get("CLAWS") or "").split()]
    for path in folders:
        name = os.path.basename(os.path.normpath(path))
        found.append(("FOLDERS %s" % name, os.path.join(mnt, name)))
    return found + [("the mail folder", os.path.join(mnt, "mail")),
                    ("lobster-tools", os.path.join(mnt, "lobster-tools"))]


# Fields before the path in each kind of porcelain v2 entry ("Things checked" 10).
FIELDS_BEFORE_PATH = {"1": 8, "2": 9, "u": 10, "?": 1}


def parse_status(data):
    """`git status --porcelain=v2 --branch -z`: the branch, its upstream, how far ahead, whether
    the upstream's ref is gone, and every changed or untracked path (ignored ones left out)."""
    status = {"head": None, "upstream": None, "ahead": None, "gone": False, "paths": []}
    items = data.split(b"\0")
    skip = False
    for raw in items:
        if skip or not raw:
            skip = False
            continue
        item = raw.decode("utf-8", "replace")
        if item.startswith("# branch.head "):
            status["head"] = item[len("# branch.head "):]
        elif item.startswith("# branch.upstream "):
            status["upstream"] = item[len("# branch.upstream "):]
        elif item.startswith("# branch.ab "):
            status["ahead"] = int(item.split()[2].lstrip("+"))
        elif item[0] in FIELDS_BEFORE_PATH:
            status["paths"].append(item.split(" ", FIELDS_BEFORE_PATH[item[0]])[-1])
            skip = item[0] == "2"        # a rename's old path follows as its own item
    status["gone"] = status["upstream"] is not None and status["ahead"] is None
    return status


def parse_stashes(data):
    """`git stash list --format=%gd%x00%ci%x00%gs`: (name, when made, git's words) for each
    stash, newest first, as git lists them."""
    found = []
    for line in data.decode("utf-8", "replace").splitlines():
        if line.strip():
            name, when, words = (line.split("\0", 2) + ["", ""])[:3]
            found.append((name, when, words))
    return found


def size_text(count):
    if count < 1000:
        return "%d bytes" % count
    for unit, scale in (("kB", 1e3), ("MB", 1e6), ("GB", 1e9)):
        if count < scale * 1000 or unit == "GB":
            return "%.1f %s" % (count / scale, unit)


def fact(text):
    return Finding("fact", text)


def problem(text, first=False):
    return Finding("first" if first else "problem", text)


def cannot(text):
    return Finding("cannot", text)


def notice(text):
    """Something to tell that never changes the exit code (the order of tests and code)."""
    return Finding("notice", text)


def report(findings):
    """The lines to print, everything to tell first (a shorter diary first of all, notices last),
    and the exit code: 3 when something cannot be told, else 1 when something is to be told (a
    notice apart), else 0."""
    first = [f.text for f in findings if f.kind == "first"]
    tell = first + [f.text for f in findings if f.kind in ("problem", "cannot")]
    shown = tell + [f.text for f in findings if f.kind == "notice"]
    facts = [f.text for f in findings if f.kind == "fact"]
    if shown:
        lines = ["-- To tell the person you work for (%d):" % len(shown)] + shown
    else:
        lines = ["-- Nothing to tell."]
    lines += ["-- Facts:"] + facts
    if any(f.kind == "cannot" for f in findings):
        return lines, EXIT_CANNOT
    return lines, EXIT_TELL if tell else EXIT_OK



# Running git: reading verbs only, never a lock, never a prompt ("Settled" 43).

GIT_READING = ("status", "remote", "log", "check-ignore", "stash list", "ls-files", "rev-list",
               "count-objects", "cat-file")
GIT_TIMEOUT = 60
STASH_FORMAT = "--format=%gd%x00%ci%x00%gs"     # its name, when it was made, git's words
STASH_AT_THE_END = ": put it back before the handover, or tell the person it is being left and why"
BATCH_CHECK = "--batch-check=%(objectname) %(objecttype) %(objectsize)"
BIG_RULE = '(LOBSTER-RULES.md, "Logs and big files stay out of git")'
KEEP_SMALL = '(LOBSTER-RULES.md, "Keep your context small")'
NOTE_LINES = 2                  # the line move-history leaves, and the blank one after it


def reading(args):
    """Whether ARGS begin with one of the reading verbs (`stash` only as `stash list`; `cat-file`
    only with `--batch-all-objects` and `--batch-check`, which give sizes, never contents)."""
    if list(args[:1]) == ["cat-file"]:
        rest = list(args[1:])
        return bool(rest) and all(a == "--batch-all-objects" or a.startswith("--batch-check")
                                  for a in rest)
    return any(list(args[:len(verb.split())]) == verb.split() for verb in GIT_READING)


class NoGit(Exception):
    pass


class GitSilent(Exception):
    pass


def run_git(repo, args):
    """(exit code, stdout bytes, first line of stderr) of `git -C REPO ARGS`."""
    if not reading(args):
        raise ValueError("session-check runs only reading git verbs, not %r" % (args[:2],))
    env = {name: value for name, value in os.environ.items() if name not in LOCAL}     # REPO, whatever the caller's hook says
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    try:
        done = subprocess.run(["git", "-C", repo] + list(args), check=False,
                              stdin=subprocess.DEVNULL, capture_output=True, env=env,
                              timeout=GIT_TIMEOUT)
    except FileNotFoundError:
        raise NoGit()
    except subprocess.TimeoutExpired:
        raise GitSilent()
    error = done.stderr.decode("utf-8", "replace").strip().splitlines()
    return done.returncode, done.stdout, error[0] if error else ""


def plural(count, word):
    return "%d %s%s" % (count, word, "" if count == 1 else "s")


class Check:
    """One run: the project, its settings and what has been found so far."""

    def __init__(self, args):
        self.args, self.project = args, os.path.abspath(args.project or os.getcwd())
        self.home = os.path.expanduser("~")
        self.findings, self.git_missing, self.root_problem = [], False, None
        self.name = os.path.basename(self.project)
        self.limits = dict(sizes.DEFAULTS)
        self.sizes = {"limits": self.limits, "repositories": [], "claude_md": None,
                      "lobster_rules_md": None, "memory": None, "plan_md": None,
                      "diary_md": None, "readme_md": [], "answered_questions_md": None,
                      "open_questions_md": None}

    def part(self, what, do, default=None):
        """One part of the report: whatever goes wrong in it is told, and the others go on."""
        try:
            return do()
        except Exception as wrong:       # noqa: BLE001  (a traceback would lose the whole report)
            self.add(problem("cannot look at %s: %s: %s" % (what, type(wrong).__name__, wrong)))
            return default

    def add(self, finding):
        self.findings.append(finding)

    def git(self, repo, args):
        """run_git, or None when git is missing (said once)."""
        if self.git_missing:
            return None
        try:
            return run_git(repo, args)
        except NoGit:
            self.git_missing = True
            self.add(cannot("git was not found on PATH, so nothing about commits can be told"))
            return None

    # lobster.conf

    def settings(self):
        path = os.path.join(self.project, "lobster.conf")
        if not os.path.isfile(path):
            self.add(cannot("no lobster.conf in %s, so the folders this session should reach "
                            "cannot be told" % self.project))
            return {}
        try:
            with open(path, encoding="utf-8") as handle:
                return config.parse_conf(handle.read(), self.home)
        except (OSError, UnicodeDecodeError, config.ConfigError) as problem_:
            self.add(cannot("lobster.conf could not be read (%s), so the folders this session "
                            "should reach cannot be told" % problem_))
            return {}

    # git

    def repositories(self):
        """The project folder, then each folder directly in it that is a git repository."""
        found = [(self.project, self.name)]
        for entry in sorted(os.listdir(self.project)):
            path = os.path.join(self.project, entry)
            if (not entry.startswith(".") and entry != "_to_delete" and os.path.isdir(path)
                    and os.path.exists(os.path.join(path, ".git"))):
                found.append((path, "%s/%s" % (self.name, entry)))
        return found

    def git_facts(self, repo, label, diary=False):
        if not os.path.exists(os.path.join(repo, ".git")):
            self.add(cannot("git, %s: not a git repository, so nothing about its commits can be "
                            "told" % label))
            return
        try:
            answer = self.git(repo, ["status", "--porcelain=v2", "--branch", "-z"])
        except GitSilent:
            self.add(cannot("git, %s: git status gave no answer in %s seconds, so nothing about "
                            "its commits can be told" % (label, GIT_TIMEOUT)))
            return
        if answer is None:
            return
        code, out, error = answer
        if code != 0:
            self.add(cannot("git, %s: git status failed: %s" % (label, error)))
            return
        status = parse_status(out)
        paths = status["paths"]
        if paths:
            self.add(problem("git, %s: %s uncommitted" % (label, plural(len(paths), "file"))))
        else:
            self.add(fact("git, %s: nothing uncommitted" % label))
        self.push_facts(repo, label, status)
        self.stash_facts(repo, label)
        self.git_sizes(repo, label, status)
        if diary and self.args.when == "end" and "DIARY.md" in paths:
            self.add(problem("DIARY.md has changes not committed: commit it before the handover"))

    def push_facts(self, repo, label, status):
        if status["gone"]:
            self.add(problem("git, %s: its upstream %s is gone (deleted on the remote, or never "
                             "fetched), so what is not pushed cannot be counted"
                             % (label, status["upstream"])))
        elif status["upstream"] is None:
            answer = self.git(repo, ["remote"])
            if answer is not None and answer[0] == 0 and not answer[1].strip():
                self.add(fact("git, %s: no remote (local only)" % label))
            else:
                self.add(problem("git, %s: branch %s has a remote but no upstream, so what is not "
                                 "pushed cannot be counted" % (label, status["head"])))
        elif status["ahead"] == 0:
            self.add(fact("git, %s: level with %s (as last fetched)" % (label, status["upstream"])))
        else:
            self.add(problem("git, %s: %s not pushed to %s" % (
                label, plural(status["ahead"], "commit"), status["upstream"])))
            if self.args.when == "end":
                answer = self.git(repo, ["log", "--oneline", "@{u}..HEAD"])
                if answer is not None and answer[0] == 0:
                    for text in answer[1].decode("utf-8", "replace").splitlines():
                        self.add(problem("  not pushed: " + text))

    def suite_facts(self, me, repos):
        """At the end: a commit pushed after the last one the whole suite is known to have passed at (job turn --suite,
        Request 125). Nothing for a project that never had such a pass, or of a repository that lacks the commit."""
        try:
            line = passes.last(me)
        except (OSError, ValueError) as error:
            self.add(cannot("the suite: what is kept of its last pass cannot be read (%s), so whether what is pushed passed "
                            "its whole suite cannot be told" % error))
            return
        warned = set()      # a worktree and its repository push the same commit
        for repo, label in repos if line else ():
            if not os.path.exists(os.path.join(repo, ".git")):
                continue
            later = self.git(repo, ["rev-list", "--count", line["commit"] + "..@{u}"])
            if later is None or later[0] != 0 or later[1].strip() in (b"", b"0"):
                continue
            short = self.git(repo, ["rev-list", "-1", "--abbrev-commit", "@{u}"])
            if short is None or short[0] != 0:
                continue
            pushed = short[1].decode("utf-8", "replace").strip()
            if pushed not in warned:
                warned.add(pushed)
                self.add(problem("git, %s: %s is pushed, and no whole suite is known to have passed at it" % (label, pushed)))

    def stash_facts(self, repo, label):
        try:
            answer = self.git(repo, ["stash", "list", STASH_FORMAT])
        except GitSilent:
            self.add(cannot("git, %s: git stash list gave no answer in %s seconds, so whether it "
                            "has a stash cannot be told" % (label, GIT_TIMEOUT)))
            return
        if answer is None:
            return
        if answer[0] != 0:
            self.add(cannot("git, %s: git stash list failed: %s" % (label, answer[2])))
            return
        stashes = parse_stashes(answer[1])
        advice = STASH_AT_THE_END if self.args.when == "end" else ""
        for name, when, words in stashes:
            self.add(problem("git, %s: %s: %s (made %s)%s" % (label, name, words, when, advice)))
        if not stashes:
            self.add(fact("git, %s: no stash" % label))

    # folders

    def folders(self, conf, mail_root):
        conf = dict(conf)
        conf["FOLDERS"] = ":".join(self.expand(p) for p in folder_list(conf.get("FOLDERS")))
        for what, path in expected_folders(conf, self.args.session, self.home, mail_root):
            if os.path.isdir(path):
                self.add(fact("folder reachable: %s (%s)" % (what, path)))
            else:
                self.add(problem("folder missing: %s, expected at %s" % (what, path)))

    def expand(self, path):
        return self.home + path[1:] if path == "~" or path.startswith("~/") else path

    # leftovers

    def pycache(self, repos):
        found = []
        for here, dirs, _ in os.walk(self.project):
            if "__pycache__" in dirs:
                found.append(os.path.join(here, "__pycache__"))
            dirs[:] = [d for d in dirs if d not in (".git", ".venv", "__pycache__")
                       and not (here == self.project and d == "_to_delete")]
        if not found:
            self.add(fact("__pycache__: none"))
            return
        loose, ignored = [], 0
        for path in sorted(found):
            repo = max((r for r, _ in repos if path.startswith(r + os.sep)), key=len)
            try:
                answer = self.git(repo, ["check-ignore", "-q", os.path.relpath(path, repo)])
            except GitSilent:
                answer = None
            if answer is None:
                self.add(fact("__pycache__: %s (whether git ignores them cannot be told)"
                              % plural(len(found), "folder")))
                return
            if answer[0] == 0:
                ignored += 1
            else:
                loose.append(os.path.relpath(path, self.project))
        if loose:
            self.add(problem("__pycache__: %s not ignored by git: %s (removing %s needs the "
                             "person's OK)" % (plural(len(loose), "folder"), ", ".join(loose),
                                               "it" if len(loose) == 1 else "them")))
        if ignored:
            self.add(fact("__pycache__: %s ignored by git" % plural(ignored, "folder")))

    def locks(self):
        if not os.path.isfile(os.path.join(self.project, "backlog", "config.yml")):
            return
        folder = os.path.join(self.project, "backlog", ".locks")
        inside = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
        if inside:
            self.add(problem("backlog/.locks/ is not empty: %s (removing %s needs the person's "
                             "OK)" % (", ".join(inside), "it" if len(inside) == 1 else "them")))
        else:
            self.add(fact("backlog/.locks/: empty"))

    def to_delete(self):
        folder = os.path.join(self.project, "_to_delete")
        names = sorted(n for n in os.listdir(folder)) if os.path.isdir(folder) else []
        if not names:
            self.add(fact("_to_delete/: none"))
            return
        size = 0
        for name in names:
            path = os.path.join(folder, name)
            size += os.lstat(path).st_size if not os.path.isdir(path) else 0
            for here, _, files in os.walk(path):
                size += sum(os.lstat(os.path.join(here, f)).st_size for f in files)
        last = max(names, key=lambda n: os.lstat(os.path.join(folder, n)).st_ctime)
        self.add(fact("_to_delete/: %s, %s; put there last: %s"
                      % (plural(len(names), "thing"), size_text(size), last)))

    # the diary

    def diary(self, me, mail_root):
        path = os.path.join(self.project, "DIARY.md")
        lines = None
        if os.path.isfile(path):
            with open(path, "rb") as handle:
                lines = handle.read().count(b"\n")
        try:
            if mail_root is None:
                raise mail.Failure(mail.EXIT_USAGE, self.root_problem)
            given = last_handover_lines(mail_root, me)
        except mail.Failure as failure:
            if lines is None:
                self.add(cannot("DIARY.md is not there, and whether there was one cannot be told, since the "
                                "mailbox %s could not be read: %s" % (me, failure)))
            else:
                self.add(cannot("the mailbox %s could not be read, so the diary cannot be compared "
                                "with the last handover: %s" % (me, failure)))
            return lines
        if lines is None and given:
            self.add(problem("DIARY.md is not there; the last handover gave %d lines. Tell the person before "
                             "writing a new one." % given, first=True))
        elif lines is None:
            self.add(fact("DIARY.md: none in the project folder"))
        elif given is False:
            self.add(fact("DIARY.md: %d lines; no handover found to compare with" % lines))
        elif given is None:
            self.add(fact("DIARY.md: %d lines; the last handover gave no length" % lines))
        elif lines < given:
            self.shorter(path, lines, given, last_handover(mail_root, me).headers["Date"])
        else:
            self.add(fact("DIARY.md: %d lines; the last handover gave %d" % (lines, given)))
        return lines

    def shorter(self, path, lines, given, when):
        """A diary shorter than the last handover said: a fact when the lines move-history says it
        moved since then make up the difference and its history files still hold them ("Settled"
        101), else to be told before anything."""
        with open(path, "rb") as handle:
            left = [note for note in history.notes(history.split(handle.read()))
                    if message.parse_date(note.when) > message.parse_date(when)]
        moved = sum(note.count for note in left)
        where = ", ".join(dict.fromkeys(note.path for note in left))
        lost = [note for note in left if not self.still_held(note)]
        if left and not lost and lines - NOTE_LINES * len(left) + moved >= given:
            self.add(fact("DIARY.md: %d lines; the last handover gave %d; move-history moved %d since "
                          "then to %s, and they are all there" % (lines, given, moved, where)))
            return
        more = ""
        if lost:
            more = (", and %s no longer holds the %d lines move-history moved there"
                    % (lost[0].path, lost[0].count))
        elif left:
            more = ", even with the %d move-history moved since then to %s" % (moved, where)
        self.add(problem("DIARY.md is shorter than the last handover said: %d lines now, %d then%s. "
                         "Tell the person before writing anything in it."
                         % (lines, given, more), first=True))

    def still_held(self, note):
        """Whether the history file NOTE names, inside the project, holds the lines it says."""
        path = os.path.realpath(os.path.join(self.project, note.path))
        if not path.startswith(os.path.realpath(self.project) + os.sep) or not os.path.isfile(path):
            return False
        with open(path, "rb") as handle:
            return history.holds(handle.read(), note)

    # sizes (Requests 86 and 82; "Settled" 98, 99)

    def sized_git(self, repo, label, args):
        """The output of a reading git call for the sizes, or None, said, when it fails."""
        try:
            answer = self.git(repo, args)
        except GitSilent:
            self.add(cannot("git, %s: the sizes in git gave no answer in %s seconds"
                            % (label, GIT_TIMEOUT)))
            return None
        if answer is None:
            return None
        code, out, error = answer
        if code != 0:
            self.add(cannot("git, %s: the sizes in git could not be read: %s" % (label, error)))
            return None
        return out

    def git_sizes(self, repo, label, status):
        """Files in git, or about to be, over GIT_FILE_WARN; blobs in the history over GIT_BLOB_WARN
        or GitHub's 100 MB; the history's size. One listing of the objects in the common case: the
        index and the history are listed only when some blob is over the smaller limit."""
        file_warn, blob_warn = self.limits["GIT_FILE_WARN"], self.limits["GIT_BLOB_WARN"]
        figures = {"name": label, "history_bytes": 0, "files_over": [], "blobs_over": []}
        self.sizes["repositories"].append(figures)
        listing = self.sized_git(repo, label, ["cat-file", "--batch-all-objects", BATCH_CHECK])
        if listing is None:
            return
        blobs, files, big = sizes.parse_objects(listing), {}, []
        if any(size > min(file_warn, blob_warn) for size in blobs.values()):
            index = self.sized_git(repo, label, ["ls-files", "-s", "-z"])
            history = self.sized_git(repo, label, ["rev-list", "--objects", "--all"])
            if index is None or history is None:
                return
            for path, oid in sizes.parse_index(index).items():
                if blobs.get(oid, 0) > file_warn:
                    files[path] = blobs[oid]
            big = sizes.history_blobs(blobs, sizes.parse_paths(history), blob_warn)
        for path in status["paths"]:
            size = sizes.file_size(os.path.join(repo, path))
            if size is not None and size > file_warn:
                files[path] = max(size, files.get(path, 0))
        for path in sorted(files):
            figures["files_over"].append({"path": path, "bytes": files[path]})
            self.add(problem("git, %s: %s is %s, over %s: keep big files out of git %s"
                             % (label, path, size_text(files[path]), size_text(file_warn),
                                BIG_RULE)))
        for blob in big:
            commit = self.first_commit(repo, blob.oid)
            figures["blobs_over"].append({"path": blob.path, "bytes": blob.size,
                                          "versions": blob.versions, "commit": commit})
            said = "%s is %s%s (%s in the history)" % (
                blob.path, size_text(blob.size), " in commit %s" % commit if commit else "",
                plural(blob.versions, "version"))
            if blob.size > sizes.GITHUB_REFUSES:
                self.add(problem("git, %s: GitHub will refuse a push of this history: %s"
                                 % (label, said)))
            else:
                self.add(problem("git, %s: %s, over %s, where GitHub warns"
                                 % (label, said, size_text(blob_warn))))
        if os.path.isfile(os.path.join(repo, ".git")):       # a worktree: nothing of the history is under it
            self.add(fact("git, %s: a worktree, its history counted in the repository it belongs to" % label))
            return
        history = sizes.history_bytes(os.path.join(repo, ".git"))
        figures["history_bytes"] = history
        limit = self.limits["GIT_HISTORY_WARN"]
        if history > limit:
            self.add(problem("git, %s: the history is %s, over %s: look for big files in it "
                             "before the next push" % (label, size_text(history),
                                                       size_text(limit))))
        self.add(fact("git, %s: history %s (packed and loose)" % (label, size_text(history))))

    def first_commit(self, repo, blob):
        """The oldest commit that holds BLOB, short, or None when git does not say."""
        try:
            answer = self.git(repo, ["log", "--all", "--reverse", "--format=%h",
                                     "--find-object=" + blob])
        except GitSilent:
            return None
        if answer is None or answer[0] != 0:
            return None
        lines = answer[1].decode("utf-8", "replace").split()
        return lines[0] if lines else None

    def document_sizes(self):
        """The project's own PLAN.md, where there is one, and DIARY.md (Request 91)."""
        for name, key, setting, oldest in (
                ("PLAN.md", "plan_md", "PLAN_MD_WARN", "finished sections"),
                ("DIARY.md", "diary_md", "DIARY_MD_WARN", "oldest entries")):
            size, limit = sizes.file_size(os.path.join(self.project, name)), self.limits[setting]
            if size is None:
                continue
            self.sizes[key] = {"bytes": size}
            if size > limit:
                self.add(problem("%s is %s bytes, over %s: move its %s to a file in old/ with "
                                 "move-history before you hand over (LOBSTER-RULES.md, \"Keep your "
                                 "context small\")" % (name, sizes.thousands(size),
                                                      sizes.thousands(limit), oldest)))
            self.add(fact("%s: %s bytes" % (name, sizes.thousands(size))))
        self.reference_sizes()

    def reference_sizes(self):
        """README.md (the project folder's, then each checkout's directly in it) and the project's
        answered-questions.md and open-questions.md (Request 103), over their limits."""
        limit = self.limits["README_MD_WARN"]
        for repo, label in self.repositories():
            name = "README.md" if repo == self.project else "%s/README.md" % os.path.basename(repo)
            size = sizes.file_size(os.path.join(repo, "README.md"))
            if size is None:
                continue
            self.sizes["readme_md"].append({"path": name, "bytes": size})
            if size > limit:
                self.add(problem("%s is %s bytes, over %s: split it, or move parts out to other "
                                 "files, before you hand over (it is a reference, not a log, so "
                                 "move-history is not for it; %s)"
                                 % (name, sizes.thousands(size), sizes.thousands(limit),
                                    KEEP_SMALL)))
            self.add(fact("%s: %s bytes" % (name, sizes.thousands(size))))
        for name, key, setting in (("answered-questions.md", "answered_questions_md",
                                    "ANSWERED_QUESTIONS_MD_WARN"),
                                   ("open-questions.md", "open_questions_md",
                                    "OPEN_QUESTIONS_MD_WARN")):
            size, limit = sizes.file_size(os.path.join(self.project, name)), self.limits[setting]
            if size is None:
                continue
            self.sizes[key] = {"bytes": size}
            if size > limit:
                self.add(problem("%s is %s bytes, over %s: move its oldest questions to a file in "
                                 "old/ with move-history before you hand over %s"
                                 % (name, sizes.thousands(size), sizes.thousands(limit),
                                    KEEP_SMALL)))
            self.add(fact("%s: %s bytes" % (name, sizes.thousands(size))))

    def context_sizes(self):
        """CLAUDE.md with what it names, LOBSTER-RULES.md on its own, the Claude Code memory."""
        limit = self.limits["CLAUDE_MD_WARN"]
        size = sizes.claude_md(self.project, self.home)
        if size is None:
            self.add(fact("CLAUDE.md: none"))
        else:
            self.sizes["claude_md"] = {"bytes": size}
            if size > limit:
                self.add(problem("CLAUDE.md is %s bytes with what it names, over %s: move history "
                                 "out of it before you hand over"
                                 % (sizes.thousands(size), sizes.thousands(limit))))
            self.add(fact("CLAUDE.md: %s bytes with what it names" % sizes.thousands(size)))
        rules = sizes.rules_md(self.project)
        if rules is not None:
            self.sizes["lobster_rules_md"] = {"bytes": rules}
            if rules > limit:
                self.add(problem("%s is %s bytes, over %s: tell bernstein, whose file it is (it is "
                                 "never trimmed here)" % (sizes.RULES, sizes.thousands(rules),
                                                         sizes.thousands(limit))))
            self.add(fact("%s: %s bytes" % (sizes.RULES, sizes.thousands(rules))))
        try:
            found = sizes.memory(self.home, self.project, os.environ)
        except config.ConfigError as error:
            self.add(problem("%s, so the Claude Code memory was not measured" % error))
            return
        if found is None:
            return
        self.sizes["memory"] = {"folder": found.folder, "bytes": found.total, "files": found.files}
        limit, files = self.limits["MEMORY_WARN"], plural(found.files, "file")
        if found.total > limit:
            self.add(problem("the Claude Code memory is %s bytes in %s, over %s: merge or trim it "
                             "before you hand over (%s)" % (sizes.thousands(found.total), files,
                                                           sizes.thousands(limit), found.folder)))
        self.add(fact("the Claude Code memory: %s bytes in %s"
                      % (sizes.thousands(found.total), files)))

    # the room on the disk (film-director-tools' Request 74)

    def disk_room(self, settings):
        """Say the free room, and tell of it when it is under the mark or cannot be asked: never "enough" without a figure."""
        mark, wrong = disk.low_mark(settings)
        if wrong:
            self.add(problem(wrong))
        found = disk.room(self.project)
        if found is None:
            self.add(cannot("disk: the free room on the disk of this folder is not known"))
            return
        self.add(fact("disk: %s free of %s" % (disk.gb(found.free), disk.gb(found.total))))
        if disk.is_low(found, mark):
            self.add(problem("disk: only %s free on the disk of this folder, under %g GB: start nothing that writes much"
                             % (disk.gb(found.free), mark)))

    # what waits

    def waiting(self):
        inbox = os.path.join(self.project, "inbox")
        new = sorted(n for n in os.listdir(inbox) if not n.startswith(".")
                     and n not in ("README.md", "done")) if os.path.isdir(inbox) else []
        self.add(fact("inbox/: %d new: %s" % (len(new), ", ".join(new)) if new
                      else "inbox/: nothing new"))
        dreams = os.path.join(self.project, "dreams")
        undecided = [n for n in os.listdir(dreams) if not n.startswith(".")
                     and os.path.isfile(os.path.join(dreams, n))] if os.path.isdir(dreams) else []
        self.add(fact("dreams/: %d undecided" % len(undecided) if undecided
                      else "dreams/: nothing undecided"))

    # the order of tests and code (Request 60, "Settled" 93)

    def order(self, conf, me, mail_root, repos):
        """In a tools project, each code commit since the last handover (or --since REF), and
        whether a commit of its tests came before it, in the checkout (else the project folder)."""
        since_ref = self.args.since
        if conf.get("KIND") != "code":
            if since_ref is not None:
                self.add(fact("--since: lobster.conf does not say KIND=code, so the order of "
                              "tests and code is not looked at"))
            return
        if since_ref is not None:
            start, since = ["%s..HEAD" % since_ref], "since %s" % since_ref
        else:
            date, why = handover_date(mail_root, me)
            if date is None:
                self.add(fact("the order of tests and code cannot be told: %s (session-check end "
                              "--since REF looks from REF)" % why))
                return
            start, since = ["--since=" + order.after(date)], "since the last handover (%s)" % date
        for repo, label in repos[1:] or repos[:1]:
            if os.path.exists(os.path.join(repo, ".git")):
                self.order_in(repo, label, start, since)

    def order_in(self, repo, label, start, since):
        commits = self.order_log(repo, label, order.window_args(start))
        if commits is None:
            return
        tests_before, base = False, self.args.since
        if base is None and commits and commits[0].parents:
            base = commits[0].hash + "^"
        if order.needs_earlier(commits) and base is not None:
            earlier = self.order_log(repo, label, order.earlier_args(base))
            if earlier is None:
                return
            tests_before = order.tests_came_last(earlier)
        judged = order.judge(commits, tests_before)
        if order.wants_marks(judged) and base is not None:     # Request 62, "Settled" 94
            earlier = self.order_log(repo, label, order.earlier_args(base, lines=True))
            if earlier is None:
                return
            judged = order.judge(commits, tests_before, order.marks_left(earlier))
        tell, line = order.part(label, judged, since)
        for text in tell:
            self.add(notice(text))
        self.add(fact(line))

    def order_log(self, repo, label, args):
        """The commits git log gives for ARGS, or None, told, when it gives none."""
        what = "git, %s: the order of tests and code cannot be told: " % label
        try:
            answer = self.git(repo, args)
        except GitSilent:
            self.add(notice(what + "git log gave no answer in %s seconds" % GIT_TIMEOUT))
            return None
        if answer is None:
            return None
        if answer[0] != 0:
            self.add(notice(what + "git log failed: %s" % answer[2]))
            return None
        return order.parse_log(answer[1])


def handover_date(mail_root, me):
    """(the newest handover's Date, None), or (None, why there is none). Why the mailbox could not
    be read is already said, by the diary's line."""
    unread = (None, "the mailbox %s could not be read" % me)
    if mail_root is None:
        return unread
    try:
        newest = last_handover(mail_root, me)
    except mail.Failure:
        return unread
    if newest is None:
        return None, "no handover in the mailbox to start from"
    return newest.headers["Date"], None


def last_handover_lines(mail_root, me):
    """The diary length the newest handover gave (None if it gave none), or False when there is
    no handover."""
    newest = last_handover(mail_root, me)
    if newest is None:
        return False
    return handover_diary_lines(newest.headers, newest.body)


def last_handover(mail_root, me):
    """The newest handover, parsed: the newest message in ME's sent/ addressed to ME; or None."""
    box = mail.mailbox(mail_root, me, "the mailbox")
    newest = None
    folder = box.folder("sent")
    paths = [os.path.join(folder, name) for name in os.listdir(folder) if name.endswith(".md")]
    for path in paths + [left for left, _ in mail.unplaced_copies(box)]:
        with open(path, "rb") as handle:
            parsed = message.parse(handle.read())
        headers = parsed.headers
        if headers and headers["To"] == me and headers["From"] == me:
            key = (headers["Date"], headers["Id"])
            if newest is None or key > newest[0]:
                newest = (key, parsed)
    return None if newest is None else newest[1]


def warn_number(text):
    number = context.whole(text, 1, 100)
    if number is None:
        raise argparse.ArgumentTypeError("%r is not a whole number from 1 to 100" % text)
    return number


def window_number(text):
    number = context.whole(text, context.WINDOW_FROM, context.WINDOW_TO)
    if number is None:
        raise argparse.ArgumentTypeError("%r is not a whole number from 1,000 to 100,000,000"
                                         % text)
    return number


def build_parser():
    parser = argparse.ArgumentParser(
        prog="session-check", allow_abbrev=False,       # no flag from its first letters (rule 7)
        description="The facts a lobster project's session checks at its start and its end: git, "
                    "connected folders, leftovers, _to_delete/, the diary's length, what waits; "
                    "and, at the start, what is new in the FOR-USERS.md of each claw the project "
                    "names in its lobster.conf. Reads only and asks nothing; the one thing it "
                    "writes is, at the start, a copy of each claw's file as shown, in the "
                    "project's own claws-seen/ (not with --dry-run or --claws-in-full), which "
                    "never changes the exit code. At the end, in a tools project (KIND=code), "
                    "each commit since the last handover that changed code is checked for a "
                    "commit of its tests before it, and each one that has none is listed as "
                    "code committed before its tests, which never changes the exit code either. "
                    "Exit 0: nothing to tell; 1: "
                    "something to tell the person you work for; 2: a wrong argument; 3: "
                    "something cannot be told. For model, 0: passes; 1: lower; 3: cannot tell. "
                    "For compacted, always 0.")
    parser.add_argument("when", choices=["start", "end", "model", "compacted", "context"],
                        help="start: the checks at a session's start; end: the same, with each "
                             "commit not pushed, an uncommitted diary, and its length for the "
                             "handover; model: which model and effort this session is running, "
                             "from its own transcript, against MODEL and EFFORT in lobster.conf "
                             "(needs no --session and no mail root, and ignores them); compacted: "
                             "the message for a session whose conversation has just been "
                             "compacted, run as a SessionStart hook with the matcher compact "
                             "(reads the hook's input; ignores every option); context: how full "
                             "this session's context window is, from its own transcript, or "
                             "another session's with --transcript (needs no --session and no mail "
                             "root, and ignores them)")
    parser.add_argument("--session", choices=["mac", "device"],
                        default=os.environ.get("LOBSTER_MAIL_SESSION") or None,
                        help="where this session runs: mac (Claude Code on the Mac) or device "
                             "(the Linux virtual machine; folders under ~/mnt) (or "
                             "LOBSTER_MAIL_SESSION)")
    parser.add_argument("--project", metavar="DIR",
                        help="the project's folder (default: the working folder)")
    parser.add_argument("--conf", metavar="FILE",
                        help="model only: the settings file to read MODEL and EFFORT from "
                             "(default: lobster.conf in the project's folder)")
    parser.add_argument("--root", metavar="DIR", help=mail.ROOT_HELP)
    parser.add_argument("--as", dest="me", metavar="NAME",
                        help="the project's mailbox (default: SELF in lobster.conf, else the "
                             "folder's name less -code)")
    parser.add_argument("--code-dir", metavar="DIR",
                        help="start only, on the Mac: the folder that holds the tools projects, "
                             "in which each claw this project names (CLAWS, and SISTER unless "
                             "KIND=code) is found by the SELF in its lobster.conf (or "
                             "LOBSTER_CODE_DIR, or CODE_DIR in ~/.lobster-tools.conf)")
    parser.add_argument("--claws-in-full", action="store_true",
                        help="start only: show the whole of each claw's FOR-USERS.md, not only "
                             "the lines that are new, and record nothing")
    parser.add_argument("--dry-run", action="store_true",
                        help="start only: show what is new from the claws but do not record it "
                             "in claws-seen/, so the next start shows it again")
    parser.add_argument("--transcript", metavar="ID",
                        help="context only: the id of another session's transcript (a file "
                             "ID.jsonl under ~/.claude/projects), background or not, in place "
                             "of this session's own, found by CLAUDE_CODE_SESSION_ID")
    parser.add_argument("--warn", metavar="PERCENT", type=warn_number,
                        help="context only: exit 1 when the window is that full or fuller "
                             "(a whole number from 1 to 100), else 0")
    parser.add_argument("--window", metavar="TOKENS", type=window_number,
                        help="context only: the size of the window, a whole number from 1,000 "
                             "to 100,000,000 (or CONTEXT_WINDOW in ~/.lobster-tools.conf; "
                             "1,000,000 if neither)")
    parser.add_argument("--measures", action="store_true",
                        help="context only: also give what the whole transcript says of its "
                             "session: requests (each counted once, a helper agent's not at "
                             "all), startup (the tokens of the first request that ended its "
                             "turn), latest (the newest request's, as the line says), growth "
                             "(latest less startup, negative after a compaction) and read (the "
                             "tokens of every request added up); with --json, as five more keys "
                             "after the usual ones, null when not known; without, one more line")
    parser.add_argument("--json", action="store_true",
                        help="context: one line of JSON: tokens, window, percent, as_of and "
                             "warn (true or false with --warn, else null); null when it cannot "
                             "be told. start and end: one line of JSON in place of the report: "
                             "what to tell, the facts and the sizes, whatever they are (at the "
                             "start, the claws' notes are neither shown nor recorded)")
    parser.add_argument("--since", metavar="REF",
                        help="end only, in a tools project: look at the commits after REF (a "
                             "commit's hash, a branch or a tag) for code committed before its "
                             "tests, not at those since the last handover; for an audit of a "
                             "whole project's history (reads only)")
    return parser


def model_line(args):
    project = os.path.abspath(args.project or os.getcwd())
    if not os.path.isdir(project):
        print("session-check: the project folder %s does not exist" % project, file=sys.stderr)
        return EXIT_USAGE
    line, result = model.judge(project, args.conf)
    print(line)
    return {"passes": EXIT_OK, "lower": EXIT_TELL, "cannot tell": EXIT_CANNOT}[result]


def context_line(args):
    """session-check context: the figure (a line, or JSON), and the exit code: 1 at or over --warn."""
    home = os.path.expanduser("~")
    try:
        try:
            conf = {} if args.window is not None else config.read_conf(home)
            window = context.window_of(args.window, conf)
        except (ValueError, config.ConfigError) as problem:
            raise context.CannotTell(str(problem)) from None
        found = context.read(args.transcript, os.environ, home, measures=args.measures)
        tokens, as_of = found[:2]
    except context.CannotTell as reason:
        sentence = "Cannot tell: %s." % reason
        if args.json:
            print("null")
            print(sentence, file=sys.stderr)
        else:
            print(sentence)
        return EXIT_CANNOT
    share = context.percent(tokens, window)
    over = None if args.warn is None else share >= args.warn
    measures = context.measures_dict(found[2]) if args.measures else {}
    if args.json:
        print(json.dumps({"tokens": tokens, "window": window, "percent": share, "as_of": as_of,
                          "warn": over, **measures}))
    else:
        print(context.line(tokens, window, share, as_of))
        if args.measures:
            print(context.measures_line(found[2]))
    return EXIT_TELL if over else EXIT_OK


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.when == "compacted":
        return compacted.run(sys.stdin, sys.stdout, sys.stderr)
    if args.when != "context":
        for flag, given in (("--transcript", args.transcript is not None),
                            ("--warn", args.warn is not None),
                            ("--window", args.window is not None), ("--measures", args.measures),
                            ("--json", args.json and args.when not in ("start", "end"))):
            if given:
                parser.error("%s is for session-check context only" % flag)
    if args.when == "context":
        return context_line(args)
    if args.when == "model":
        return model_line(args)
    if args.conf is not None:
        parser.error("--conf is for session-check model only")
    if args.when == "end":
        for flag, given in (("--claws-in-full", args.claws_in_full),
                            ("--code-dir", args.code_dir is not None),
                            ("--dry-run", args.dry_run)):
            if given:
                parser.error("%s is for session-check start only" % flag)
    if args.since is not None:
        if args.when != "end":
            parser.error("--since is for session-check end only")
        if not args.since or args.since.startswith("-"):
            parser.error("--since takes a commit (a hash, a branch or a tag), not %r"
                         % args.since)
    if args.session not in ("mac", "device"):
        parser.error("--session mac or --session device is required (or set "
                     "LOBSTER_MAIL_SESSION)")
    run = Check(args)
    if not os.path.isdir(run.project):
        print("session-check: the project folder %s does not exist" % run.project,
              file=sys.stderr)
        return EXIT_USAGE
    try:
        settings = config.read_conf(run.home)
    except config.ConfigError as wrong:
        settings = {}
        run.add(problem("~/.lobster-tools.conf cannot be read, so none of its settings is used: %s" % wrong))
    run.limits.update(sizes.limits(settings))
    for wrong in sizes.bad_limits(settings):
        run.add(problem(wrong))
    conf = run.settings()
    me = args.me or conf.get("SELF") or mail.project_name(run.project)
    try:
        mail_root = mail.resolve_root(args)
    except mail.Failure as failure:
        mail_root, run.root_problem = None, str(failure)
    repos = run.repositories()
    for repo, label in repos:
        run.part("the git of %s" % label, functools.partial(run.git_facts, repo, label, diary=repo == run.project))
    run.part("the folders", lambda: run.folders(conf, mail_root))
    run.part("__pycache__", lambda: run.pycache(repos))
    run.part("the locks", run.locks)
    run.part("_to_delete/", run.to_delete)
    if args.when == "start":
        run.part("the disk", lambda: run.disk_room(settings))
    lines = run.part("the diary", lambda: run.diary(me, mail_root))
    run.part("what waits", run.waiting)
    run.part("the documents' sizes", run.document_sizes)
    run.part("the sizes of what a session reads", run.context_sizes)
    if args.when == "end":
        run.part("the order of tests and code", lambda: run.order(conf, me, mail_root, repos))
        run.part("the suite's last pass", lambda: run.suite_facts(me, repos))
    if args.when == "end" and lines is not None:
        run.add(fact("for the handover: DIARY.md is %d lines (lobster-mail handover --diary "
                     "DIARY.md records it)" % lines))
    text, code = report(run.findings)
    if args.json:
        cut = text.index("-- Facts:")
        print(json.dumps({"when": args.when, "project": me, "session": args.session, "exit": code,
                          "tell": text[1:cut] if text[0].startswith("-- To tell") else [],
                          "facts": text[cut + 1:], "sizes": run.sizes}, ensure_ascii=False))
        return code
    print("== session-check %s for %s (%s), %s ==" % (args.when, me, args.session,
                                                       message.format_date(mail.clock())))
    if args.when == "start":
        shown = []
        text += claws.part(conf, run.project, args.session, run.home, code_dir=args.code_dir, later=shown,
                           in_full=args.claws_in_full, keep=not args.dry_run)
    closing = [text.pop()] if text and text[-1] == claws.CLOSING else []
    print("\n".join(text), flush=True)     # first shown, then recorded as shown
    for project, name, data in shown if args.when == "start" else []:
        failed = claws.record(project, name, data)
        if failed:
            print(failed)
    for line in closing:
        print(line)
    return code
