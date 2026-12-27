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
        "largest program: fseventsd, 19.0 GB; disk 100.0 GB free of 500.0 GB\n")
PROGRAMS = (("top", "TOP_PATH"), ("ps", "PS_PATH"), ("sysctl", "SYSCTL_PATH"))
TELL = "TELL SQUIRREL: the Mac's load: "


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
        for name, constant in PROGRAMS:
            monkeypatch.setattr(self.module, constant, str(self.bin / name), raising=False)
        self.paths = {101: "/System/Library/Invented/fseventsd"}
        monkeypatch.setattr(self.module, "path_of", lambda pid: self.paths.get(pid), raising=False)
        self.says("top", TOP)
        self.says("sysctl", SWAP)
        self.says("ps-ucomm", "fseventsd\n")
        self.says("ps-comm", "/System/Library/Invented/fseventsd\n")
        self.disk_free = 100.0      # GB free of 500; None: it cannot be asked
        monkeypatch.setattr("lobstertools.disk.room", self.room)

    def room(self, _path):
        disk = importlib.import_module("lobstertools.disk")
        return None if self.disk_free is None else disk.Room(int(self.disk_free * disk.GB), 500 * disk.GB)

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


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_reading_is_one_line_and_the_programs_are_asked_with_fixed_arguments(mac):
    assert mac.run() == (0, LINE, "")
    assert mac.calls() == ["top -l 1 -o mem -n 5 -stats pid,mem", "sysctl -n vm.swapusage"]
    assert list(mac.work.iterdir()) == []


@pytest.mark.parametrize(
    "path,shown",
    [
        ("/A B/My App.app/Contents/MacOS/My App Helper (Renderer)", "My App Helper (Renderer)"),
        ("/opt/invented/my-long-server-xyz", "my-long-server-xyz"),
        ("/opt/invented/Größe", "Größe"),
        ("/opt/invented/" + "n" * 200, "n" * 80),
    ],
)
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_name_is_the_program_files_own_and_nothing_the_program_wrote(mac, path, shown):
    mac.paths = {101: path}
    mac.says("ps-ucomm", "my-long-server-x\n")
    mac.says("ps-comm", "my-long-server-xyz: invented user pat@example.com db=secretname\n")
    code, out, err = mac.run("--log", "load.tsv", "--program-mark", "1")
    assert code == 0 and "largest program: %s, 19.0 GB; disk " % shown in out
    everything = out + err + (mac.work / "load.tsv").read_text(encoding="utf-8")
    assert "example.com" not in everything and "secretname" not in everything
    assert [call for call in mac.calls() if call.startswith("ps ")] == []


def test_where_the_system_gives_no_path_the_short_name_alone_is_used(mac):
    mac.paths = {}
    mac.says("ps-ucomm", "my-long-server-x\n")
    mac.says("ps-comm", "my-long-server-xyz: invented user pat@example.com\n")
    code, out, _ = mac.run()
    assert code == 0 and "largest program: my-long-server-x, 19.0 GB" in out
    assert "ps -o comm= -p 101" not in mac.calls()


def test_the_systems_own_process_0_has_its_name_without_being_asked(mac):
    mac.says("top", "PID    MEM\n0    19G\n")
    mac.paths = {}
    code, out, _ = mac.run()
    assert code == 0 and "largest program: kernel_task, 19.0 GB" in out
    assert [call for call in mac.calls() if call.startswith("ps ")] == []


def test_a_program_that_cannot_be_named(mac):
    mac.paths = {}
    (mac.stub / "ps-ucomm").unlink()
    code, out, err = mac.run()
    assert code == 1 and "largest program: name unknown, 19.0 GB" in out
    assert "mac-state: the largest program's name could not be read" in err


class Libproc:
    def __init__(self, path):
        self.path = path

    def proc_pidpath(self, pid, buffer, size):
        assert size == 4096
        buffer.value = self.path
        return len(self.path)


@pytest.mark.parametrize("given,read", [("/x/Größe".encode(), "/x/Größe"), (b"", None)])
def test_the_path_is_asked_of_the_systems_library(monkeypatch, given, read):
    module = importlib.import_module("lobstertools.macstate")
    monkeypatch.setattr(module, "library", lambda: Libproc(given))
    assert module.path_of(101) == read


def test_without_the_library_there_is_no_path(monkeypatch):
    module = importlib.import_module("lobstertools.macstate")

    def missing():
        raise OSError("no such library")

    monkeypatch.setattr(module, "library", missing)
    assert module.path_of(101) is None


def test_the_three_programs_are_named_by_their_full_paths():
    module = importlib.import_module("lobstertools.macstate")
    assert (module.TOP_PATH, module.PS_PATH, module.SYSCTL_PATH) == (
        "/usr/bin/top", "/bin/ps", "/usr/sbin/sysctl")


