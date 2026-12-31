"""CLAUDE.md non-negotiable 1: the package never deletes and never runs anything, but for the two
exceptions settled: session-check runs git, with reading verbs only, from run_git in check.py and
nowhere else (PLAN.md "Settled" 43); prepare-venv runs `python3 -m venv`, the venv's `pip install -r`
and its import check, from run_program in prepare.py and nowhere else ("Settled" 49); fetch-deb runs
`apt-get download` and `dpkg-deb -x`, from run_program in fetchdeb.py and nowhere else ("Settled"
54). job starts the commands a person queues, from run_job in job.py and nowhere else: L1 is about
mail messages and does not bear on it ("Settled" 63, 64). secrets runs the command a person gives
`secrets run` or `job turn`, from run_command in secrets.py and nowhere else ("Settled" 73, 114). each runs the
command a person gives it once per item, from run_item in each.py and nowhere else ("Settled" 85).
battery runs `pmset -g batt`, which only reads, from run_pmset in battery.py and nowhere else, and
run_pmset takes no argument list from outside ("Settled" 91). `job turn --clean` runs git, the one git here that writes, from
run_git in cleancopy.py and nowhere else: it makes a worktree in the temporary folder and removes that one ("Settled" 122);
what it gives git is pinned in tests/tier2/test_job_turn_clean.py. commit-green runs the project's own pytest and ruff, and git
to commit the files named, from start in green.py and nowhere else ("Settled" 122; pinned in tests/tier1/test_green_pure.py).
running.py and terminal.py, for other projects' code, run the program their caller gives them, from _watched and from Terminal, and
signal that program and its own group alone ("Settled" 124); no code that handles mail uses them.
mac-state runs `top`, `sysctl` and `ps`, which only read, with fixed arguments, from run_program in macstate.py ("Settled" 125).
Pinned by reading the
source, before any test runs it."""
import ast
import pathlib
import re

PACKAGE = pathlib.Path(__file__).resolve().parents[2]
SOURCES = (sorted((PACKAGE / "lobstertools").glob("*.py"))
           + [PACKAGE / "lobster-mail", PACKAGE / "session-check", PACKAGE / "prepare-venv", PACKAGE / "fetch-deb",
              PACKAGE / "request", PACKAGE / "job", PACKAGE / "wait-for-file", PACKAGE / "secrets",
              PACKAGE / "each", PACKAGE / "script-guard", PACKAGE / "battery", PACKAGE / "move-history",
              PACKAGE / "keep-warm", PACKAGE / "heat", PACKAGE / "diary", PACKAGE / "commit-green",
              PACKAGE / "near-tests", PACKAGE / "mac-state", PACKAGE / "disk"])
DELETE = re.compile(r"os\.remove\b|os\.unlink\b|shutil\.rmtree\b|\.unlink\(|\brmdir\b")
RUNS = re.compile(r"\bsubprocess\b|\bos\.system\b|\bos\.popen\b|\bos\.exec|\bos\.spawn")


def lines(path):
    return enumerate(path.read_text(encoding="utf-8").splitlines(), 1)


def test_the_source_names_no_delete():
    assert len(SOURCES) >= 18, SOURCES
    found = ["%s:%d: %s" % (p.name, n, t.strip()) for p in SOURCES if p.name not in ("whole.py", "kept_output.py")
             for n, t in lines(p) if DELETE.search(t) and p.name != "remote_agent.py"]
    assert found == []


def test_kept_output_py_removes_only_in_prune():
    """job turn's own old output files, beyond the last twenty of a queue ("Settled" 126)."""
    path = PACKAGE / "lobstertools" / "kept_output.py"
    prune = next(node for node in ast.parse(path.read_text("utf-8")).body
                 if isinstance(node, ast.FunctionDef) and node.name == "prune")
    removes = [(number, text.strip()) for number, text in lines(path) if DELETE.search(text)]
    assert [text for _, text in removes] == ["os.remove(entry.path)"]
    assert all(prune.lineno <= number <= prune.end_lineno for number, _ in removes)


def test_whole_py_removes_only_what_it_made_or_set_aside_itself():
    """The one module that removes files: its own unfinished ones, and old ones it set aside ("Settled" 123)."""
    removes = [text.strip() for _, text in lines(PACKAGE / "lobstertools" / "whole.py") if DELETE.search(text)]
    assert removes == ["self.undo.append((path, os.remove, path))", "os.remove(ready)", "os.remove(old)"]
    users = [path.name for path in SOURCES if path.name != "whole.py" and re.search(r"(?m)^\s+whole,$|import .*\bwhole\b", path.read_text("utf-8"))]
    assert "mail.py" not in users and "message.py" not in users         # L1: a message is never deleted


