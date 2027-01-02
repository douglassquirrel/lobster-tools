"""prepare-venv: a project's venv in the Linux device shell, its packages, its model check, one
setting in its config and the export lines (Request 01 from training-video-tools; PLAN.md "Settled" 49).

It runs programs only through run_program, and only three: `python3 -m venv --system-site-packages
DIR`, the venv's `python -m pip install -r FILE` and its `python -c "import ..."`, the line built
here from checked module names (L1's exception, "Settled" 49). It writes one file, the config it is
named, by writing a new copy beside it and renaming it into place. It never deletes anything.
"""
import argparse
import keyword
import os
import posixpath
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
from collections import namedtuple

from lobstertools import config, shown

PROG = "prepare-venv"
EXIT_OK, EXIT_USAGE, EXIT_FAILED = 0, 2, 3
PROJECT_FILE = "prepare-venv.conf"
KEYS = ("ENV_PREFIX", "REQUIREMENTS", "IMPORTS", "MODEL_FILES", "MODEL_SETTING", "MODEL_HELP", "ALLOW_YOUNGER")
REQUIRED = ("ENV_PREFIX", "REQUIREMENTS", "IMPORTS")
DEFAULT_HELP = "the project's README"
LINE_AT_MOST = 300      # pip can list every version there is on one line

# Nothing younger than DAYS is installed (gardener's Request 115): pip does that from 26.0, and 26.1 dropped Python 3.9,
# so an older pip is first brought to exactly PIP_PIN. The one index, and no pip config file, so nothing goes round it.
DAYS = 7
PIP_KNOWS = (26, 0)
PIP_PIN = "pip==26.0.1"
INDEX = "https://pypi.org/simple"
PIP_INSTALL = ["-m", "pip", "--isolated", "install", "--index-url", INDEX]

Project = namedtuple("Project", "prefix requirements imports model_files model_setting model_help younger",
                     defaults=((),))

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
PREFIX = re.compile(r"[A-Z][A-Z0-9_]*\Z")
EXACT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.+!_-]+\Z")
YOUNGER = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.+!_-]+)\s+(\S.*)\Z")
STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")
COMMENT = re.compile(r"(^|\s+)#.*$")
FILE_LINE = re.compile(r"(?:-[rc]\s*|--(?:requirement|constraint)(?:\s*=\s*|\s+))([^\s=-]\S*)\Z")
VERSION = r"(?:===|==|!=|~=|>=|<=|>|<)\s*[A-Za-z0-9.*+!_-]+"
NAME_LINE = re.compile(
    r"([A-Za-z0-9][A-Za-z0-9._-]*)"                     # the name
    r"(?:\s*\[[A-Za-z0-9._,\s-]*\])?"                   # extras
    r"(?:\s*%s(?:\s*,\s*%s)*)?"                         # versions
    r"(?:\s*;(?:(?!\s-)[^@;])*)?"                       # markers, which end where an option would begin
    r"(?:\s+--hash[= ][a-z0-9]+:[0-9a-fA-F]+)*\Z" % (VERSION, VERSION))
ARCHIVES = (".whl", ".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz", ".tar.xz", ".txz", ".tar.lz", ".tar.lzma")


def now():
    return time.time()


def this_python():
    return sys.executable


class ProjectError(Exception):
    pass


def is_module_name(text):
    parts = text.split(".")
    return all(part.isascii() and NAME.match(part) and not keyword.iskeyword(part)
               for part in parts)


