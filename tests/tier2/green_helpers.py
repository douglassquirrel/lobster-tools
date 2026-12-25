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
import subprocess
from xml.sax.saxutils import quoteattr

MARK = '@pytest.mark.xfail(strict=True, reason="waiting for the code")\n'


class Toy:
    """What green.py uses of `subprocess`, and the state behind it."""
    DEVNULL, STDOUT, PIPE = subprocess.DEVNULL, subprocess.STDOUT, subprocess.PIPE

    def __init__(self, top):
        self.top, self.head, self.commits, self.calls = top, {}, [], []
        self.failing, self.lint, self.git_refuses, self.while_testing = set(), "", "", lambda: None

    def run(self, argv, cwd, stdout=None, **_):
        self.calls.append(argv)
        name = os.path.basename(argv[0])
        code, out = {"pytest": self.pytest, "ruff": self.ruff, "git": self.git}[name](argv[1:], pathlib.Path(cwd))
        if hasattr(stdout, "write"):
            stdout.write(out.encode("utf-8"))
        return subprocess.CompletedProcess(argv, code, out.encode("utf-8"), out.encode("utf-8") if code else b"")

    def ruff(self, args, cwd):
        assert (args, cwd) == (["check", "."], self.top)
        return (1, self.lint) if self.lint else (0, "All checks passed!\n")

    # git

    def disk(self):
        return {str(p.relative_to(self.top)): p.read_bytes() for p in self.top.rglob("*")
                if p.is_file() and p.relative_to(self.top).parts[0] not in (".git", ".venv")}

    def git(self, args, cwd):
        if args == ["rev-parse", "--show-toplevel"]:
            return (0, "%s\n" % self.top) if (self.top / ".git").exists() else (128, "fatal: not a git repository\n")
        if args == ["rev-parse", "--git-path", "commit-green"]:
            return 0, ".git/commit-green\n"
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
            disk, files = self.disk(), {}
            for path in args[6:]:
                files[path] = disk.get(path)
                if path in disk:
                    self.head[path] = disk[path]
                else:
                    del self.head[path]
            self.commits.append((args[4], files))
            return 0, ""
        raise AssertionError("git %r" % args)

    # pytest

    def pytest(self, args, cwd):
        assert cwd == self.top
        assert args[:5] == ["-q", "-p", "no:cacheprovider", "-o", "junit_family=xunit1"]
        report, named = args[5][len("--junitxml="):], [a for a in args[6:] if a != "--no-cov"]
        cases, unloadable = [], False
        for path in named:
            path, _, only = path.partition("::")
            text = (self.top / path).read_text("utf-8")
            if "nothing_there" in text:
                unloadable = True
                cases.append(("", path[:-3].replace("/", "."), path, None, "error", "collection failure"))
                continue
            for function, line in functions(text):
                if only in ("", function):
                    cases += self.outcomes(path, text, function, line)
        if unloadable:
            cases = [c for c in cases if c[4] == "error"]
        with contextlib.suppress(IndexError):
            self.while_testing()
        write_report(report, cases)
        bad = [c for c in cases if c[4] in ("failure", "error")]
        code = 2 if unloadable else 1 if bad else 0 if cases else 5
        return code, "".join("FAILED %s::%s - %s\n" % (c[2], c[1], c[5]) for c in bad) + "%d ran\n" % len(cases)

    def outcomes(self, path, text, function, line):
        """One case for a function, or two for one with `cases` in its name, as a parametrized test has."""
        waits = MARK.strip() in text.splitlines()[line].strip()
        names = [function + "[1]", function + "[2]"] if "cases" in function else [function]
        for name in names:
            fails = any(fnmatch.fnmatchcase(name.replace("[", "("), f.replace("[", "(")) for f in self.failing)
            kind, said = ("failure", "assert 1 == 2") if fails else ("", "")
            if waits:
                kind, said = ("xfail", "") if fails else ("failure", "[XPASS(strict)] waiting for the code")
            yield "tests.test_x", name, path, line, kind, said


def functions(text):
    """(name, line counted from 0 of its first decorator or def) of each test."""
    return [(node.name, min([d.lineno for d in node.decorator_list] + [node.lineno]) - 1)
            for node in ast.walk(ast.parse(text)) if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")]


def write_report(path, cases):
    lines = ['<?xml version="1.0" encoding="utf-8"?>\n<testsuites name="pytest tests"><testsuite name="pytest">']
    for classname, name, file, line, kind, said in cases:
        inside = {"": "", "xfail": '<skipped type="pytest.xfail" message="waiting for the code" />'}.get(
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
        from lobstertools import green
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
