"""The stand-in pytest of commit-green's tests, held to the real one: the same file gives the same cases."""
import io
import os
import pathlib
import subprocess
import sys

import pytest
from green_helpers import MARK, Toy

FILE = ("import pytest\n\n\ndef test_passes():\n    pass\n\n\n@pytest.mark.usefixtures()\ndef test_fails():\n    assert 1 == 2\n\n\n"
        '@pytest.mark.parametrize("n", [1, 2])\ndef test_cases(n):\n    if n == 2:\n        assert 1 == 2\n\n\n' + MARK +
        "def test_waits():\n    assert 1 == 2\n\n\n" + MARK + "def test_early():\n    pass\n\n\n"
        "class TestIt:\n    def test_inside(self):\n        assert 1 == 2\n")


@pytest.mark.parametrize("text", [FILE, "import nothing_there\n\n\ndef test_a():\n    pass\n", "x = 1\n"],
                         ids=["each outcome", "cannot be loaded", "no test"])
def test_the_stand_in_reports_as_the_real_one_does(tmp_path, monkeypatch, text):
    from lobstertools import green
    top = pathlib.Path(os.path.realpath(tmp_path))
    (top / "tests").mkdir()
    (top / "tests" / "test_x.py").write_text(text)
    options = [*green.PYTEST, "--junitxml=%s/real.xml", "tests/test_x.py"]
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    real = subprocess.run([sys.executable, "-m", "pytest"] + [o.replace("%s", str(top)) for o in options], cwd=str(top),
                          check=False, capture_output=True)
    toy = Toy(top)
    toy.failing = {"test_fails", "test_cases[2]", "test_waits", "test_inside"}
    code, _ = toy.pytest([o.replace("%s/real", str(top / "toy")) for o in options], top)
    assert code == real.returncode
    assert sorted(green.cases_of(str(top / "toy.xml"))) == sorted(green.cases_of(str(top / "real.xml")))


@pytest.mark.parametrize("fails", [False, True])
def test_the_real_pytest_writes_its_report_into_the_pipe_and_to_no_file(tmp_path, monkeypatch, fails):
    """The pipe is handed on to a real program, and what a test prints reaches no file."""
    from lobstertools import green
    top = pathlib.Path(os.path.realpath(tmp_path))
    (top / "tests").mkdir()
    (top / "tests" / "test_x.py").write_text(
        'def test_x():\n    print("".join(["invented-", "value"]))\n    assert %s\n' % (not fails))
    (top / ".venv" / "bin").mkdir(parents=True)
    (top / ".venv" / "bin" / "pytest").symlink_to(os.path.join(os.path.dirname(sys.executable), "pytest"))
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    with green.report_pipe() as (writing, given), open(os.devnull, "wb") as nowhere:
        argv = [str(top / ".venv" / "bin" / "pytest"), *green.PYTEST, "--junitxml=/dev/fd/%d" % writing, "tests/test_x.py"]
        code, _ = green.start(argv, str(top), nowhere, (writing,))
        report = given()
    assert code == int(fails)
    assert [(case.function, case.outcome) for case in green.cases_of(io.BytesIO(report))] == [
        ("test_x", green.FAILED if fails else green.PASSED)]
    assert not [path for path in top.rglob("*") if path.is_file() and b"invented-value" in path.read_bytes()]
