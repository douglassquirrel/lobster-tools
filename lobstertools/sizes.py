"""session-check's sizes (Requests 86 and 82; PLAN.md "`session-check` warns of a large file in git
and a large history"; "Settled" 98 and 99): the pure parts. Reading git's listings, grouping the
history's blobs by path, adding up CLAUDE.md with what it names, LOBSTER-RULES.md on its own and the
Claude Code memory. Everything here reads; nothing is written."""
import collections
import os
import re

from lobstertools import config

DEFAULTS = (("GIT_FILE_WARN", 20000000), ("GIT_BLOB_WARN", 50000000),
            ("GIT_HISTORY_WARN", 500000000), ("CLAUDE_MD_WARN", 40000), ("MEMORY_WARN", 20000),
            ("PLAN_MD_WARN", 100000), ("DIARY_MD_WARN", 100000), ("README_MD_WARN", 250000),
            ("ANSWERED_QUESTIONS_MD_WARN", 200000), ("OPEN_QUESTIONS_MD_WARN", 200000))
GITHUB_REFUSES = 100000000          # GitHub refuses a push holding a file over 100 MB: not a setting
RULES = "LOBSTER-RULES.md"
LIMIT = re.compile(r"[0-9]+(?:[,_][0-9]+)*")
NAMED = re.compile(r"@(\S+)")

Blob = collections.namedtuple("Blob", "path oid size versions")
Memory = collections.namedtuple("Memory", "folder total files")


def parse_limit(text):
    """A whole number of bytes, at least 1, commas or underscores allowed between figures; else None."""
    text = text.strip()
    if not LIMIT.fullmatch(text):
        return None
    number = int(re.sub("[,_]", "", text))
    return number if number >= 1 else None


def limits(conf):
    """The limits, from the settings in ~/.lobster-tools.conf; the default for one not there or not a number."""
    return {name: parse_limit(conf.get(name, "")) or default for name, default in DEFAULTS}


def bad_limits(conf):
    """What to tell of each limit in the settings that is not a number, so its default is used."""
    return ['%s in ~/.lobster-tools.conf is "%s", so the default, %s, is used: give a whole number of bytes, such as '
            "20000000" % (name, conf[name], format(default, ","))
            for name, default in DEFAULTS if name in conf and parse_limit(conf[name]) is None]


def memory_folder_name(path):
    """The name Claude Code gives a folder's own folder under the Claude folder's projects/: its full path with
    every character but a letter or a digit made a dash, as the real folders show."""
    return re.sub("[^A-Za-z0-9]", "-", path)


def parse_objects(data):
    """`cat-file --batch-all-objects --batch-check='%(objectname) %(objecttype) %(objectsize)'`:
    {blob: size}, other objects passed over."""
    found = {}
    for line in data.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] == "blob":
            found[parts[0]] = int(parts[2])
    return found


def parse_index(data):
    """`ls-files -s -z`: {path: blob}."""
    found = {}
    for item in data.split(b"\0"):
        if b"\t" in item:
            head, path = item.split(b"\t", 1)
            found[path.decode("utf-8", "replace")] = head.split()[1].decode("ascii", "replace")
    return found


def parse_paths(data):
    """`rev-list --objects --all`: {object: path} for each object listed with a path (commits have
    none, the root tree an empty one)."""
    found = {}
    for line in data.decode("utf-8", "replace").split("\n"):
        if " " in line:
            oid, path = line.split(" ", 1)
            found[oid] = path
    return found


def history_blobs(blobs, paths, warn):
    """Each path whose largest blob in the history is over WARN, once: its largest blob and how many
    versions of it the history holds. A blob in no listing of the history (dangling) is passed over."""
    by_path = collections.defaultdict(list)
    for oid, path in paths.items():
        if oid in blobs:
            by_path[path].append(oid)
    found = []
    for path, oids in by_path.items():
        largest = max(oids, key=lambda oid: blobs[oid])
        if blobs[largest] > warn:
            found.append(Blob(path, largest, blobs[largest], len(oids)))
    return sorted(found, key=lambda blob: (-blob.size, blob.path))


def history_bytes(git_dir):
    """Every file under GIT_DIR/objects added up: the packs and the loose objects, as
    `count-objects -v` counts them, without running git."""
    total = 0
    for folder, _, names in os.walk(os.path.join(git_dir, "objects")):
        for name in names:
            path = os.path.join(folder, name)
            if os.path.isfile(path) and not os.path.islink(path):
                total += os.path.getsize(path)
    return total


def file_size(path):
    return os.path.getsize(path) if os.path.isfile(path) else None


def claude_md(project, home):
    """CLAUDE.md's size with every file it names on a line of its own as @PATH (once each, one level
    deep), LOBSTER-RULES.md apart ("Settled" 99); None when there is no CLAUDE.md."""
    path = os.path.join(project, "CLAUDE.md")
    size = file_size(path)
    if size is None:
        return None
    with open(path, "rb") as handle:
        text = handle.read().decode("utf-8", "replace")
    seen = set()
    for line in text.splitlines():
        named = NAMED.fullmatch(line.strip())
        if not named:
            continue
        target = named.group(1)
        if target == "~" or target.startswith("~/"):
            target = home + target[1:]
        target = os.path.normpath(os.path.join(project, target))
        if os.path.basename(target) == RULES or target in seen:
            continue
        seen.add(target)
        size += file_size(target) or 0
    return size


def rules_md(project):
    """The project's LOBSTER-RULES.md on its own; None when there is none."""
    return file_size(os.path.join(project, RULES))


def memory(home, project, env=None):
    """The Claude Code memory folder of PROJECT, every file in it at any depth added up; None when
    there is no such folder."""
    for path in dict.fromkeys((os.path.abspath(project), os.path.realpath(project))):
        folder = os.path.join(config.claude_folder(env or {}, home), "projects", memory_folder_name(path), "memory")
        if os.path.isdir(folder):
            total = files = 0
            for where, _, names in os.walk(folder):
                for name in names:
                    size = file_size(os.path.join(where, name))
                    if size is not None:
                        total, files = total + size, files + 1
            return Memory(folder, total, files)
    return None


def thousands(count):
    return format(count, ",")
