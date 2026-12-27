"""near-tests: the test files, or the commands, that a change concerns (PLAN.md "`near-tests`").

It reads the project's Python files with `ast` and follows two kinds of link from file to file: an import, and a name (a string
that ends in the name of a file of the project: a stand-in, a command a test starts, a file copied to a server). It runs nothing
of the project's and writes nothing; git is asked through check.run_git, which has reading verbs only."""
import ast
import collections
import os
import platform
import re
import shlex
import sys
import sysconfig
import warnings
from contextlib import redirect_stdout
from functools import partial

from lobstertools import check, conftests, once
from lobstertools.order import is_test

PROG = "near-tests"
EXIT_OK, EXIT_USAGE, EXIT_MISSING = 0, 2, 3
NO_TEST = "no-test-is-concerned"        # no file has this name, so pytest stops at it
MODULE = re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*")
PYTHON = re.compile(r"python(?:\d+(?:\.\d+)?)?")
PYTHON_OPTION = re.compile(r"-[bBdEhiIOPqRsSuvx]*(?:(?P<valued>[mWX])(?P<rest>.*))?(?<!-)")
PYTEST_SETTINGS = {"pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg"}
FOLDER_NEEDED = {"conftest.py", "__init__.py"}      # names so many files have that a string links by one only with a folder
ONE_COMMIT = re.compile(r"(?!-)(?!.*\.\.)\S+")
MOST_NAMED = 10
ALL_OF = "all of "      # a conftest imported as a module, beside the conftest itself, which only says that it has changed
NOT_SEEN = ("not seen: a %s that reaches the change by a name put together as it runs, through a program that is "
            "not Python, through Python code given with -c or after a -m it cannot read, or by reading a whole folder")

Links = collections.namedtuple("Links", "imports names")


