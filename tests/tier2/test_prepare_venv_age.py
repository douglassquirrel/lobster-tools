"""prepare-venv installs nothing that is younger than seven days, and says so of a venv left half-made (gardener's Requests
115 and 112; PLAN.md). The stand-in tests/stubs/python3; no pip, no index, no network."""
# ruff: noqa: F811  (the tests take the fixture scene by the name it is imported under)
import calendar
import os
import shlex

import pytest
from test_prepare_venv import PACKAGES_ONLY, run, scene  # noqa: F401  (a fixture)

from lobstertools import prepare

INDEX = "https://pypi.org/simple"
NOW = calendar.timegm((2026, 12, 28, 7, 30, 0))
CUTOFF = "2026-12-21T07:30:00Z"


@pytest.fixture(autouse=True)
def clock(monkeypatch, tmp_path):
    monkeypatch.setattr(prepare, "now", lambda: NOW, raising=False)
    # the python that runs the program: the stand-in, never the real one, which would make a real venv and ask the index
    monkeypatch.setattr(prepare, "this_python", lambda: str(tmp_path / "bin" / "python3"), raising=False)


@pytest.fixture(autouse=True)
def old_pip(scene):
    """These tests start where a venv does: with a pip that knows no dates."""
    scene.mark("pip-version", "21.2.4")


def pip(scene, *rest):
    return [scene.python, "-m", "pip", "--isolated", "install", "--index-url", INDEX, *rest]


def version(scene):
    return [scene.python, "-m", "pip", "--version"]


def dated(scene, requirements="requirements-linux.txt"):
    return pip(scene, "--uploaded-prior-to", CUTOFF, "-r", str(scene.project / requirements))


def packages_only(scene, requirements="numpy\n", extra=""):
    (scene.project / "prepare-venv.conf").write_text(PACKAGES_ONLY + extra, encoding="utf-8")
    (scene.project / "requirements.txt").write_text(requirements, encoding="utf-8")
    return ["--project", str(scene.project), "--venv", str(scene.venv)]


def installs(scene):
    return [call for call in scene.calls() if "install" in call]


def test_an_old_pip_is_first_brought_to_the_one_that_knows_dates_then_installs_with_the_date(scene):
    flags = packages_only(scene)
    code, _, err = run(*flags)
    assert code == 0, err
    assert installs(scene) == [pip(scene, "pip==26.0.1"), dated(scene, "requirements.txt")]
    assert scene.calls()[2] == version(scene)
    assert set((scene.stub / "config-files").read_text().split()) == {os.devnull}


@pytest.mark.parametrize("have", ["26.0", "26.0.1", "27.1"])
def test_a_pip_that_knows_dates_is_left_as_it_is(scene, have):
    scene.mark("pip-version", have)
    flags = packages_only(scene)
    assert run(*flags)[0] == 0
    assert installs(scene) == [dated(scene, "requirements.txt")]


def test_a_pip_whose_version_cannot_be_told_installs_nothing(scene):
    scene.mark("pip-version", "unknowable")
    code, _, err = run(*packages_only(scene))
    assert code == 3 and "cannot tell the version of pip" in err and installs(scene) == []


def test_an_exception_is_installed_first_without_the_date_and_named_in_a_line(scene):
    flags = packages_only(scene, extra="ALLOW_YOUNGER=numpy==2.9.1 a fix for a crash; wheel==1.0 needed today\n")
    code, _, err = run(*flags)
    assert code == 0, err
    assert installs(scene)[1:] == [pip(scene, "--no-deps", "--only-binary", ":all:", "numpy==2.9.1", "wheel==1.0"), dated(scene, "requirements.txt")]
    assert ("prepare-venv: installed without the seven-day rule, as prepare-venv.conf allows: numpy==2.9.1 (a fix for a "
            "crash); wheel==1.0 (needed today)\n") in err


@pytest.mark.parametrize("entry", ["numpy==2.9.1", "numpy>=2 a reason", "numpy a reason", "-r==1 x",
                                   "https://example.org/x.whl==1 x", "numpy==2; wheel==1.0 why"])
def test_an_exception_needs_a_version_and_a_reason(scene, entry):
    code, _, err = run(*packages_only(scene, extra="ALLOW_YOUNGER=%s\n" % entry))
    assert code == 2 and "ALLOW_YOUNGER" in err and scene.calls() == []