def test_nothing_but_check_py_and_prepare_py_names_a_way_to_run_a_program():
    found = ["%s:%d: %s" % (p.name, n, t.strip()) for p in SOURCES
             if p.name not in ("check.py", "prepare.py", "fetchdeb.py", "job.py", "secrets.py",
                              "each.py", "battery.py", "cleancopy.py", "green.py", "running.py", "terminal.py", "macstate.py", "typedline.py",
                             "onmac.py", "remote_agent.py")
             for n, t in lines(p) if RUNS.search(t)]
    assert found == []


def places(name, pattern):
    """{the outermost function or class: the lines in it that PATTERN is in}, of the module NAME, its docstrings and comments aside."""
    text = (PACKAGE / "lobstertools" / name).read_text("utf-8")
    found, tree = {}, ast.parse(text)
    said = {number for node in ast.walk(tree) if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
            for number in range(node.lineno, node.end_lineno + 1)}
    for node in tree.body:
        for number, line in enumerate(text.splitlines(), 1):
            if node.lineno <= number <= node.end_lineno and number not in said and pattern.search(line.partition("  #")[0]):
                found.setdefault(getattr(node, "name", ""), []).append(line.strip().split("(")[0])
    return found


def test_running_py_runs_a_program_only_in_watched_and_signals_only_its_group():
    assert places("running.py", RUNS) == {"": ["import subprocess"], "_watched": ["child = subprocess.Popen"]}
    assert places("running.py", re.compile(r"os\.kill|send_signal|\.kill\(|\.terminate\(")) == {
        "_ask": ["child.send_signal"], "_kill": ["os.killpg"], "_group_goes_on": ["os.killpg"]}


def test_terminal_py_runs_a_program_and_signals_it_only_in_terminal():
    assert set(places("terminal.py", RUNS)) == {"", "Terminal"} and set(places("terminal.py", SIGNALS)) == {"Terminal"}


def test_no_code_of_the_commands_uses_what_is_for_other_projects_programs():
    users = [path.name for path in SOURCES if path.name not in ("running.py", "secrets.py") and re.search(r"(?m)^\s*(from|import)\b.*\b(running|terminal|typedline)\b", path.read_text("utf-8"))]
    assert users == []


def test_secrets_takes_from_terminal_py_its_questions_and_nothing_that_runs_a_program():
    text = (PACKAGE / "lobstertools" / "secrets.py").read_text("utf-8")
    assert set(re.findall(r"\bterminal\.(\w+)", text)) - {"py"} == {"NoTerminal", "Stopped", "Refused", "ask_private", "read_answer", "nothing_more"}
    assert not re.search(r"(?m)^\s*(from lobstertools\.(running|terminal|typedline)|import .*\b(running|typedline))\b", text)


def test_typedline_py_runs_a_program_only_inside_its_one_function():
    """For other projects' tests: it types a printed line by /bin/sh ("Settled" 126)."""
    assert runs_outside("typedline.py", "_shell") == []
    assert re.findall(r"subprocess\.(?!DEVNULL|TimeoutExpired)\w+\(?", (PACKAGE / "lobstertools" / "typedline.py").read_text("utf-8")) == [
        "subprocess.run("]


def runs_outside(name, function):
    inside, outside = False, []
    for number, text in lines(PACKAGE / "lobstertools" / name):
        if re.match(r"(def |class )", text):
            inside = text.startswith("def %s(" % function)
        if RUNS.search(text) and not inside and text != "import subprocess":
            outside.append("%s:%d: %s" % (name, number, text.strip()))
    return outside


def test_secrets_py_starts_a_program_only_inside_run_command():
    assert runs_outside("secrets.py", "run_command") == []
    assert "subprocess.Popen(" in (PACKAGE / "lobstertools" / "secrets.py").read_text("utf-8")


def test_each_py_starts_a_program_only_inside_run_item():
    assert runs_outside("each.py", "run_item") == []
    assert "subprocess.Popen(" in (PACKAGE / "lobstertools" / "each.py").read_text("utf-8")


def test_check_py_runs_a_program_only_inside_run_git():
    assert runs_outside("check.py", "run_git") == []


def test_green_py_runs_a_program_only_inside_start():
    assert runs_outside("green.py", "start") == []
    assert re.findall(r"subprocess\.(?!DEVNULL|STDOUT|PIPE|TimeoutExpired)\w+\(?", (PACKAGE / "lobstertools" / "green.py").read_text("utf-8")) == [
        "subprocess.Popen("]


def test_cleancopy_py_runs_a_program_only_inside_run_git():
    assert runs_outside("cleancopy.py", "run_git") == []
    text = (PACKAGE / "lobstertools" / "cleancopy.py").read_text("utf-8")
    assert re.findall(r"subprocess\.(?!DEVNULL|PIPE|TimeoutExpired)\w+\(?", text) == ["subprocess.Popen("]