def parse_project(text, home):
    """The project's own details from its prepare-venv.conf; ProjectError in words for anything
    wrong. Nothing in it is ever run: IMPORTS must be module names, from which the line is built."""
    try:
        settings = config.parse_conf(text, home)
    except config.ConfigError as error:
        raise ProjectError(str(error).replace(" of the config file", "")) from None
    unknown = [key for key in settings if key not in KEYS]
    if unknown:
        raise ProjectError("it has a key prepare-venv does not know: %s (the keys are %s)"
                           % (", ".join(unknown), ", ".join(KEYS)))
    for key in REQUIRED:
        if not settings.get(key):
            raise ProjectError("it has no %s line" % key)
    prefix = settings["ENV_PREFIX"]
    if not PREFIX.match(prefix):
        raise ProjectError("ENV_PREFIX must be capital letters, figures and _, starting with a "
                           "letter: %r" % prefix)
    requirements = settings["REQUIREMENTS"]
    normal = posixpath.normpath(requirements)
    if requirements.startswith("/") or normal == ".." or normal.startswith("../"):
        raise ProjectError("REQUIREMENTS must name a file inside the checkout, relative to it: %r"
                           % requirements)
    imports = settings["IMPORTS"].split()
    for name in imports:
        if not is_module_name(name):
            raise ProjectError("IMPORTS holds something that is not a module name: %r" % name)
    model_files = (settings.get("MODEL_FILES") or "").split()
    for name in model_files:
        if "/" in name or name in (".", ".."):
            raise ProjectError("MODEL_FILES must be plain file names in the model folder, not %r"
                               % name)
    setting = settings.get("MODEL_SETTING") or None
    if setting is not None and not NAME.match(setting):
        raise ProjectError("MODEL_SETTING must be letters, figures and _, starting with a letter "
                           "or _: %r" % setting)
    return Project(prefix, requirements, imports, model_files, setting,
                   settings.get("MODEL_HELP") or DEFAULT_HELP, parse_younger(settings.get("ALLOW_YOUNGER") or ""))


def may_hold_password(text):
    """A private index is often written with its password or token in the address, and what prepare-venv prints is kept
    in records of the run: such text is not printed."""
    return "://" in text or "@" in text or "$" in text


def parse_younger(text):
    """ALLOW_YOUNGER's entries, "name==version the reason" parted by ";", as (pin, reason) pairs."""
    found = []
    entries = (part.strip() for part in text.split(";"))
    for number, entry in enumerate(filter(None, entries), 1):
        match = YOUNGER.match(entry)
        if match is None:
            # the whole value is looked at: a ";" in a password cuts it into entries that show no sign of it
            bad = ("entry %d is not that (not shown: it may hold a password)" % number
                   if may_hold_password(text) else "%r" % entry)
            raise ProjectError("ALLOW_YOUNGER must be name==version and then the reason, entries parted by ';': " + bad)
        found.append((match.group(1), match.group(2)))
    return tuple(found)


def joined_lines(text):
    """(number, line) of a requirements file as pip reads it: a line ending in a backslash goes on with the next."""
    held, first = "", None
    for number, line in enumerate(text.splitlines(), 1):
        if line.endswith("\\") and not COMMENT.match(line):
            held, first = held + line[:-1], first or number
            continue
        yield first or number, held + line
        held, first = "", None
    if first:
        yield first, held


def package_key(name):
    """NAME as pip compares package names."""
    return re.sub(r"[-_.]+", "-", name).lower()


def files_named(path, number, line, names, excepted):
    """What one requirements line may be, for its age to be known: nothing, a file of further lines (returned), or a
    name with versions and markers, whose name is added to names; anything else is refused. So is a hash for a package
    of excepted: that one is installed first, by name and version, and pip looks at no hash of what is already there."""
    line = COMMENT.sub("", line).strip()
    if not line:
        return []
    if "://" not in line and "$" not in line:
        further = FILE_LINE.match(line)
        if further:
            return [os.path.join(os.path.dirname(path), further.group(1))]
        named = NAME_LINE.match(line)
        if named and not named.group(1).lower().endswith(ARCHIVES):
            name = package_key(named.group(1))
            if name in excepted and "--hash" in line:
                raise Failure("line %d of %s gives a hash for %s, which ALLOW_YOUNGER excepts: an exception is installed "
                              "by name and version alone, so the hash would not be looked at. Take out the hash or the "
                              "exception" % (number, path, name), EXIT_USAGE)
            names.add(name)
            return []
    said = " (the line is not shown: it may hold a password)" if may_hold_password(line) else ": %r" % line
    raise Failure("cannot tell the age of what line %d of %s installs%s. prepare-venv takes only name[extras] "
                  "versions ; markers lines, and -r and -c files of such lines" % (number, path, said), EXIT_USAGE)


def excepted_names(younger):
    return {package_key(pin.partition("==")[0]) for pin, _ in younger}


