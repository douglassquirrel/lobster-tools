"""mac-state, the command (quartermaster's Request 17). Called in-process, with tests/stubs/macstub
linked onto PATH as top, sysctl and ps, the load and cores replaced and the clock fixed. Every
figure and name here is invented."""
import contextlib
import importlib
import io
import json
import os
import pathlib
import subprocess

import pytest

HERE = pathlib.Path(__file__).resolve().parent
STUB = HERE.parent / "stubs" / "macstub"
PACKAGE = HERE.parents[1]
COMMAND = PACKAGE / "mac-state"
NAMES = ("top", "sysctl", "ps")
TOP = "Processes: 700 total\n\nPID    MEM\n101    19G\n102    2061M\n"
SWAP = "total = 5120.00M  used = 4403.20M  free = 716.80M  (encrypted)\n"
LINE = ("load 5.32 (15 min average) on 8 cores; swap 4.3 GB used of 5.0 GB; "
        "largest program: fseventsd, 19.0 GB\n")


class Mac:
    def __init__(self, tmp_path, monkeypatch):
        self.module = importlib.import_module("lobstertools.macstate")
        self.stub, self.work, self.bin = tmp_path / "stub", tmp_path / "work", tmp_path / "bin"
        for folder in (self.stub, self.work, self.bin):
            folder.mkdir()
        for name in NAMES:
            os.symlink(str(STUB), str(self.bin / name))
        monkeypatch.chdir(self.work)
        monkeypatch.setenv("HOME", str(self.work))
        monkeypatch.setenv("PATH", "%s:/bin" % self.bin)
        monkeypatch.setenv("MACSTUB_DIR", str(self.stub))
        monkeypatch.setenv("LOBSTER_MAIL_NOW", "2026-12-26T03:10:00+01:00")
        monkeypatch.setattr(self.module, "platform", "darwin")
        monkeypatch.setattr(self.module, "getloadavg", lambda: (1.0, 2.0, 5.324))
        monkeypatch.setattr(self.module, "cpu_count", lambda: 8)
        self.says("top", TOP)
        self.says("sysctl", SWAP)
        self.says("ps-ucomm", "fseventsd\n")
        self.says("ps-comm", "/System/Library/Invented/fseventsd\n")

    def says(self, key, text):
        (self.stub / key).write_text(text, encoding="utf-8")

    def calls(self):
        calls = self.stub / "calls"
        return calls.read_text().splitlines() if calls.exists() else []

    def run(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = self.module.main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()


@pytest.fixture
def mac(tmp_path, monkeypatch):
    return Mac(tmp_path, monkeypatch)


def test_one_reading_is_one_line_and_the_programs_are_asked_with_fixed_arguments(mac):
    assert mac.run() == (0, LINE, "")
    assert mac.calls() == [
        "top -l 1 -o mem -n 5 -stats pid,mem",
        "ps -o ucomm= -p 101",
        "ps -o comm= -p 101",
        "sysctl -n vm.swapusage",
    ]
    assert list(mac.work.iterdir()) == []


@pytest.mark.parametrize(
    "ucomm,comm,shown",
    [
        ("Claude Helper (R\n", "/A B/Claude Helper (Renderer)\n", "Claude Helper (Renderer)"),
        ("sleep           \n", "/Users/someone/fake title --token=abc123\n", "sleep"),
        ("com.apple.Virtua\n", "/x/com.apple.Virtualization.Machine --key=abc123\n",
         "com.apple.Virtualization.Machine"),
        ("node\n", "node /Users/someone/server.js --token=abc123\n", "node"),
        ("zsh\n", "-zsh\n", "zsh"),
    ],
)
def test_the_name_is_the_programs_own_and_nothing_written_over_it(mac, ucomm, comm, shown):
    mac.says("ps-ucomm", ucomm)
    mac.says("ps-comm", comm)
    code, out, err = mac.run("--log", "load.tsv", "--program-mark", "1")
    assert code == 0 and "largest program: %s, 19.0 GB\n" % shown in out
    everything = out + err + (mac.work / "load.tsv").read_text()
    assert "someone" not in everything and "abc123" not in everything


@pytest.mark.parametrize("key", ["ps-ucomm", "ps-comm"])
def test_a_program_that_ps_cannot_name(mac, key):
    (mac.stub / key).unlink()
    code, out, err = mac.run()
    if key == "ps-comm":
        assert code == 0 and "largest program: fseventsd, 19.0 GB" in out
    else:
        assert code == 1 and "largest program: name unknown, 19.0 GB" in out
        assert "mac-state: the largest program's name could not be read" in err


@pytest.mark.parametrize(
    "key,text,piece,message",
    [
        ("top", "nonsense\n", "largest program: unknown", "the largest program could not be read"),
        ("sysctl", "nonsense\n", "; swap unknown; ", "the swap could not be read"),
        ("top.exit", "3", "largest program: unknown", "top ended with 3"),
        ("sysctl.exit", "2", "; swap unknown; ", "sysctl ended with 2"),
    ],
)
def test_one_reading_that_fails_leaves_the_others_and_exits_1(mac, key, text, piece, message):
    mac.says(key, text)
    code, out, err = mac.run()
    assert code == 1 and piece in out and out.startswith("load 5.32 ")
    assert message in err and "Traceback" not in err


def test_a_program_that_is_not_there_is_named(mac):
    (mac.bin / "top").unlink()
    code, out, err = mac.run()
    assert code == 1 and "largest program: unknown" in out and "top was not found" in err


def test_a_program_that_hangs_is_given_up_on(mac, monkeypatch):
    def hang(args, **kwargs):
        assert kwargs["timeout"] == 60
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(mac.module.subprocess, "run", hang)
    code, out, err = mac.run()
    assert code == 1 and "swap unknown" in out and "gave no answer in 60 s" in err


def test_a_load_and_cores_that_cannot_be_read_are_unknown(mac, monkeypatch):
    def none():
        raise OSError("no load")

    monkeypatch.setattr(mac.module, "getloadavg", none)
    monkeypatch.setattr(mac.module, "cpu_count", lambda: None)
    code, out, err = mac.run("--load-mark", "1")
    assert code == 1 and "load unknown (15 min average) on an unknown number of cores" in out
    assert "TELL SQUIRREL" not in out and "the load average could not be read" in err


def test_a_passed_mark_gives_a_second_line_and_still_exits_0(mac):
    code, out, err = mac.run("--load-mark", "4", "--program-mark", "10")
    assert (code, err) == (0, "")
    assert out == LINE + (
        "TELL SQUIRREL: the Mac's load is past a mark: "
        "the 15-minute average 5.32 is 1.32 over the load mark of 4; "
        "fseventsd, at 19.0 GB, is 9.00 GB over the program mark of 10 GB.\n"
    )


@pytest.mark.parametrize("option", ["--load-mark", "--program-mark"])
@pytest.mark.parametrize("value", ["abc", "-1", "0", "nan", "inf", ""])
def test_a_mark_that_is_not_a_number_above_0_is_refused_before_anything_is_read(mac, option, value):
    code, out, err = mac.run("%s=%s" % (option, value))
    assert (code, out) == (2, "") and "%s must be a number above 0" % option in err
    assert mac.calls() == []


@pytest.mark.parametrize(
    "argv",
    [["--load", "4"], ["--log", "a", "--log", "b"], ["--js"], ["extra"]],
)
def test_a_shortened_or_repeated_or_unknown_argument_is_refused(mac, argv):
    code, out, _ = mac.run(*argv)
    assert (code, out) == (2, "") and mac.calls() == [] and list(mac.work.iterdir()) == []


def test_the_log_gets_one_row_added_with_the_time_in_utc(mac):
    log = mac.work / "my load $(x).tsv"
    log.write_text("kept\n")
    assert mac.run("--log", str(log)) == (0, LINE, "")
    assert log.read_text() == "kept\n2026-12-26T02:10:00Z\t5.32\t8\t4.3\t5.0\tfseventsd\t19.0\n"
    assert [path.name for path in mac.work.iterdir()] == [log.name]


def test_a_dry_run_reads_and_prints_and_writes_nothing(mac):
    code, out, err = mac.run("--log", "load.tsv", "--dry-run")
    assert (code, out) == (0, LINE)
    assert err == "mac-state: dry run: nothing was added to load.tsv\n"
    assert list(mac.work.iterdir()) == []


def test_a_log_that_cannot_be_written_is_said_after_the_reading(mac):
    code, out, err = mac.run("--log", "no/such/load.tsv")
    assert (code, out) == (3, LINE)
    assert err.startswith("mac-state: the reading was not added to no/such/load.tsv: ")
    assert "Traceback" not in err and list(mac.work.iterdir()) == []


def test_json_carries_the_figures_and_the_second_line(mac):
    code, out, err = mac.run("--json", "--program-mark", "10")
    assert (code, err) == (0, "")
    assert out.count("\n") == 1
    assert json.loads(out) == {
        "load_15_min": 5.32, "cores": 8, "swap_used_gb": 4.3, "swap_total_gb": 5.0,
        "largest_program": "fseventsd", "largest_program_gb": 19.0,
        "tell": "TELL SQUIRREL: the Mac's load is past a mark: "
                "fseventsd, at 19.0 GB, is 9.00 GB over the program mark of 10 GB.",
    }


def test_it_says_it_reads_only_a_mac(mac, monkeypatch):
    monkeypatch.setattr(mac.module, "platform", "linux")
    code, out, err = mac.run()
    assert (code, out) == (1, "") and "run it on the Mac" in err and mac.calls() == []


@pytest.mark.parametrize(
    "args",
    [["rm", "-rf", "/"], ["top"], ["sysctl", "-w", "a=1"], ["ps", "-o", "command=", "-p", "1"],
     ["ps", "-o", "comm=", "-p", "1; ls"]],
)
def test_only_the_three_readings_can_be_run(mac, args):
    with pytest.raises(AssertionError):
        mac.module.run_program(args)
    assert mac.calls() == []


def test_help_says_what_it_reads_and_that_marks_have_no_default(mac):
    code, out, _ = mac.run("--help")
    assert code == 0 and "--load-mark" in out and "no default" in out


def test_the_command_runs_from_another_folder(tmp_path):
    done = subprocess.run([str(COMMAND), "--help"], cwd=str(tmp_path), capture_output=True,
                          text=True, check=False)
    assert done.returncode == 0 and "--program-mark" in done.stdout


def test_the_source_scan_reads_mac_state_and_it_runs_from_one_function(mac):
    scan = (PACKAGE / "tests" / "tier1" / "test_source_never_deletes.py").read_text("utf-8")
    assert '"mac-state"' in scan and '"macstate.py"' in scan
    source = (PACKAGE / "lobstertools" / "macstate.py").read_text("utf-8")
    assert source.count("subprocess.run(") == 1


def test_a_program_that_cannot_be_started_is_named(mac):
    (mac.bin / "top").unlink()
    (mac.bin / "top").write_text("not executable\n")
    code, out, err = mac.run()
    assert code == 1 and "largest program: unknown" in out
    assert "top could not be run: Permission denied" in err


def test_an_empty_name_from_ps_is_said_to_be_unknown(mac):
    mac.says("ps-ucomm", "\n")
    code, out, err = mac.run()
    assert code == 1 and "largest program: name unknown, 19.0 GB" in out and "ps gave no name" in err


def test_blank_lines_in_tops_table_are_passed_over(mac):
    mac.says("top", "PID    MEM\n\n101    19G\n\n")
    assert mac.run() == (0, LINE, "")
