"""Shared by commit-green's tests: a toy project in a scratch folder, whose git, pytest and ruff are stand-ins answered in the
test's own process. The toy pytest gives the exit code, the last lines and the junit file (xunit1) that pytest 8.4.2 gave when
tried (25 December 2026); test_green_real_pytest.py holds it to the real one."""
import ast
import contextlib
import fnmatch
import io
import json
import os
import pathlib
import re
import subprocess
from xml.sax.saxutils import quoteattr

MARK = '@pytest.mark.xfail(strict=True, reason="waiting for the code")\n'


class Toy:
    """What green.py uses of `subprocess`, and the state behind it."""
    DEVNULL, STDOUT, PIPE, TimeoutExpired = subprocess.DEVNULL, subprocess.STDOUT, subprocess.PIPE, subprocess.TimeoutExpired

    def __init__(self, top):
        self.top, self.head, self.commits, self.calls = top, {}, [], []
        self.git_paths = {}
        self.failing, self.lint, self.git_refuses, self.while_testing = set(), "", "", lambda: None
        self.in_setup, self.skipped, self.lint_warns, self.branch = set(), set(), "", "main"
        self.ends, self.reached, self.while_committing = [], None, lambda: None      # exit codes to give; how many tests are reached
        self.hook, self.after, self.ends_badly = lambda: None, lambda: None, ""     # before git reads the files; once it has committed
        self.stubborn, self.sent = False, []        # whether a program goes on after a signal; what was sent, and to whom
        self.dies_of = 2                            # how a pytest that a stop has reached ends

    def Popen(self, argv, **options):
        return Child(self, argv, options)

    def run(self, argv, cwd, stdout=None, **_):
        self.calls.append(argv)
        name = os.path.basename(argv[0])
        code, out = {"pytest": self.pytest, "ruff": self.ruff, "git": self.git}[name](argv[1:], pathlib.Path(cwd))
        if hasattr(stdout, "write"):
            stdout.write(out.encode("utf-8"))
        said, wrong = (b"", out.encode("utf-8")) if code and name == "git" else (out.encode("utf-8"), b"")
        return subprocess.CompletedProcess(argv, code, said, self.lint_warns.encode("utf-8") if name == "ruff" else wrong)

    def ruff(self, args, cwd):
        assert (args, cwd) == (["check", "."], self.top)
        return (1, self.lint) if self.lint else (0, "All checks passed!\n")

    # git

    def disk(self):
        return {str(p.relative_to(self.top)): p.read_bytes() for p in self.top.rglob("*")
                if p.is_file() and p.relative_to(self.top).parts[0] not in (".git", ".venv")}

    def git(self, args, cwd):
        args = [arg.removeprefix(":(literal)") for arg in args if arg != "--no-optional-locks"]
        if args == ["rev-parse", "--show-toplevel"]:
            return (0, "%s\n" % self.top) if (self.top / ".git").exists() else (128, "fatal: not a git repository\n")
        if args == ["rev-parse", "--git-path", "commit-green"]:
            return 0, ".git/commit-green\n"
        if args[:2] == ["rev-parse", "--git-path"] and len(args) == 3:
            assert cwd == self.top
            return 0, self.git_paths.get(args[2], ".git/" + args[2]) + "\n"
        if args == ["symbolic-ref", "--quiet", "--short", "HEAD"]:
            return (0, self.branch + "\n") if self.branch else (1, "")
        if args == ["cat-file", "-p", "HEAD"]:
            return 0, "tree x\nparent %040d\nauthor A <a@b.c> 1 +0000\n\n%s\n" % (len(self.commits) - 1, self.commits[-1][0])
        if args[:2] == ["cat-file", "-p"] and args[2].startswith("HEAD:"):
            text = self.head.get(args[2][len("HEAD:"):])
            return (128, "fatal: path does not exist in 'HEAD'\n") if text is None else (0, text.decode("utf-8"))
        if args == ["rev-parse", "--verify", "--quiet", "HEAD"]:
            return 0, "%040d\n" % len(self.commits)
        if args == ["diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--root", "HEAD"]:
            return 0, "".join(path + "\0" for path in sorted(self.commits[-1][1]))
        if args == ["rev-parse", "--short", "HEAD"]:
            return 0, "abc%04d\n" % len(self.commits)
        if args == ["status", "--porcelain=v1", "-z", "--untracked-files=all"]:
            disk = self.disk()
            return 0, "".join("%s %s\0" % ("??" if p not in self.head else " D" if p not in disk else " M", p)
                              for p in sorted(set(disk) | set(self.head)) if disk.get(p) != self.head.get(p))
        if args[:3] == ["add", "--intent-to-add", "--"]:
            return 0, ""
        if args[:4] == ["commit", "--quiet", "--only", "-m"] and args[5] == "--":
            if self.git_refuses:
                return 1, self.git_refuses
            self.hook()
            disk, files = self.disk(), {}
            for path in args[6:]:
                files[path] = disk.get(path)
                if path in disk:
                    self.head[path] = disk[path]
                else:
                    del self.head[path]
            self.commits.append((args[4], files))
            self.while_committing()
            self.after()
            if self.ends_badly:
                return 128, self.ends_badly
            return 0, ""
        raise AssertionError("git %r" % args)

    # pytest

    def pytest(self, args, cwd):
        assert cwd == self.top
        args = [a for a in args if a != "--maxfail=0"]          # whatever the project's own settings ask; it makes no difference here
        assert args[:5] == ["-q", "-p", "no:cacheprovider", "-o", "junit_family=xunit1"]
        report, named = args[5][len("--junitxml="):], [a for a in args[6:] if a != "--no-cov"]
        cases, unloadable = [], False
        for path in named:
            path, _, only = path.partition("::")
            text = (self.top / path).read_text("utf-8-sig")
            if "nothing_there" in text:
                unloadable = True
                cases.append(("", path[:-3].replace("/", "."), path, None, "error", "collection failure"))
                continue
            for owner, function, line in functions(text):
                full = "::".join([*owner, function])
                if only == "" or full == only or full.startswith(only + "::"):
                    cases += self.outcomes(".".join([path[:-3].replace("/", "."), *owner]), path, text, function, line)
        if unloadable:
            cases = [c for c in cases if c[4] == "error"]
        cases = cases[:self.reached]
        with contextlib.suppress(IndexError):
            self.while_testing()
        write_report(report, cases)
        bad = [c for c in cases if c[4] in ("failure", "error")]
        code = 2 if unloadable else 1 if bad else 0 if cases else 5
        if self.ends:
            code = self.ends.pop(0) or code
        return code, "".join("FAILED %s::%s - %s\n" % (c[2], c[1], c[5]) for c in bad) + "%d ran\n" % len(cases)

    def outcomes(self, owner, path, text, function, line):
        """One case for a function, or two for one with `cases` in its name, as a parametrized test has."""
        reason = re.match(r'\s*@pytest\.mark\.xfail\(strict=True, reason="(.*?)"', text.splitlines()[line])
        waits = reason.group(1) if reason else ""
        names = [function + "[1]", function + "[2]"] if "cases" in function else [function]
        for name in names:
            fails = any(fnmatch.fnmatchcase(name.replace("[", "("), f.replace("[", "(")) for f in self.failing)
            kind, said = ("failure", "assert 1 == 2") if fails else ("", "")
            if waits:
                kind, said = ("xfail", waits) if fails else ("failure", "[XPASS(strict)] " + waits)
            if function in self.in_setup:
                kind, said = ("xfail", waits) if waits else ("error", 'failed on setup with "NameError: x"')
            if function in self.skipped:
                kind, said = "skipped", "not on a Mac"
            yield owner, name, path, line, kind, said