def vet_requirements(path, seen=None, names=None, excepted=frozenset()):
    """Refuse a requirements file that could install something pip's date filter does not look at, or gives a hash that
    pip would not look at. Returns the names of the packages it and the files it names ask for."""
    seen = set() if seen is None else seen
    names = set() if names is None else names
    if os.path.realpath(path) in seen:
        return names
    seen.add(os.path.realpath(path))
    try:
        with open(path, encoding="utf-8-sig") as handle:
            text = handle.read()
    except (OSError, ValueError) as error:
        raise Failure("cannot read the requirements file %s: %s" % (path, error), EXIT_USAGE) from None
    for number, line in joined_lines(text):
        for further in files_named(path, number, line, names, excepted):
            vet_requirements(further, seen, names, excepted)
    return names


def import_line(names):
    """The import check's line, built here from names parse_project has checked."""
    return "import " + ", ".join(names)


def export_lines(prefix, python, conf, tmpdir=None):
    """The lines for `eval`, each value quoted as a shell needs it."""
    lines = ["export %s_PYTHON=%s" % (prefix, shlex.quote(python))]
    if conf is not None:
        lines.append("export %s_CONF=%s" % (prefix, shlex.quote(conf)))
    if tmpdir is not None:
        lines.append("export TMPDIR=%s" % shlex.quote(tmpdir))
    return lines + ["export PYTHONDONTWRITEBYTECODE=1"]


def is_setting_line(line, key):
    body = line.strip()
    return (not body.startswith("#") and "=" in body
            and body.partition("=")[0].strip() == key)


def with_setting(text, key, value):
    """The config's text with KEY=value in it, every other line as it was; None when it already
    says so. `text` None is a file that does not exist. ValueError for a file that is not
    KEY=value lines."""
    if text is None:
        return "%s=%s\n" % (key, value)
    home = os.path.expanduser("~")
    try:
        settings = config.parse_conf(text, home)
    except config.ConfigError as error:
        raise ValueError(str(error).replace(" of the config file", "")) from None
    new = "%s=%s\n" % (key, value)
    if settings.get(key) == config.parse_conf(new, home)[key]:
        return None
    lines = re.findall(r"[^\n]*\n|[^\n]+$", text)
    if any(is_setting_line(line, key) for line in lines):
        return "".join(new if is_setting_line(line, key) else line for line in lines)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return "".join(lines) + new


def model_problems(model, files, help_):
    """What the model folder lacks, a message each: the folder itself, or each file."""
    if not os.path.isdir(model):
        return ["the model folder %s does not exist; get the model as %s says" % (model, help_)]
    return ["the model folder %s has no %s; get it as %s says" % (model, name, help_)
            for name in files if not os.path.isfile(os.path.join(model, name))]


def is_inside(path, checkout):
    """Whether `path` is the checkout or anything under it, symbolic links followed."""
    real, top = os.path.realpath(path), os.path.realpath(checkout)
    return real == top or real.startswith(top.rstrip(os.sep) + os.sep)


class Failure(Exception):
    """A refusal or a failure, in words, with the exit code it ends the run with."""

    def __init__(self, text, code=EXIT_FAILED):
        super().__init__(text)
        self.code = code


def allowed_install(rest):
    """Whether rest, what follows PIP_INSTALL, is one of the three things installed: the pinned pip, exact versions the
    project excepts from the rule, or a requirements file under the date."""
    if rest == [PIP_PIN]:
        return True
    if rest[:1] == ["--no-deps"]:
        return (rest[1:3] == ["--only-binary", ":all:"] and len(rest) > 3
                and all(EXACT.match(pin) for pin in rest[3:]))
    return len(rest) == 4 and rest[0] == "--uploaded-prior-to" and bool(STAMP.match(rest[1])) and rest[2] == "-r"


def allowed(argv):
    """Whether argv is one of the programs prepare-venv may run."""
    rest = list(argv)[1:]
    if rest[:2] == ["-m", "venv"]:
        flags = rest[2:-1]
        return len(rest) > 2 and flags in ([], ["--system-site-packages"]) and not rest[-1].startswith("-")
    if rest[:len(PIP_INSTALL)] == PIP_INSTALL:
        return allowed_install(rest[len(PIP_INSTALL):])
    if rest == ["-m", "pip", "--version"]:
        return True
    return (len(rest) == 2 and rest[0] == "-c" and rest[1].startswith("import ")
            and all(is_module_name(name.strip()) for name in rest[1][len("import "):].split(",")))


