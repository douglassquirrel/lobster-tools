"""passes: of which commit a project's whole suite last passed (gardener's Request 125). `job turn --suite` keeps one line a
project, `job passed` prints it and `session-check end` compares it with what was pushed. The line stays on this Mac."""
import json
import os

from lobstertools import cleancopy

FOLDER = os.path.join("~", ".lobster-tools", "passes")
STATUS = ["--no-optional-locks", "status", "--porcelain", "--untracked-files=normal"]


def path_of(project):
    return os.path.join(os.path.expanduser(FOLDER), (os.path.basename(project) or "unnamed") + ".json")


def last(project):
    """The pass kept for PROJECT, or None when none ever was; OSError or ValueError when it cannot be read."""
    try:
        with open(path_of(project), encoding="utf-8") as handle:
            line = json.load(handle)
    except FileNotFoundError:
        return None
    if not (isinstance(line, dict) and cleancopy.COMMIT.match(str(line.get("commit", "")))):
        raise ValueError("%s holds no commit" % path_of(project))
    return line


def keep(project, commit, when):
    path = path_of(project)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fresh = "%s.%d.new" % (path, os.getpid())
    with open(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"project": project, "commit": commit, "time": when}, ensure_ascii=False) + "\n")
    os.replace(fresh, path)


def look(folder):
    """(commit of HEAD, number of files uncommitted, those git does not know among them) in FOLDER; CannotCopy when git
    cannot say."""
    code, head, error = cleancopy.run_git(folder, cleancopy.RESOLVE + ["HEAD^{commit}"])
    head = head.strip()
    if code or not cleancopy.COMMIT.match(head):
        raise cleancopy.CannotCopy(error or "there is no commit here")
    code, status, error = cleancopy.run_git(folder, STATUS)
    if code:
        raise cleancopy.CannotCopy(error or "git status ended with %d" % code)
    return head, len(status.splitlines())


def verdict(before, after):
    """(what to say, the commit it is a pass of or None), from what was seen BEFORE and AFTER a run that passed: each is
    what look gave, or the CannotCopy it raised."""
    for seen in (before, after):
        if isinstance(seen, Exception):
            return "passed, but whether that is of a commit is not known: %s" % seen, None
    if before[0] != after[0]:
        return "passed, but the commit changed during the run: this says nothing of a commit", None
    files = max(before[1], after[1])
    if files:
        return ("passed in the folder, with %d file%s uncommitted: this says nothing of a commit"
                % (files, "" if files == 1 else "s")), None
    return "passed at %s" % before[0][:12], before[0]


class Suite:
    """One run that its caller says is the whole suite: made before it, told of its exit after it. SAY takes the words."""

    def __init__(self, project, folder, clean, say):
        self.project, self.folder, self.say = project, folder, say
        self.commit = clean.commit if clean else None     # a copy of a commit is that commit, whatever the folder holds
        self.before = None if clean else self._look()

    def _look(self):
        try:
            return look(self.folder)
        except cleancopy.CannotCopy as why:
            return why

    def ended(self, code, when):
        """After the run: say of which commit it passed, and keep that. A run that did not end with 0 says nothing."""
        if code:
            return
        words, commit = (("passed at %s" % self.commit[:12], self.commit) if self.commit
                         else verdict(self.before, self._look()))
        if commit:
            try:
                keep(self.project, commit, when)
            except OSError as error:
                words += ", but that could not be kept: %s" % (error.strerror or error)
        self.say("suite: " + words)