def test_only_ps_is_asked_in_a_setting_that_keeps_other_alphabets(mac, monkeypatch):
    real, settings = subprocess.run, {}

    def record(args, **kwargs):
        settings[os.path.basename(args[0])] = (kwargs["env"]["LC_ALL"], kwargs["encoding"])
        return real(args, **kwargs)

    monkeypatch.setattr(mac.module.subprocess, "run", record)
    mac.paths = {}
    assert mac.run()[0] == 0
    assert settings == {"top": ("C", "utf-8"), "sysctl": ("C", "utf-8"),
                        "ps": ("en_US.UTF-8", "utf-8")}


def test_a_row_goes_on_a_line_of_its_own_after_one_that_was_cut(mac):
    (mac.work / "load.tsv").write_text("half a row")
    assert mac.run("--log", "load.tsv")[0] == 0
    assert (mac.work / "load.tsv").read_text().startswith("half a row\n2026-12-26T02:10:00Z\t")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_row_only_partly_written_is_said_with_how_much(mac, monkeypatch):
    real = os.write
    monkeypatch.setattr(mac.module.os, "write", lambda fd, data: real(fd, data[:10]))
    code, out, err = mac.run("--log", "load.tsv")
    assert (code, out) == (3, LINE)
    assert "10 of the row's " in err and "are at its end" in err
    assert (mac.work / "load.tsv").read_text() == "2026-12-26"


def test_a_stop_from_the_keyboard_is_a_sentence(mac, monkeypatch):
    def stop():
        raise KeyboardInterrupt

    monkeypatch.setattr(mac.module, "getloadavg", stop)
    try:
        ran = mac.run()
    except KeyboardInterrupt:
        pytest.fail("the stop was not caught")   # or pytest takes it for its own
    assert ran == (130, "", "mac-state: stopped.\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_name_the_output_cannot_write_is_still_said(mac):
    mac.paths = {101: "/opt/invented/Größe"}
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="ascii")
    with contextlib.redirect_stdout(out):
        code = mac.module.main(["--program-mark", "1"])
    out.flush()
    assert code == 0 and b"largest program: Gr??e, 19.0 GB; disk " in raw.getvalue()


def test_the_lines_are_sent_on_before_the_log_is_opened(mac, monkeypatch):
    class Out(io.StringIO):
        flushed = ""

        def flush(self):
            self.flushed = self.getvalue()

    out, seen = Out(), []
    monkeypatch.setattr(mac.module, "add_to_log", lambda *_: seen.append(out.flushed) or True)
    with contextlib.redirect_stdout(out):
        mac.module.main(["--log", "load.tsv", "--program-mark", "1"])
    assert "TELL SQUIRREL:" in seen[0]


def test_a_mark_that_cannot_be_checked_is_told(mac):
    mac.says("top", "nonsense\n")
    code, out, _ = mac.run("--program-mark", "10")
    assert code == 1
    assert TELL + ("a mark could not be checked: the program mark of 10 GB "
                   "(the largest program is unknown).") in out