@pytest.mark.parametrize("line", [
    "numpy @ https://example.org/numpy.whl", "https://example.org/numpy.whl", "git+https://example.org/x.git",
    "./vendor/x", "/abs/x", "vendor/x", "numpy-1.0.tar.gz", "numpy-1.0-py3-none-any.whl", "-e .", "--editable=x",
    "--index-url https://example.org/simple", "--extra-index-url=https://example.org", "-i https://example.org",
    "--find-links wheels", "-f wheels", "--pre", "${NAME}", "numpy; rm -rf /$HOME", "numpy --config-settings a=b",
    "numpy\\\n @ https://example.org/x.whl", "-r https://example.org/r.txt"])
def test_a_line_whose_age_cannot_be_told_is_refused_before_anything_is_made(scene, line):
    code, out, err = run(*packages_only(scene, "numpy\n%s\n" % line))
    assert (code, out) == (2, "") and "cannot tell the age" in err and "line 2 of" in err
    assert scene.calls() == [] and not scene.venv.exists()


def test_plain_lines_with_versions_extras_markers_hashes_and_comments_are_taken(scene):
    text = ('# pinned\n\nnumpy>=2,<3   # a comment\nPillow == 11.0.0\npytest-cov[toml] ~= 6.0 ; python_version >= "3.9"\n'
            'ruff \\\n    --hash=sha256:0123abcd\nhttpx[http2,brotli]!=0.1.*\n')
    code, _, err = run(*packages_only(scene, text))
    assert code == 0, err


def test_a_file_the_requirements_name_is_read_the_same_way(scene):
    (scene.project / "more.txt").write_text("-c limits.txt\nwheel\n", encoding="utf-8")
    (scene.project / "limits.txt").write_text("--find-links here\n", encoding="utf-8")
    code, _, err = run(*packages_only(scene, "-r more.txt\n"))
    assert code == 2 and "line 1 of %s" % (scene.project / "limits.txt") in err and scene.calls() == []


def test_a_requirements_file_that_names_itself_is_read_once(scene):
    code, _, err = run(*packages_only(scene, "--requirement=requirements.txt\nnumpy\n"))
    assert code == 0, err


def test_a_venv_left_half_made_is_said_with_the_line_that_moves_it_away(scene):
    scene.mark("venv-half", "ensurepip is not available\n")
    flags = packages_only(scene)
    assert run(*flags)[0] == 3
    (scene.stub / "venv-half").unlink()
    code, out, err = run(*flags)
    assert (code, out) == (3, "")
    assert err.startswith("prepare-venv: the venv at %s was left half-made: its pip does not answer" % scene.venv)
    assert "\n  mv %s %s\n" % (shlex.quote(str(scene.venv)), shlex.quote(str(scene.venv) + ".half-made")) in err
    assert "network" not in err and installs(scene) == [] and os.path.isdir(scene.venv)


# The claw's one line: no project file needed, a plain venv, inside the checkout or not.

def one_line(scene, *more):
    (scene.project / "requirements-dev.txt").write_text("pytest\nruff\n", encoding="utf-8")
    scene.venv = scene.project / ".venv"
    return ["--requirements", str(scene.project / "requirements-dev.txt"), "--venv", str(scene.venv), *more]


def test_the_one_line_makes_a_plain_venv_with_the_running_python_and_installs_by_the_same_rule(scene):
    (scene.project / "prepare-venv.conf").unlink()
    code, out, err = run(*one_line(scene))
    assert (code, out) == (0, ""), err
    assert scene.calls()[0] == [str(scene.tmp / "bin" / "python3"), "-m", "venv", str(scene.venv)]
    assert installs(scene) == [pip(scene, "pip==26.0.1"), dated(scene, "requirements-dev.txt")]


def test_the_one_line_reads_the_exceptions_beside_the_requirements_file(scene):
    (scene.project / "prepare-venv.conf").write_text("ALLOW_YOUNGER=ruff==9.9 a fix\n", encoding="utf-8")
    code, _, err = run(*one_line(scene))
    assert code == 0, err
    assert pip(scene, "--no-deps", "--only-binary", ":all:", "ruff==9.9") in installs(scene) and "ruff==9.9 (a fix)" in err


@pytest.mark.parametrize("flag", [["--model", "m"], ["--conf", "c"], ["--set", "A=1"], ["--tmpdir", "t"]])
def test_the_one_line_refuses_the_projects_flags(scene, flag):
    code, _, err = run(*one_line(scene, *flag))
    assert code == 2 and "%s does not go with --requirements" % flag[0] in err and scene.calls() == []


def test_neither_project_nor_requirements_and_both_are_refused(scene):
    for flags in (["--venv", str(scene.venv)], ["--venv", str(scene.venv), "--project", str(scene.project),
                                                "--requirements", "r.txt"]):
        code, _, err = run(*flags)
        assert code == 2 and "--project or --requirements" in err and scene.calls() == []


