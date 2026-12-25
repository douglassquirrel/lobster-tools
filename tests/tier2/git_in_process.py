"""The stand-in git answered in the test's own process. check.run_git runs as it is; only the start of the program is
taken over, and only when `git` on the PATH it gives is the stand-in and does not hang. In every other case (no git
there, a git that hangs, a test marked git_program) the program is really started. Starting one costs a new Python each
time, and session-check asks git up to ten questions a run."""
import importlib.machinery
import importlib.util
import os
import pathlib
import shutil
import subprocess

STUB = pathlib.Path(__file__).resolve().parents[1] / "stubs" / "gitstub"
_loader = importlib.machinery.SourceFileLoader("gitstub", str(STUB))
gitstub = importlib.util.module_from_spec(importlib.util.spec_from_loader("gitstub", _loader))
_loader.exec_module(gitstub)


class InProcess:
    """What check.py uses of `subprocess`."""
    DEVNULL, TimeoutExpired = subprocess.DEVNULL, subprocess.TimeoutExpired

    @staticmethod
    def run(argv, **options):
        env = options["env"]
        found = shutil.which(argv[0], path=env.get("PATH"))
        said = gitstub.HANGS
        if found and os.path.realpath(found) == str(STUB):
            said = gitstub.answer(argv[1:], gitstub.spec())
        if said == gitstub.HANGS:
            return subprocess.run(argv, **options)      # noqa: PLW1510  (check is among the options)
        gitstub.record(argv[1:], env.get("GIT_OPTIONAL_LOCKS"))
        code, output, error = said
        return subprocess.CompletedProcess(argv, code, output.encode("utf-8", "surrogateescape"),
                                           error.encode("utf-8", "surrogateescape"))


def answer_in_process(request, monkeypatch):
    """For a fixture that puts the stand-in on PATH: answer it here, unless the test is marked git_program."""
    from lobstertools import check
    if request.node.get_closest_marker("git_program") is None:
        monkeypatch.setattr(check, "subprocess", InProcess)