def test_the_swap_is_under_no_mark_so_its_loss_tells_nobody(mac):
    mac.says("sysctl", "nonsense\n")
    code, out, _ = mac.run("--load-mark", "10", "--program-mark", "20")
    assert code == 1 and "TELL SQUIRREL" not in out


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
    assert TELL + "a mark could not be checked: the load mark of 1 (the 15-minute average is unknown)." in out
    assert "the load average could not be read" in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_passed_mark_gives_a_second_line_and_still_exits_0(mac):
    code, out, err = mac.run("--load-mark", "4", "--program-mark", "10")
    assert (code, err) == (0, "")
    assert out == LINE + (
        TELL + "a mark is passed: the 15-minute average 5.32 is 1.32 over the load mark of 4; "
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


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_log_gets_one_row_added_with_the_time_in_utc(mac):
    log = mac.work / "my load $(x).tsv"
    log.write_text("kept\n")
    assert mac.run("--log", str(log)) == (0, LINE, "")
    assert log.read_text() == "kept\n2026-12-26T02:10:00Z\t5.32\t8\t4.3\t5.0\tfseventsd\t19.0\t100.0\n"
    assert [path.name for path in mac.work.iterdir()] == [log.name]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_dry_run_reads_and_prints_and_writes_nothing(mac):
    code, out, err = mac.run("--log", "load.tsv", "--dry-run")
    assert (code, out) == (0, LINE)
    assert err == "mac-state: dry run: nothing was added to load.tsv\n"
    assert list(mac.work.iterdir()) == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_log_that_cannot_be_written_is_said_after_the_reading(mac):
    code, out, err = mac.run("--log", "no/such/load.tsv")
    assert (code, out) == (3, LINE)
    assert err.startswith("mac-state: the reading was not added to no/such/load.tsv: ")
    assert "Traceback" not in err and list(mac.work.iterdir()) == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_json_carries_the_figures_and_the_second_line(mac):
    code, out, err = mac.run("--json", "--program-mark", "10")
    assert (code, err) == (0, "")
    assert out.count("\n") == 1
    assert json.loads(out) == {
        "load_15_min": 5.32, "cores": 8, "swap_used_gb": 4.3, "swap_total_gb": 5.0,
        "largest_program": "fseventsd", "largest_program_gb": 19.0, "disk_free_gb": 100.0, "disk_total_gb": 500.0,
        "tell": TELL + "a mark is passed: fseventsd, at 19.0 GB, is 9.00 GB over the program "
                "mark of 10 GB.",
    }


def test_it_says_it_reads_only_a_mac(mac, monkeypatch):
    monkeypatch.setattr(mac.module, "platform", "linux")
    code, out, err = mac.run()
    assert (code, out) == (1, "") and "run it on the Mac" in err and mac.calls() == []


@pytest.mark.parametrize(
    "args",
    [["rm", "-rf", "/"], ["TOP"], ["SYSCTL", "-w", "a=1"], ["PS", "-o", "command=", "-p", "1"],
     ["PS", "-o", "comm=", "-p", "1"], ["PS", "-o", "ucomm=", "-p", "1; ls"],
     ["ps", "-o", "ucomm=", "-p", "1"]],
)
def test_only_the_three_readings_can_be_run(mac, args):
    args = [{"TOP": mac.module.TOP_PATH, "PS": mac.module.PS_PATH,
             "SYSCTL": mac.module.SYSCTL_PATH}.get(args[0], args[0])] + args[1:]
    with pytest.raises(ValueError):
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
    mac.paths = {}
    mac.says("ps-ucomm", "\n")
    code, out, err = mac.run()
    assert code == 1 and "largest program: name unknown, 19.0 GB" in out and "ps gave no name" in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_blank_lines_in_tops_table_are_passed_over(mac):
    mac.says("top", "PID    MEM\n\n101    19G\n\n")
    assert mac.run() == (0, LINE, "")


def test_an_error_from_the_system_is_a_sentence(mac, monkeypatch):
    def broken():
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(mac.module, "read_mac", broken)
    assert mac.run() == (1, "", "mac-state: stopped by an error: Input/output error.\n")


def test_the_library_loaded_is_the_process_s_own(monkeypatch):
    module = importlib.import_module("lobstertools.macstate")
    asked = []
    monkeypatch.setattr(module.ctypes, "CDLL", lambda name: asked.append(name) or "library")
    assert module.library() == "library" and asked == [None]


# The free room on the disk (quartermaster's Request 20)

@pytest.mark.parametrize("free, told", [(49.9, True), (50, False), (51, False)])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_under_the_disk_mark_it_tells_and_at_it_or_over_it_does_not(mac, free, told):
    mac.disk_free = free
    code, out, _ = mac.run("--disk-mark", "50")
    said = TELL + "a mark is passed: the disk has 49.9 GB free, 0.10 GB under the disk mark of 50 GB.\n"
    assert code == 0 and (said in out) == told and ("TELL" in out) == told


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_all_three_marks_passed_at_once_are_one_line(mac):
    mac.disk_free = 10
    out = mac.run("--load-mark", "4", "--program-mark", "10", "--disk-mark", "50")[1]
    assert out.splitlines()[1] == TELL + (
        "a mark is passed: the 15-minute average 5.32 is 1.32 over the load mark of 4; fseventsd, at 19.0 GB, is 9.00 GB "
        "over the program mark of 10 GB; the disk has 10.0 GB free, 40.00 GB under the disk mark of 50 GB.")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_room_that_cannot_be_asked_is_unknown_and_exits_1(mac):
    mac.disk_free = None
    code, out, err = mac.run("--disk-mark", "50")
    assert code == 1 and "; disk unknown\n" in out and "the free room of the disk could not be read" in err
    assert TELL + "a mark could not be checked: the disk mark of 50 GB (the free room is unknown)." in out


@pytest.mark.parametrize("value", ["abc", "-1", "0", "nan"])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_disk_mark_that_is_not_a_number_above_0_is_refused(mac, value):
    code, out, err = mac.run("--disk-mark=%s" % value)
    assert (code, out) == (2, "") and "--disk-mark must be a number above 0" in err and mac.calls() == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_log_whose_older_rows_have_seven_columns_gets_one_of_eight_under_them(mac):
    log = mac.work / "load.tsv"
    old = "2026-12-25T02:10:00Z\t1.00\t8\t4.3\t5.0\tfseventsd\t19.0\n"
    log.write_text(old)
    assert mac.run("--log", "load.tsv")[0] == 0
    assert log.read_text().startswith(old) and len(log.read_text().splitlines()[1].split("\t")) == 8