def test_the_one_lines_dry_run_says_and_runs_nothing(scene):
    code, out, err = run(*one_line(scene, "--dry-run"))
    assert (code, err) == (0, "") and scene.calls() == [] and not scene.venv.exists()
    assert out.splitlines() == ["Would make the venv at %s" % scene.venv,
                                "Would install the packages in %s into %s"
                                % (scene.project / "requirements-dev.txt", scene.venv)]


def test_a_shortened_flag_is_refused(scene):
    code, _, _ = run(*packages_only(scene), "--dry")
    assert code == 2 and scene.calls() == []


def test_a_very_long_line_of_pips_is_cut(scene):
    scene.mark("pip-fails", "ERROR: no such version (from versions: %s)\nERROR: No matching distribution\n" % ("1.0, " * 2000))
    code, _, err = run(*packages_only(scene))
    assert code == 3 and "ERROR: no such version (from versions: 1.0," in err and "No matching distribution" in err
    assert max(len(line) for line in err.splitlines() if line.startswith("  ")) <= 302


def test_no_pip_variable_of_the_session_reaches_pip_or_a_build_it_starts(scene, monkeypatch):
    for name in ("PIP_FIND_LINKS", "PIP_PYTHON", "PIP_EXTRA_INDEX_URL"):
        monkeypatch.setenv(name, "/invented")
    assert run(*packages_only(scene))[0] == 0
    assert set((scene.stub / "pip-env").read_text().splitlines()) == {"PIP_CONFIG_FILE=%s" % os.devnull}


def test_the_one_line_takes_only_the_exceptions_its_requirements_name(scene):
    (scene.project / "prepare-venv.conf").write_text("ALLOW_YOUNGER=Kokoro_onnx==0.6 for another file; Ruff==9.9 a fix\n",
                                                     encoding="utf-8")
    code, _, err = run(*one_line(scene))
    assert code == 0, err
    assert pip(scene, "--no-deps", "--only-binary", ":all:", "Ruff==9.9") in installs(scene)
    assert not any("Kokoro_onnx==0.6" in call for call in installs(scene))
    assert ("prepare-venv: not installed, as %s names no such package: Kokoro_onnx==0.6\n"
            % (scene.project / "requirements-dev.txt")) in err


def test_a_venv_whose_making_failed_is_told_at_once_how_to_move_it(scene):
    scene.mark("venv-half", "ensurepip is not available\n")
    code, _, err = run(*packages_only(scene))
    assert code == 3 and "unless another run is making it now" in err
    assert "\n  mv %s %s\n" % (shlex.quote(str(scene.venv)), shlex.quote(str(scene.venv) + ".half-made")) in err


def test_an_exception_pip_refuses_is_told_that_it_must_have_a_wheel(scene):
    scene.mark("pip-fails", "ERROR: No matching distribution found for numpy==2.9.1\n")
    code, _, err = run(*packages_only(scene, extra="ALLOW_YOUNGER=numpy==2.9.1 a fix\n"))
    assert code == 3
    assert "An exception is taken from a wheel only: one that would have to be built is refused" in err
    assert "younger than seven days" not in err


HASHED = "numpy==2.9.1 --hash=sha256:0123abcd\n"


def test_a_hash_for_an_excepted_package_is_refused_before_anything_is_made(scene):
    code, out, err = run(*packages_only(scene, HASHED, extra="ALLOW_YOUNGER=numpy==2.9.1 a fix\n"))
    assert (code, out) == (2, "") and "line 1 of %s" % (scene.project / "requirements.txt") in err
    assert "gives a hash for numpy, which ALLOW_YOUNGER excepts" in err and "would not be looked at" in err
    assert scene.calls() == [] and not scene.venv.exists()


def test_the_hash_is_seen_in_a_named_file_and_under_another_spelling(scene):
    (scene.project / "more.txt").write_text("My_Pkg==1.0 \\\n    --hash=sha256:0123abcd\n", encoding="utf-8")
    code, _, err = run(*packages_only(scene, "-r more.txt\n", extra="ALLOW_YOUNGER=my-pkg==1.0 a fix\n"))
    assert code == 2 and "line 1 of %s gives a hash for my-pkg" % (scene.project / "more.txt") in err
    assert scene.calls() == []


def test_the_hash_is_refused_for_a_requirements_file_given_on_its_own(scene):
    packages_only(scene, HASHED, extra="ALLOW_YOUNGER=numpy==2.9.1 a fix\n")
    code, _, err = run("--requirements", str(scene.project / "requirements.txt"), "--venv", str(scene.venv))
    assert code == 2 and "gives a hash for numpy" in err and not scene.venv.exists()