def pip_environment():
    """The environment without any PIP_ variable: --isolated holds for the pip started here, not for one that it starts
    to build a package. Every pip config file is switched off."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("PIP_")}
    return dict(env, PIP_CONFIG_FILE=os.devnull)


def run_program(argv):
    """(exit code, its output and errors together) of one of the programs, given as an argument list, never a shell
    line, with every pip config file switched off."""
    if not allowed(argv):
        raise ValueError("prepare-venv runs only python3 -m venv, its own pip lines and the import "
                         "check, not %r" % (argv,))
    try:
        done = subprocess.run(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, check=False, env=pip_environment())
    except OSError as error:
        return 127, str(error)
    return done.returncode, done.stdout.decode("utf-8", "replace")


def progress(text):
    sys.stderr.write("%s: %s\n" % (PROG, text))


def last_lines(output):
    return "".join("  %s\n" % shown.cut_line(line, LINE_AT_MOST) for line in output.strip().splitlines()[-5:])


def move_away(venv):
    """What to say of a venv whose making failed half-way, which nothing here can mend."""
    return ("Move it away and run again, unless another run is making it now:\n  mv %s %s"
            % (shlex.quote(venv), shlex.quote(venv + ".half-made")))


def run_or_fail(argv, advice, left=None):
    code, output = run_program(argv)
    if code != 0:
        if left and has_python(left):
            advice = move_away(left)
        raise Failure("%s failed (exit %d); its last lines:\n%s%s"
                      % (" ".join(shlex.quote(a) for a in argv), code, last_lines(output), advice))


def read_project(checkout):
    path = os.path.join(checkout, PROJECT_FILE)
    if not os.path.isfile(path):
        raise Failure("%s has no %s; a project that uses prepare-venv keeps its own details there "
                      "(README, \"prepare-venv\")" % (checkout, PROJECT_FILE), EXIT_USAGE)
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise Failure("%s cannot be read: %s" % (path, error), EXIT_USAGE) from None
    try:
        return parse_project(text, os.path.expanduser("~")), path
    except ProjectError as error:
        raise Failure("%s cannot be used: %s" % (path, error), EXIT_USAGE) from None


def parse_sets(raw):
    """--set KEY=VALUE, each checked before anything runs; (key, value) in order, the last of two
    for one key kept, in the place of the first."""
    pairs = {}
    for item in raw:
        key, equals, value = item.partition("=")
        if not equals or not NAME.match(key) or not key.isascii():
            raise Failure("--set needs KEY=VALUE, the key letters, figures and _, starting with a "
                          "letter or _: %r" % item, EXIT_USAGE)
        if "\n" in value or "\r" in value:
            raise Failure("--set %s holds a line break, which one line of a config file cannot "
                          "hold" % key, EXIT_USAGE)
        pairs[key] = value
    return list(pairs.items())


def check_flags(project, path, model, conf, sets=()):
    """The flags the project's file calls for, and none it does not."""
    if sets and conf is None:
        raise Failure("--set needs --conf, the config file to write it into", EXIT_USAGE)
    for key, _ in sets:
        if key == project.model_setting:
            raise Failure("--set %s is the model setting, which is written from --model" % key,
                          EXIT_USAGE)
    if project.model_setting and (model is None or conf is None):
        raise Failure("%s names a model setting (MODEL_SETTING); give the model folder with "
                      "--model and the config file with --conf" % path, EXIT_USAGE)
    if project.model_files and model is None:
        raise Failure("%s names model files (MODEL_FILES); give the model folder with --model"
                      % path, EXIT_USAGE)
    if model is not None and not (project.model_files or project.model_setting):
        raise Failure("--model is given, but %s names no model (MODEL_FILES or MODEL_SETTING)"
                      % path, EXIT_USAGE)
    if conf is not None and not project.model_setting and not sets:
        raise Failure("--conf is given, but %s names no setting to write in it (MODEL_SETTING)"
                      % path, EXIT_USAGE)


def has_python(venv):
    return os.path.isfile(os.path.join(venv, "bin", "python"))