def test_job_py_starts_a_program_only_inside_run_job():
    assert runs_outside("job.py", "run_job") == []
    assert "subprocess.Popen(" in (PACKAGE / "lobstertools" / "job.py").read_text("utf-8")


SIGNALS = re.compile(r"\bos\.kill\b|\bos\.killpg\b")


def test_nothing_but_job_py_sends_a_signal():
    found = ["%s:%d: %s" % (p.name, n, t.strip()) for p in SOURCES if p.name not in ("job.py", "running.py", "terminal.py", "remote_agent.py")
             for n, t in lines(p) if SIGNALS.search(t)]
    assert found == []


def test_job_py_looks_for_a_process_only_in_alive_and_stops_one_only_in_stop_job():
    where = {}
    current = None
    for number, text in lines(PACKAGE / "lobstertools" / "job.py"):
        if re.match(r"(def |class )", text):
            current = text.split("(")[0][4:]
        for name in ("os.killpg(", "os.kill("):
            if name in text:
                where.setdefault(name, set()).add(current)
                break
    assert where == {"os.kill(": {"alive"}, "os.killpg(": {"stop_job"}}


def test_fetchdeb_py_runs_a_program_only_inside_run_program():
    assert runs_outside("fetchdeb.py", "run_program") == []
    assert "subprocess.run(" in (PACKAGE / "lobstertools" / "fetchdeb.py").read_text("utf-8")


def test_prepare_py_runs_a_program_only_inside_run_program():
    assert runs_outside("prepare.py", "run_program") == []
    assert "subprocess.run(" in (PACKAGE / "lobstertools" / "prepare.py").read_text("utf-8")


def test_run_git_keeps_to_the_reading_verbs():
    from lobstertools import check
    assert check.GIT_READING == ("status", "remote", "log", "check-ignore", "stash list", "ls-files",
                                 "rev-list", "count-objects", "cat-file")       # "Settled" 98


PIP = ["/v/bin/python", "-m", "pip", "--isolated", "install", "--index-url", "https://pypi.org/simple"]
ALLOWED = [["/usr/bin/python3", "-m", "venv", "--system-site-packages", "/v"],
           ["/usr/bin/python3", "-m", "venv", "/v"],
           ["/v/bin/python", "-m", "pip", "--version"],
           [*PIP, "pip==26.0.1"],
           [*PIP, "--no-deps", "--only-binary", ":all:", "numpy==2.9.1", "wheel==1.0"],
           [*PIP, "--uploaded-prior-to", "2026-12-21T07:30:00Z", "-r", "/p/requirements.txt"],
           ["/v/bin/python", "-c", "import numpy, PIL.Image"]]
REFUSED = [["rm", "-rf", "/"],
           ["/v/bin/python", "-c", "print(1)"],
           ["/v/bin/python", "-c", "import os; os.system('x')"],
           ["/v/bin/python", "-m", "pip", "uninstall", "-y", "numpy"],
           ["/v/bin/python", "-m", "pip", "install", "numpy"],
           ["/v/bin/python", "-m", "pip", "install", "-r", "/p/r.txt"],
           [*PIP, "-r", "/p/r.txt"],
           [*PIP, "--uploaded-prior-to", "2026-12-21T07:30:00Z", "-r", "/p/r.txt", "--extra"],
           [*PIP, "--uploaded-prior-to", "tomorrow", "-r", "/p/r.txt"],
           [*PIP, "numpy"],
           [*PIP, "pip==26.3"],
           [*PIP, "--no-deps"],
           [*PIP, "--no-deps", "numpy==2.9.1"],
           [*PIP, "--no-deps", "--only-binary", ":all:"],
           [*PIP, "--no-deps", "numpy"],
           [*PIP, "--no-deps", "--index-url==1"],
           ["/v/bin/python", "-m", "pip", "--isolated", "install", "--index-url", "https://example.org/simple", "pip==26.0.1"],
           ["/usr/bin/python3", "-m", "venv", "--clear", "/v"],
           ["/usr/bin/python3", "-m", "venv", "--system-site-packages", "/v", "/w"],
           ["/v/bin/python", "script.py"]]


def test_run_program_takes_only_its_own_argument_lists():
    from lobstertools import prepare
    assert [prepare.allowed(argv) for argv in ALLOWED] == [True] * len(ALLOWED)
    assert [prepare.allowed(argv) for argv in REFUSED] == [False] * len(REFUSED)