def test_the_hash_is_refused_for_a_venv_left_by_a_failed_install(scene):
    flags = packages_only(scene, extra="ALLOW_YOUNGER=numpy==2.9.1 a fix\n")
    scene.mark("pip-fails", "ERROR: no network\n")
    assert run(*flags)[0] == 3
    before = len(installs(scene))
    (scene.project / "requirements.txt").write_text(HASHED, encoding="utf-8")
    code, _, err = run(*flags)
    assert code == 2 and "gives a hash for numpy" in err and len(installs(scene)) == before


def test_a_hash_for_a_package_that_is_not_excepted_is_taken_as_before(scene):
    code, _, err = run(*packages_only(scene, "wheel --hash=sha256:0123abcd\nnumpy\n", extra="ALLOW_YOUNGER=numpy==2.9.1 a fix\n"))
    assert code == 0, err


# gardener's Request 164: a private index is often written with its password or token in the address, and a refused
# line was printed whole. Every address here is invented.
NOT_SHOWN = ("prepare-venv: cannot tell the age of what line %d of %s installs (the line is not shown: it may hold a "
             "password). prepare-venv takes only name[extras] versions ; markers lines, and -r and -c files of such "
             "lines\n")
WAITING = pytest.mark.xfail(strict=True, reason="waiting for the code")


@WAITING
@pytest.mark.parametrize("line", [
    "--index-url https://ann:made-up-token@example.invalid/simple",
    "name @ https://ann:made-up-token@example.invalid/x.whl",
    "--extra-index-url ann:made-up-token@example.invalid/simple",          # no "://", still a password
    "--find-links=/invented/made-up-token/$HOME",
    "--index-url https://ann:made-up-\\\ntoken@example.invalid/simple",    # a line that goes on
])
@pytest.mark.parametrize("more", [[], ["--dry-run"]], ids=["run", "dry"])
def test_a_refused_line_that_may_hold_a_password_is_named_by_its_number_alone(scene, line, more):
    flags = packages_only(scene, "numpy\n%s\n" % line)
    code, out, err = run(*flags, *more)
    assert (code, out) == (2, "")
    assert err == NOT_SHOWN % (2, scene.project / "requirements.txt")
    assert "made-up" not in err and scene.calls() == [] and not scene.venv.exists()


@WAITING
@pytest.mark.parametrize("one_line_way", [False, True], ids=["project", "requirements"])
def test_the_password_is_not_shown_from_a_file_named_by_r(scene, one_line_way):
    (scene.project / "more.txt").write_text("--index-url https://ann:made-up-token@example.invalid/simple\n",
                                            encoding="utf-8")
    flags = packages_only(scene, "-r more.txt\n")
    if one_line_way:
        flags = ["--requirements", str(scene.project / "requirements.txt"), "--venv", str(scene.venv)]
    code, out, err = run(*flags)
    assert (code, out) == (2, "")
    assert err == NOT_SHOWN % (1, scene.project / "more.txt")


def test_a_refused_line_with_no_address_is_still_shown(scene):
    code, _, err = run(*packages_only(scene, "numpy\n-e .\n"))
    assert code == 2 and "line 2 of %s installs: '-e .'. prepare-venv takes only" % (
        scene.project / "requirements.txt") in err


YOUNGER_SHAPE = "ALLOW_YOUNGER must be name==version and then the reason, entries parted by ';': "


@WAITING
@pytest.mark.parametrize("value, number", [
    ("numpy @ https://ann:made-up-token@example.invalid/x.whl", 1),
    ("ruff==9.9 a fix; https://ann:made-up-token@example.invalid/simple a reason", 2),
    ("ruff==9.9 from https://ann:made-up;token@example.invalid", 2),      # the ";" cuts the password in two
])
@pytest.mark.parametrize("one_line_way", [False, True], ids=["project", "requirements"])
def test_a_refused_exception_that_may_hold_a_password_is_named_by_its_number_alone(scene, value, number, one_line_way):
    flags = packages_only(scene, extra="ALLOW_YOUNGER=%s\n" % value)
    if one_line_way:
        flags = ["--requirements", str(scene.project / "requirements.txt"), "--venv", str(scene.venv)]
    code, out, err = run(*flags)
    assert (code, out) == (2, "")
    assert err == "prepare-venv: %s cannot be used: %sentry %d is not that (not shown: it may hold a password)\n" % (
        scene.project / "prepare-venv.conf", YOUNGER_SHAPE, number)
    assert scene.calls() == []


def test_a_refused_exception_with_no_address_is_still_shown(scene):
    code, _, err = run(*packages_only(scene, extra="ALLOW_YOUNGER=ruff a fix\n"))
    assert code == 2 and "%s'ruff a fix'" % YOUNGER_SHAPE in err