def ensure_venv(venv, dry, python3, system=True):
    """The venv's python, made now with python3 when DIR/bin/python is missing; (its python, whether it is new).
    SYSTEM: whether it sees the machine's own packages."""
    python = os.path.join(venv, "bin", "python")
    if has_python(venv):
        return python, False
    if python3 is None:
        raise Failure("no python3 on PATH to make the venv with; install Python 3 or put it on "
                      "PATH")
    if dry:
        print("Would make the venv at %s" % venv)
        return python, True
    run_or_fail([python3, "-m", "venv", *(["--system-site-packages"] if system else []), venv],
                "Fix that (the venv module and pip must work on this machine) and run again", left=venv)
    progress("made the venv at %s" % venv)
    return python, True


def pip_version(python, venv):
    """The (major, minor) of the venv's pip. A venv whose making failed half-way has bin/python and no pip that
    answers, which nothing here can mend: it is moved away by hand."""
    code, output = run_program([python, "-m", "pip", "--version"])
    if code != 0:
        raise Failure("the venv at %s was left half-made: its pip does not answer; its last lines:\n%s%s"
                      % (venv, last_lines(output), move_away(venv)))
    found = re.search(r"^pip (\d+)\.(\d+)", output, re.MULTILINE)
    if found is None:
        raise Failure("cannot tell the version of pip in %s, so nothing was installed; its last lines:\n%s"
                      % (venv, last_lines(output).rstrip("\n")))
    return int(found.group(1)), int(found.group(2))


def exceptions(younger):
    return "; ".join("%s (%s)" % entry for entry in younger)


def install(python, venv, requirements, younger):
    """The requirements into the venv, nothing younger than DAYS but the exceptions YOUNGER names."""
    pip = [python, *PIP_INSTALL]
    if pip_version(python, venv) < PIP_KNOWS:
        run_or_fail(pip + [PIP_PIN], "Fix that (the network, or a Python older than 3.9 in the venv) and run again; "
                    "the venv is kept")
        progress("updated pip in the venv to %s, which can tell how old a package is" % PIP_PIN.partition("==")[2])
    kept = ("Fix that (the network, a package's build needs, or a version younger than seven days: see ALLOW_YOUNGER) "
            "and run again; the venv is kept")
    if younger:
        run_or_fail(pip + ["--no-deps", "--only-binary", ":all:", *(pin for pin, _ in younger)],
                    "An exception is taken from a wheel only: one that would have to be built is refused. See ALLOW_YOUNGER "
                    "in %s, or the network, and run again; the venv is kept" % PROJECT_FILE)
        progress("installed without the seven-day rule, as %s allows: %s" % (PROJECT_FILE, exceptions(younger)))
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now() - DAYS * 86400))
    run_or_fail(pip + ["--uploaded-prior-to", cutoff, "-r", requirements], kept)
    progress("installed the packages in %s into %s" % (requirements, venv))


def would_install(venv, requirements, younger):
    print("Would install the packages in %s into %s" % (requirements, venv))
    if younger:
        print("Would install without the seven-day rule, as %s allows: %s" % (PROJECT_FILE, exceptions(younger)))


def ensure_packages(python, venv, requirements, imports, younger, dry, fresh):
    """Install the requirements when the venv cannot import the modules, and check again after.
    A venv a dry run has not made cannot be asked, and would need them."""
    line = import_line(imports)
    if not (dry and fresh):
        code, _ = run_program([python, "-c", line])
        if code == 0:
            return
    if dry:
        would_install(venv, requirements, younger)
        return
    vet_requirements(requirements, excepted=excepted_names(younger))
    install(python, venv, requirements, younger)
    code, output = run_program([python, "-c", line])
    if code != 0:
        raise Failure("the packages in %s are installed in %s, but `%s` still fails; its last "
                      "lines:\n%sCheck that REQUIREMENTS and IMPORTS in %s agree"
                      % (requirements, venv, line, last_lines(output), PROJECT_FILE))