class Failure(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


# What one file's text leads to, on names alone

def standard_modules():
    """The names of Python's own modules, which a project's file of the same name does not answer to."""
    folder = sysconfig.get_path("stdlib")
    found = set(sys.builtin_module_names)
    for place in (folder, os.path.join(folder, "lib-dynload")):
        if os.path.isdir(place):
            found.update(entry.split(".")[0] for entry in os.listdir(place))
    return found


def module_word(args):
    """The word that names the module in ARGS, a Python command's; None if it runs none, or if it cannot be told (a script or -c
    comes first, an option is not known, or a word before it is put together as the program runs)."""
    valued = False      # the word to come is the value of an option before it
    for at, word in enumerate(args[1:], 1):
        if not isinstance(word, str):
            return None
        if valued:
            valued = False
            continue
        option = PYTHON_OPTION.fullmatch(word)
        if not option:
            return None
        letter, rest = option.group("valued"), option.group("rest")
        if letter == "m":
            return rest or (args[at + 1] if at + 1 < len(args) else None)
        valued = letter is not None and not rest
    return None


def module_command(command):
    """The module of a literal Python command, from a string or a list or tuple of arguments."""
    if isinstance(command, ast.Constant):
        if "python" not in command.value:
            return None
        try:
            args = shlex.split(command.value)
        except ValueError:
            return None
    else:
        args = [item.value if isinstance(item, ast.Constant) else None for item in command.elts]
        if command.elts and isinstance(command.elts[0], ast.Attribute):
            executable = command.elts[0]
            if isinstance(executable.value, ast.Name) and executable.value.id == "sys" and executable.attr == "executable":
                args[0] = "python"
    if not (args and isinstance(args[0], str) and PYTHON.fullmatch(os.path.basename(args[0]))):
        return None
    module = module_word(args)
    return module.split(".") + ["__main__"] if isinstance(module, str) and MODULE.fullmatch(module) else None


def wanted(tree):
    """Imports and module commands, dotted strings, all strings, and strings used as parts of paths."""
    imports, dotted, strings, path_parts = [], [], [], set()
    joins, by_name = set(), []      # what `join` of os.path is called here; (what is called, its arguments) of each call by a name
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports += [(0, alias.name.split(".")) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module.split(".") if node.module else []
            imports += [(node.level, module + ([] if alias.name == "*" else [alias.name])) for alias in node.names]
            if node.module in ("os.path", "posixpath") and not node.level:
                joins.update(alias.asname or alias.name for alias in node.names if alias.name == "join")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                by_name.append((node.func.id, node.args))
            called = getattr(node.func, "attr", getattr(node.func, "id", None))
            first = node.args[0] if node.args else None
            if called in ("import_module", "__import__") and isinstance(getattr(first, "value", None), str):
                imports.append((0, first.value.split(".")))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            strings.append(node.value)
            if "." in node.value and MODULE.fullmatch(node.value) and not node.value.endswith(".py"):
                dotted.append(node.value.split("."))
            command = module_command(node)
            if command:
                imports.append((0, command))
        elif isinstance(node, (ast.List, ast.Tuple)):
            command = module_command(node)
            if command:
                imports.append((0, command))
        for part in ([node.left, node.right] if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) else
                     node.args if isinstance(node, ast.Call) and getattr(node.func, "attr", None) in ("join", "joinpath") else []):
            path_parts.add(getattr(part, "value", None))
    path_parts.update(getattr(part, "value", None) for called, parts in by_name if called in joins for part in parts)
    return imports, dotted, strings, path_parts


def above(path):
    """The folders PATH is in, the nearest first and the project's own ("") last."""
    folder, found = os.path.dirname(path), []
    while folder:
        found.append(folder)
        folder = os.path.dirname(folder)
    return found + [""]


def in_tests(path):
    return is_test(path) or "tests" in path.split("/")[:-1]


def is_document(path):
    return "/" not in path and path.endswith(".md")


class Files:
    """The project's files by name: which of them a module's name, or a string, stands for."""

    def __init__(self, paths):
        self.paths = set(paths)
        self.standard = standard_modules()
        self.called, self.holding = collections.defaultdict(set), collections.defaultdict(set)
        for path in self.paths:
            folder, name = os.path.split(path)
            if not is_document(path):       # tests write a README.md of their own: a string is no sign of this one
                self.called[name].add(path)
            if name.endswith(".py"):
                for parent in above(path)[:-1]:
                    self.holding[os.path.basename(parent)].add(os.path.dirname(parent))
            if name.endswith(".py") and not (name == "__init__.py" and folder):
                self.holding[name[:-3]].add(folder)

    def loaded(self, folder, parts):
        """The files that importing PARTS from FOLDER loads: each package's __init__.py on the way, and the module."""
        found = []
        for part in parts:
            folder = os.path.join(folder, part)
            if os.path.join(folder, "__init__.py") in self.paths:
                found.append(os.path.join(folder, "__init__.py"))
            elif folder + ".py" in self.paths:
                return found + [folder + ".py"]
        return found

    def absolute(self, path, parts, anywhere=True):
        """The files that `import PARTS` in PATH loads. A folder that is no package may be where Python looks; so may any other
        (a test's settings, a file run where it was copied to), but there Python's own modules come first."""
        for folder in above(path):
            if not folder or os.path.join(folder, "__init__.py") not in self.paths:
                found = self.loaded(folder, parts)
                if found:
                    return found
        if not anywhere or parts[0] in self.standard:
            return []
        beside = self.loaded(os.path.dirname(path), parts)
        return beside or [file for folder in sorted(self.holding[parts[0]]) for file in self.loaded(folder, parts)]

    def imported(self, path, level, parts):
        if not level:
            return self.absolute(path, parts)
        folder = (above(path) + [""] * level)[level - 1]
        return self.loaded(folder, parts) + [os.path.join(folder, "__init__.py")]

    def handed_autouse(self, path, fixtures, node):
        """The names by which the `from` import NODE of PATH takes autouse fixtures of FIXTURES ({file: names})."""
        module = node.module.split(".") if node.module else []
        found = set()
        for source in self.imported(path, node.level, module):
            stem = os.path.basename(source)[:-3]
            if stem == "__init__":
                stem = os.path.basename(os.path.dirname(source))
            if not module or stem == module[-1]:
                theirs = fixtures.get(source, set())
                for alias in node.names:
                    if alias.name == "*":
                        found |= theirs
                    elif alias.name in theirs:
                        found.add(alias.asname or alias.name)
        return found

    def imports_autouse(self, path, fixtures, node):
        return bool(self.handed_autouse(path, fixtures, node))

    def handed_on(self, fixtures, froms):
        """Add to FIXTURES what one file takes from another's and so hands on. FROMS: {file: its `from` imports}."""
        more = True
        while more:
            more = False
            known = set().union(*fixtures.values())
            for path, nodes in froms.items():
                for node in nodes:
                    if any(alias.name == "*" or alias.name in known for alias in node.names):
                        new = self.handed_autouse(path, fixtures, node) - fixtures.get(path, set())
                        if new:
                            fixtures.setdefault(path, set()).update(new)
                            more = True

    def links(self, path, tree):
        """The Links of PATH, whose text is TREE."""
        imports, dotted, strings, path_parts = wanted(tree)
        if os.path.basename(path) == "conftest.py":
            imports.extend((0, name.split(".")) for name in conftests.plugins(tree) if MODULE.fullmatch(name))
        found = set()
        for level, parts in imports:
            found.update(self.imported(path, level, parts))
        for parts in dotted:
            found.update(self.absolute(path, parts, anywhere=False))
        names = set()
        for text in strings:       # outside the tests a bare word, "card" say, is hardly ever a file: there it counts in a path alone
            if not (in_tests(path) or text in path_parts or "/" in text or "." in text):
                continue
            last = text.rsplit("/", 1)[-1]
            named = self.called.get(last, set())
            if last in FOLDER_NEEDED:
                given = os.path.normpath(text)
                named = {other for other in named if "/" in given and (other == given or other.endswith("/" + given))}
            names |= named
        return Links((found & self.paths) - {path}, names - {path})

    def around(self, path):
        """What pytest loads with the test file PATH: the conftest.py and __init__.py of each folder it is in."""
        return {os.path.join(folder, name) for folder in above(path) for name in ("conftest.py", "__init__.py")} & self.paths


def reached(starts, links):
    """STARTS, and every file LINKS ({file: files}) lead to from them."""
    found, waiting = set(), list(starts)
    while waiting:
        file = waiting.pop()
        if file not in found:
            found.add(file)
            waiting += links.get(file, ())
    return found


def backwards(links):
    found = collections.defaultdict(set)
    for file, others in links.items():
        for other in others:
            found[other].add(file)
    return found


# The project

class Project:
    def __init__(self):
        self.here = os.getcwd()
        self.top = self.here
        while not os.path.exists(os.path.join(self.top, ".git")):
            if self.top == os.path.dirname(self.top):
                raise Failure(EXIT_MISSING, "%s is in no git repository" % self.here)
            self.top = os.path.dirname(self.top)
        self.uncommitted = [entry[3:] for entry in
                            self.git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")]
        listed = self.git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
        self.there = {path for path in listed if os.path.isfile(self.full(path))}
        self.paths = self.there | set(listed) | set(self.uncommitted)
        self.unread = {}                # {path: why} of what should be Python and cannot be read as it
        self.python = set()             # the files links() read as Python

    def git(self, *args, refused=None):
        """What git answers, cut at its NULs; REFUSED: what is said, with exit 2, when git refuses."""
        try:
            code, out, error = check.run_git(self.top, args)
        except check.NoGit:
            raise Failure(EXIT_MISSING, "git is not there to say what changed") from None
        except check.GitSilent:
            raise Failure(EXIT_MISSING, "git did not answer in %d seconds" % check.GIT_TIMEOUT) from None
        if code:
            raise Failure(EXIT_USAGE if refused else EXIT_MISSING, "%s: %s" % (refused or "git cannot say what changed", error))
        return [entry for entry in out.decode("utf-8", "backslashreplace").split("\0") if entry]

    def full(self, path):
        return os.path.join(self.top, path)

    def path(self, given):
        """GIVEN, as typed in the folder we are in, as a path from the project's top."""
        folder, name = os.path.split(os.path.normpath(os.path.join(self.here, given)))
        return os.path.relpath(os.path.join(os.path.realpath(folder), name), self.top)

    def seen(self, path):
        """PATH as it is typed in the folder we are in."""
        return os.path.relpath(self.full(path), self.here)

    def since(self, commit):
        """What differs from COMMIT, or may: a file changed and changed back is among them."""
        if not ONE_COMMIT.fullmatch(commit):
            raise Failure(EXIT_USAGE, "--since takes one commit, not %r" % commit)
        committed = self.git("log", "--no-show-signature", "--format=", "--name-only", "-z", "--no-renames", "-m", commit + "...HEAD", "--",
                             refused="git knows no commit %s" % commit)
        self.paths |= set(committed)
        return set(committed) | set(self.uncommitted)

    def given(self, names):
        for name in names:
            if self.path(name) not in self.paths:
                raise Failure(EXIT_USAGE, "%s is no file of this project that git lists" % name)
        return {self.path(name) for name in names}

    def under(self, names):
        """The files that NAMES, files and folders, stand for."""
        found = set()
        for name in names:
            path = self.path(name)
            inside = {file for file in self.paths if path in (file, ".") or file.startswith(path + "/")}
            if not inside:
                raise Failure(EXIT_USAGE, "%s is no file or folder of this project that git lists" % name)
            found |= inside
        return found

    def first_line(self, path):
        with open(self.full(path), "rb") as handle:
            return handle.readline(200)

    def is_python(self, path):
        if "." in os.path.basename(path):
            return path.endswith(".py")
        first = self.first_line(path)
        return first.startswith(b"#!") and b"python" in first

    def tree(self, path):
        with open(self.full(path), "rb") as handle:
            text = handle.read()
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")         # another project's odd escapes are not ours to speak of
                return ast.parse(text)
        except (SyntaxError, ValueError, RecursionError) as error:
            self.unread[path] = str(error)
            return ast.parse("")

    def links(self, for_tests=False):
        """({file: files} by import alone, {file: files} by import and by name)."""
        files, imports, both = Files(self.paths), {}, {}
        shared, mentioned, fixtures, froms = {}, {}, {}, {}
        conftest_folders = {os.path.dirname(path) for path in self.there if os.path.basename(path) == "conftest.py"}
        for path in sorted(self.there):
            if self.is_python(path):
                tree = self.tree(path)
                found = files.links(path, tree)
                imports[path], both[path] = found.imports, found.imports | found.names
                if for_tests:
                    autouse = conftests.autouse_fixtures(tree)
                    if autouse:
                        fixtures[path] = autouse
                    froms[path] = [node for node in tree.body if isinstance(node, ast.ImportFrom)]
                    if os.path.basename(path) == "conftest.py":
                        shared[path] = tree
                    elif any(path.startswith(folder) for folder in conftest_folders):
                        mentioned[path] = conftests.mentions(tree)
        self.python = set(imports)          # what was read as Python: a link below does not make its file one of these
        pointed = self.pointed()
        for path, target in pointed.items():
            if path in self.python:             # to load the link is to load what it points at; a link to data is only named
                imports[path].add(target)
            both.setdefault(path, set()).add(target)
        if for_tests:
            if fixtures:
                files.handed_on(fixtures, froms)
            for path in (reached(shared, both) - set(shared) - set(mentioned)) & self.python:    # a helper kept elsewhere
                mentioned[path] = conftests.mentions(self.tree(path))
            self.test_links(files, imports, both, shared, mentioned, fixtures, pointed)
        return imports, both

    def pointed(self):
        """{link: the file of this project that it points at}. A linked folder is said to be passed over."""
        top, found = os.path.realpath(self.top), {}
        for path in sorted(self.paths):
            full = self.full(path)
            if not os.path.islink(full):
                continue
            if os.path.isdir(full):
                say("%s is a link to a folder: what is under it is not followed" % self.seen(path))
            else:
                target = os.path.relpath(os.path.realpath(full), top)
                if path in self.there and target in self.there:
                    found[path] = target
        return found

    def test_links(self, files, imports, both, shared, mentioned, fixtures, pointed):
        statements = {path: conftests.statements(tree, partial(self.led_to, files, path, shared),
                                                partial(files.imports_autouse, path, fixtures))
                      for path, tree in shared.items()}
        for path, links in both.items():
            if path in shared:
                continue
            if is_test(path):       # of a conftest it has what it uses; and a change to the conftest itself concerns it
                around = files.around(path)
                given = conftests.given(path, [statements[one] for one in sorted(around & shared.keys())], mentioned, both)
                external = (imports[path] & shared.keys()) - around
                behind = {pointed[one] for one in around if one in pointed}     # a conftest that is a link
                both[path] = (links - shared.keys()) | around | behind | given | external | {ALL_OF + one for one in external}
            else:                   # it imports the conftest as a module: all of it
                both[path] = links | {ALL_OF + one for one in links & shared.keys()}
        for path in shared:
            both[ALL_OF + path] = both[path] | {ALL_OF + one for one in imports[path] & shared.keys()}
            both[path] = set()

    @staticmethod
    def led_to(files, path, shared, node):
        found = files.links(path, node)
        return found.imports | found.names | {ALL_OF + one for one in found.imports & shared.keys()}

    def commands(self):
        """The programs at the project's top: files marked as executable that say what runs them."""
        return [path for path in sorted(self.there) if "/" not in path and os.access(self.full(path), os.X_OK)
                and self.first_line(path).startswith(b"#!")]


# The two answers

def say(text):
    sys.stderr.write("%s: %s\n" % (PROG, text))


def say_unread(project, starts, both):
    """Name each file that could not be read, if one of STARTS leads to it."""
    leads = reached(starts, both)
    for path in sorted(set(project.unread) & leads):
        say("%s cannot be read as Python, so it counts as changed: %s (read by Python %s)"
            % (project.seen(path), project.unread[path], platform.python_version()))


def summary(project, tests, changed, near, back):
    """How many test files are named of how many; those there only because a file cannot be read are counted apart."""
    direct = tests & reached(changed, back)
    only = near - direct
    apart = ""
    if only:
        because = [project.seen(path) for path in sorted(project.unread) if only & reached([path], back)]
        apart = "; %d more only because %s cannot be read as Python %s" % (len(only), ", ".join(because), platform.python_version())
    return "%d of %s%s; %d left out" % (len(direct), check.plural(len(tests), "test file"), apart, len(tests) - len(near))


def tests_near(project, changed, for_pytest):
    """Print the test files that lead to CHANGED; the reason, when there is none."""
    _, both = project.links(for_tests=True)
    back = backwards(both)
    tests = {path for path in project.there if is_test(path)}
    near = tests & reached(changed | set(project.unread), back)
    say_unread(project, tests, both)
    for path in sorted(near):
        print(project.seen(path))
    for path in sorted(near):
        if for_pytest and any(letter.isspace() for letter in project.seen(path)):
            say("%s has a space or a line break in its name: $(near-tests --for-pytest) splits it, so give it to pytest by itself"
                % project.seen(path))
    say(summary(project, tests, changed, near, back))
    alone = sorted((path for path in changed if not tests & reached([path], back)), key=lambda path: (is_document(path), path))
    if alone:
        more = len(alone) - MOST_NAMED
        say("no test leads to %s%s%s" % (
            ", ".join(project.seen(path) for path in alone[:MOST_NAMED]), " and %d more" % more if more > 0 else "",
            " (a document at the top of the project is not looked for)" if is_document(alone[-1]) else ""))
    for path in sorted(changed):
        if os.path.basename(path) in PYTEST_SETTINGS:
            say("%s may concern every test" % project.seen(path))
    say(NOT_SEEN % "test" + ". The whole suite still has to run.")
    if not near:
        no_test("no test leads to what changed", for_pytest)


def print_missing_test():
    """Give pytest one argument that cannot collect tests, even if the usual name exists."""
    path = NO_TEST
    while os.path.lexists(path):
        path += "-none"
    print(path)


def no_test(why, for_pytest):
    if for_pytest:
        say(why + ", so there is no test to name: pytest is given a file that is not there, so that it stops and does not run "
            "the whole suite")
        print_missing_test()
    else:
        say(why + ", so there is no test to name. Given no file, pytest runs the whole suite: --for-pytest prevents it")


def server_near(project, sources, on_server, imports, both):
    loads, leads = reached(on_server, imports), reached(on_server, both)
    for path in sorted(sources & loads):
        print("%-8s %s" % ("server", project.seen(path)))
    for path in sorted(sources & (leads - loads)):
        print("server names %s" % project.seen(path))
    unread = (leads - project.python) | (leads & project.unread.keys())
    for path in sorted(unread):
        reason = project.unread.get(path, "not Python" if path in project.there else "file is missing")
        say("server: cannot follow %s: %s" % (project.seen(path), reason))
    if not (sources & leads or unread):
        say("nothing the server loads has changed: its copy need not follow")


def commands_near(project, changed, on_server, nothing):
    """Print each command with whether it loads CHANGED, and what of CHANGED the files ON_SERVER load."""
    commands = project.commands()
    if not commands:
        say("no command at the top of the project")
    elif changed:
        say("%s looked at" % check.plural(len(commands), "command"))
    if not changed:
        say(nothing)
        if on_server:
            imports, both = project.links()
            server_near(project, set(project.unread), on_server, imports, both)
            say(NOT_SEEN % "command")
        return
    imports, both = project.links()
    sources = changed | set(project.unread)
    load, lead = reached(sources, backwards(imports)), reached(sources, backwards(both))
    say_unread(project, commands, both)
    lines = []
    for path in commands:
        readable = path in project.python
        kind = "loads" if path in load else "names" if path in lead else "neither" if readable else "unread"
        lines.append((("loads", "names", "neither", "unread").index(kind), "%-8s %s" % (kind, project.seen(path))))
        if kind == "unread":
            say("%s is not Python, so what it loads is not known" % project.seen(path))
    for _, line in sorted(lines):
        print(line)
    if on_server:
        server_near(project, sources, on_server, imports, both)
    say(NOT_SEEN % "command")


# The command line

def parse(argv):
    parser = once.Parser(
        prog=PROG, usage="%(prog)s [-h] [--for-pytest] [--since COMMIT | FILE...]\n"
        "       %(prog)s [-h] --commands [--server PATH]... [--since COMMIT | FILE...]",
        description="Print the test files that a change concerns, one a line: those that lead to a changed file by their imports, "
                    "or by naming a file, through the project's other files too. With --commands, say of each command of the "
                    "project whether it can load what changed. It reads, and runs nothing of the project's. It cannot see "
                    "everything: the whole suite still has to run.")
    parser.add_argument("--since", metavar="COMMIT", help="what changed since COMMIT, committed or not (default: what is not committed)")
    parser.add_argument("--for-pytest", action="store_true",
                        help="for `pytest $(near-tests --for-pytest)`: if there is no test to name or the command cannot answer, "
                             "print a name pytest does not find")
    parser.add_argument("--commands", action="store_true", help="the commands at the top of the project, not the tests")
    parser.add_argument("--server", action="append", default=[], metavar="PATH",
                        help="with --commands: a file or folder copied to a server; name changes it imports or names")
    parser.add_argument("files", nargs="*", metavar="FILE", help="take these as what changed, without asking git what changed")
    args = parser.parse_args(argv)
    if args.since is not None and args.files:
        raise Failure(EXIT_USAGE, "give either --since or files, not both")
    if args.server and not args.commands:
        raise Failure(EXIT_USAGE, "--server goes with --commands")
    if args.for_pytest and args.commands:
        raise Failure(EXIT_USAGE, "--for-pytest goes without --commands")
    return args


def answer(args):
    project = Project()
    if args.files:
        changed = project.given(args.files)
    else:
        changed = set(project.uncommitted) if args.since is None else project.since(args.since)
    on_server = project.under(args.server)
    nothing = "nothing has changed since %s" % (args.since or "the last commit")
    if args.commands:
        commands_near(project, changed, on_server, nothing)
    elif changed:
        tests_near(project, changed, args.for_pytest)
    else:
        no_test(nothing, args.for_pytest)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    for_pytest = "--for-pytest" in argv
    answered = False
    try:
        if for_pytest:
            with redirect_stdout(sys.stderr):    # argparse help is not a pytest argument
                args = parse(argv)
        else:
            args = parse(argv)
        answer(args)
        answered = True
        return EXIT_OK
    except Failure as failure:
        say(failure)
        return failure.code
    except OSError as error:
        say("%s: %s" % (error.filename or "the project", error.strerror or error))
        return EXIT_MISSING
    finally:
        if for_pytest and not answered:
            print_missing_test()