class Child:
    """A program started: it does its work when it is waited for the first time."""

    def __init__(self, toy, argv, options):
        self.toy, self.argv, self.options, self.name = toy, argv, options, os.path.basename(argv[0])
        self.returncode, self.begun = None, False

    def communicate(self, timeout=None):
        if not self.begun:
            self.begun = True
            done = self.toy.run(self.argv, **self.options)
            self.returncode = done.returncode
            return done.stdout, done.stderr
        if self.toy.stubborn and self.returncode is None:
            raise subprocess.TimeoutExpired(self.argv, timeout)
        self.returncode = self.toy.dies_of if self.returncode is None else self.returncode
        return b"", b""

    def send_signal(self, signum):
        self.toy.sent.append((self.name, signum))

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9
        self.toy.sent.append((self.name, "kill"))


def functions(text):
    """(the classes it is in, name, line counted from 0 of its first decorator or def) of each test."""
    def inside(node, owner):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                yield from inside(child, [*owner, child.name])
            elif isinstance(child, ast.FunctionDef) and child.name.startswith("test_"):
                yield owner, child.name, min([d.lineno for d in child.decorator_list] + [child.lineno]) - 1
    return list(inside(ast.parse(text), []))


def write_report(path, cases):
    lines = ['<?xml version="1.0" encoding="utf-8"?>\n<testsuites name="pytest tests"><testsuite name="pytest">']
    for classname, name, file, line, kind, said in cases:
        inside = {"": "", "skipped": '<skipped type="pytest.skip" message=%s />' % quoteattr(said), "xfail": '<skipped type="pytest.xfail" message=%s />' % quoteattr(said)}.get(
            kind, "<%s message=%s>more</%s>" % (kind, quoteattr(said), kind))
        lines.append("<testcase classname=%s name=%s file=%s%s time=\"0.0\">%s</testcase>" % (
            quoteattr(classname), quoteattr(name), quoteattr(file), "" if line is None else ' line="%d"' % line, inside))
    pathlib.Path(path).write_text("".join(lines) + "</testsuite></testsuites>", "utf-8")


class Den:
    """The toy project: code.py and tests/test_x.py, both committed."""

    def __init__(self, tmp_path, monkeypatch):
        self.top = tmp_path / "den"
        for folder in (".git", ".venv/bin", "tests"):
            (self.top / folder).mkdir(parents=True)
        for name in ("pytest", "ruff"):
            (self.top / ".venv" / "bin" / name).write_text("")
        (self.top / "pyproject.toml").write_text('addopts = "--cov=den"\n')
        self.toy = Toy(self.top)
        self.write("code.py", "def f():\n    return 1\n")
        self.write("tests/test_x.py", "import pytest\n\n\ndef test_old():\n    pass\n")
        self.toy.head = self.toy.disk()
        from lobstertools import green, whole
        monkeypatch.setattr(whole, "FULL", None)        # the drive's own flush: some 10 ms a time
        self.main = green.main
        monkeypatch.setattr(green, "subprocess", self.toy)
        monkeypatch.chdir(self.top)

    def write(self, path, text):
        (self.top / path).write_text(text, "utf-8")

    def read(self, path):
        return (self.top / path).read_text("utf-8")

    def run(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = self.main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def snapshot(self):
        return json.dumps({k: v.decode("utf-8") for k, v in self.toy.disk().items()}, sort_keys=True)


def full_disk():
    raise OSError(28, "No space left on device")


def at_second_writing(monkeypatch, path, act):
    """ACT as PATH is written the second time: as it is put back."""
    replace, times = os.replace, []

    def replacing(one, other):
        if os.path.realpath(other) == os.path.realpath(path):
            times.append(one)
            if len(times) == 2:
                act()
        replace(one, other)

    monkeypatch.setattr("os.replace", replacing)