def write_replacing(path, text):
    """Write `text` as `path`: a new file beside it, renamed into place, the old file's mode kept."""
    folder = os.path.dirname(path)
    temp = os.path.join(folder, ".%s.prepare-venv-%d.tmp" % (os.path.basename(path), os.getpid()))
    try:
        os.makedirs(folder, exist_ok=True)
        mode = stat.S_IMODE(os.stat(path).st_mode) if os.path.exists(path) else None
        with open(temp, "x", encoding="utf-8") as handle:
            handle.write(text)
        if mode is not None:
            os.chmod(temp, mode)
        os.replace(temp, path)
    except OSError as error:
        left = ("; the new copy is left at %s" % temp) if os.path.exists(temp) else ""
        raise Failure("cannot write %s: %s%s" % (path, error.strerror or error, left)) from None


def ensure_conf(conf, pairs, dry):
    """Each KEY=value of `pairs` in the config, every other line kept, in one write; a file that
    says them all already is left alone."""
    try:
        text = None
        if os.path.lexists(conf):
            with open(conf, encoding="utf-8") as handle:
                text = handle.read()
        changed = []
        for key, value in pairs:
            new = with_setting(text, key, value)
            if new is not None:
                text = new
                changed.append("%s=%s" % (key, value))
    except (OSError, ValueError) as error:
        raise Failure("%s cannot be used as it is; fix it or name another file with --conf:\n  %s"
                      % (conf, error)) from None
    if not changed:
        return
    if dry:
        print("Would write %s with %s" % (conf, ", ".join(changed)))
        return
    write_replacing(conf, text)
    progress("wrote %s" % conf)


def ensure_tmpdir(tmpdir, dry):
    """The folder for TMPDIR, made when missing; one that cannot be written is refused."""
    if os.path.isdir(tmpdir):
        if not os.access(tmpdir, os.W_OK | os.X_OK):
            raise Failure("%s, given for TMPDIR, cannot be written" % tmpdir)
        return
    if dry:
        print("Would make %s for TMPDIR" % tmpdir)
        return
    try:
        os.makedirs(tmpdir)
    except OSError as error:
        raise Failure("cannot make %s for TMPDIR: %s" % (tmpdir, error.strerror or error)) from None
    progress("made %s for TMPDIR" % tmpdir)


def parse(argv):
    parser = argparse.ArgumentParser(
        prog=PROG, allow_abbrev=False,
        description="Prepare a project's venv for the Linux device shell, outside its checkout: make "
                    "or reuse the venv, install the project's packages when they do not import, "
                    "write the model folder into the project's config, check the model's files, "
                    "and print the export lines for eval. The project's own details are in "
                    "prepare-venv.conf in its checkout (README, \"prepare-venv\"). Nothing younger than "
                    "seven days is installed. With --requirements instead of --project: a plain venv and "
                    "that file's packages, by the same rule.")
    parser.add_argument("--project", metavar="DIR",
                        help="the project's checkout: where its prepare-venv.conf is, and what "
                             "the venv must not be inside")
    parser.add_argument("--requirements", metavar="FILE",
                        help="instead of --project: a requirements file, installed into a plain venv made by the "
                             "python that runs this (ALLOW_YOUNGER from a prepare-venv.conf beside it)")
    parser.add_argument("--venv", required=True, metavar="DIR",
                        help="the venv to make or reuse (with --project, outside the checkout)")
    parser.add_argument("--model", metavar="DIR",
                        help="the model folder, when prepare-venv.conf names model files or a "
                             "model setting")
    parser.add_argument("--conf", metavar="FILE",
                        help="the config to write the model setting into, when prepare-venv.conf "
                             "names one")
    parser.add_argument("--set", action="append", default=[], dest="sets", metavar="KEY=VALUE",
                        help="a further setting to write into --conf; repeatable, the last for one "
                             "key wins")
    parser.add_argument("--tmpdir", metavar="DIR",
                        help="a folder outside the checkout to make, if missing, and export as "
                             "TMPDIR")
    parser.add_argument("--dry-run", action="store_true",
                        help="say what would be done; make, install and write nothing (only the "
                             "import check runs)")
    return parser.parse_args(argv)


def read_younger(folder):
    """ALLOW_YOUNGER of the prepare-venv.conf in folder, none when there is no file."""
    path = os.path.join(folder, PROJECT_FILE)
    if not os.path.exists(path):
        return ()
    try:
        with open(path, encoding="utf-8") as handle:
            settings = config.parse_conf(handle.read(), os.path.expanduser("~"))
        return parse_younger(settings.get("ALLOW_YOUNGER") or "")
    except (OSError, ValueError, config.ConfigError, ProjectError) as error:
        raise Failure("%s cannot be used: %s" % (path, error), EXIT_USAGE) from None