def test_run_program_refuses_anything_else_before_running_it():
    from lobstertools import prepare
    for argv in REFUSED:
        try:
            prepare.run_program(argv)
        except ValueError as error:
            assert str(error).startswith("prepare-venv runs only")
        else:
            raise AssertionError("ran %r" % argv)


FETCH_ALLOWED = [["/usr/bin/apt-get", "download", "librsvg2-bin", "librsvg2-2"],
                 ["/usr/bin/dpkg-deb", "-x", "/w/d/librsvg2-2_1.0_arm64.deb", "/w/root"]]
FETCH_REFUSED = [["/usr/bin/apt-get", "install", "librsvg2-bin"],
                 ["/usr/bin/apt-get", "download"],
                 ["/usr/bin/apt-get", "download", "-o", "Dir=/x"],
                 ["/usr/bin/apt-get", "download", "x;rm"],
                 ["/usr/bin/dpkg-deb", "-x", "/w/a.deb"],
                 ["/usr/bin/dpkg-deb", "--build", "/w/a", "/w/b"],
                 ["/usr/bin/dpkg", "-i", "/w/a.deb"],
                 ["rm", "-rf", "/"]]


def test_fetch_deb_runs_only_its_two_argument_lists():
    from lobstertools import fetchdeb
    assert [fetchdeb.allowed(a) for a in FETCH_ALLOWED] == [True, True]
    assert [fetchdeb.allowed(a) for a in FETCH_REFUSED] == [False] * len(FETCH_REFUSED)
    for argv in FETCH_REFUSED:
        try:
            fetchdeb.run_program(argv)
        except ValueError as error:
            assert str(error).startswith("fetch-deb runs only")
        else:
            raise AssertionError("ran %r" % argv)



def test_battery_py_runs_a_program_only_inside_run_pmset():
    assert runs_outside("battery.py", "run_pmset") == []
    assert "subprocess.run(" in (PACKAGE / "lobstertools" / "battery.py").read_text("utf-8")


def test_run_pmset_runs_pmset_g_batt_and_takes_no_argument_list():
    import inspect

    from lobstertools import battery
    assert list(inspect.signature(battery.run_pmset).parameters) == []
    source = inspect.getsource(battery.run_pmset)
    assert source.count("subprocess.run(") == 1
    assert 'subprocess.run(["pmset", "-g", "batt"], ' in source
    assert "shell" not in source and "sudo" not in (
        PACKAGE / "lobstertools" / "battery.py").read_text("utf-8")


def test_move_history_asks_git_only_through_check_pys_run_git():
    assert (PACKAGE / "move-history").is_file()
    source = (PACKAGE / "lobstertools" / "move.py").read_text("utf-8")
    assert "run_git(" in source and not RUNS.search(source) and not DELETE.search(source)
    assert not RUNS.search((PACKAGE / "lobstertools" / "history.py").read_text("utf-8"))


def test_heat_is_read_with_the_others_and_starts_no_program_of_its_own():
    assert PACKAGE / "heat" in SOURCES
    source = (PACKAGE / "lobstertools" / "heat.py").read_text("utf-8")
    assert not RUNS.search(source) and not DELETE.search(source) and "notify_post" not in source
    assert "notify_set_state" not in source


def test_near_tests_asks_git_only_through_check_pys_run_git():
    assert PACKAGE / "near-tests" in SOURCES
    source = (PACKAGE / "lobstertools" / "neartests.py").read_text("utf-8")
    assert "run_git(" in source and not RUNS.search(source) and not DELETE.search(source)
    assert "import_module(" not in source and "exec(" not in source


def test_macstate_py_runs_a_program_only_inside_run_program():
    assert runs_outside("macstate.py", "run_program") == []
    assert re.findall(r"subprocess\.(?!DEVNULL|STDOUT|PIPE|TimeoutExpired)\w+\(?", (PACKAGE / "lobstertools" / "macstate.py").read_text("utf-8")) == [
        "subprocess.run("]


def test_onmac_py_starts_only_ssh_and_only_from_start_ssh():
    """job turn --on, this side (qiang's Request 46)."""
    assert set(places("onmac.py", re.compile(r"subprocess\.Popen|subprocess\.run|os\.system"))) == {"start_ssh"}


def test_what_runs_on_the_other_mac_removes_runs_signals_only_where_named():
    """remote_agent.py: it removes run folders and unfinished environments of its own, starts the command, prepare-venv,
    caffeinate and the programs that only read, and signals only what `end` finds to be a run's."""
    assert set(places("remote_agent.py", DELETE)) == {"clear_left", "environment", "serve"}
    assert set(places("remote_agent.py", re.compile(r"subprocess\.Popen|subprocess\.run"))) == {"told", "Run", "in_folder"}
    assert set(places("remote_agent.py", SIGNALS)) == {"end"}