def prepare_requirements(args):
    """The claw's one line: a plain venv made by the python that runs this, its requirements installed by the same
    rule. No project file is needed, and the venv may lie in the checkout."""
    for flag, given in (("--model", args.model), ("--conf", args.conf), ("--set", args.sets or None),
                        ("--tmpdir", args.tmpdir)):
        if given is not None:
            raise Failure("%s does not go with --requirements" % flag, EXIT_USAGE)
    requirements, venv = os.path.abspath(args.requirements), os.path.abspath(args.venv)
    if not os.path.isfile(requirements):
        raise Failure("the requirements file %s does not exist" % requirements, EXIT_USAGE)
    younger = read_younger(os.path.dirname(requirements))
    names = vet_requirements(requirements, excepted=excepted_names(younger))
    allowed_here = [(pin, why) for pin, why in younger if package_key(pin.partition("==")[0]) in names]
    others = [pin for pin, why in younger if (pin, why) not in allowed_here]
    if others:
        progress("not installed, as %s names no such package: %s" % (requirements, ", ".join(others)))
    younger = allowed_here
    python, _ = ensure_venv(venv, args.dry_run, this_python(), system=False)
    if args.dry_run:
        would_install(venv, requirements, younger)
    else:
        install(python, venv, requirements, younger)
    return EXIT_OK


def prepare(args):
    if (args.project is None) == (args.requirements is None):
        raise Failure("give --project or --requirements, one of the two", EXIT_USAGE)
    if args.requirements is not None:
        return prepare_requirements(args)
    checkout, venv = os.path.abspath(args.project), os.path.abspath(args.venv)
    model = os.path.abspath(args.model) if args.model is not None else None
    conf = os.path.abspath(args.conf) if args.conf is not None else None
    tmpdir = os.path.abspath(args.tmpdir) if args.tmpdir is not None else None
    if model is not None and ("\n" in model or "\r" in model):
        raise Failure("--model holds a line break, which one line of a config file cannot hold",
                      EXIT_USAGE)
    sets = parse_sets(args.sets)
    if is_inside(venv, checkout):
        raise Failure("--venv %s is inside the checkout %s; make the venv outside it (in a "
                      "connected checkout it would shadow the project's own .venv)"
                      % (args.venv, checkout), EXIT_USAGE)
    if tmpdir is not None and is_inside(tmpdir, checkout):
        raise Failure("--tmpdir %s is inside the checkout %s; make it outside it"
                      % (args.tmpdir, checkout), EXIT_USAGE)
    project, path = read_project(checkout)
    check_flags(project, path, model, conf, sets)
    requirements = os.path.join(checkout, project.requirements)
    if not os.path.isfile(requirements):
        raise Failure("the requirements file %s, named by REQUIREMENTS in %s, does not exist"
                      % (requirements, PROJECT_FILE), EXIT_USAGE)
    if not has_python(venv):
        vet_requirements(requirements, excepted=excepted_names(project.younger))    # refused before anything is made
    python, fresh = ensure_venv(venv, args.dry_run, shutil.which("python3"))
    ensure_packages(python, venv, requirements, project.imports, project.younger, args.dry_run, fresh)
    pairs = ([(project.model_setting, model)] if project.model_setting else []) + sets
    if pairs:
        ensure_conf(conf, pairs, args.dry_run)
    if tmpdir is not None:
        ensure_tmpdir(tmpdir, args.dry_run)
    problems = (model_problems(model, project.model_files, project.model_help)
                if model is not None else [])
    for problem in problems:
        progress(problem)
    # The venv and the config are good even when the model is missing, so the lines are printed
    # either way: the project's commands that need no model can run (Request 02, "Settled" 51).
    for line in export_lines(project.prefix, python, conf, tmpdir):
        print(line)
    return EXIT_FAILED if problems else EXIT_OK


def main(argv=None):
    args = parse(argv)
    try:
        return prepare(args)
    except Failure as failure:
        sys.stderr.write("%s: %s\n" % (PROG, failure))
        return failure.code
