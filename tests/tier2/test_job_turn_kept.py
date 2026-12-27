"""model-manager-tools' Request 80: job turn keeps the whole output of what it ran."""
import os
import re
import signal
import subprocess
import sys

import pytest
from job_helpers import COMMAND
from test_job_turn import Pond

BOTH = ("import sys\nfor n in range(3):\n    sys.stdout.write('out%d\\n' % n)\n    sys.stdout.flush()\n"
        "    sys.stderr.write('err%d\\n' % n)\n    sys.stderr.flush()\nsys.exit(3)\n")
NOTE = re.compile(r"job turn: the whole output is in (.+)\n\Z")


def python(code, *args):
    return [sys.executable, "-c", code, *args]


@pytest.fixture
def pond(scene, monkeypatch):
    return Pond(scene, monkeypatch)


def outputs(pond):
    folder = pond.turns / "default" / "outputs"
    return sorted(folder.iterdir()) if folder.is_dir() else []


def kept(err):
    """The file the last line names, and what is in it."""
    path = NOTE.search(err).group(1)
    with open(path, "rb") as handle:
        return path, handle.read()


def started(pond, code, **how):
    """`job turn` as a program of its own, running CODE."""
    program = subprocess.Popen([sys.executable, COMMAND, "turn", "--as", "pond", "--", *python(code)],
                               cwd=str(pond.scene.tmp), stdout=subprocess.PIPE, **how)
    pond.scene.runners.append(program)
    return program


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_both_streams_reach_the_caller_apart_and_the_file_has_all_of_it(pond, capfd):
    code, out, err = pond.turn("--", *python(BOTH))
    assert (code, out) == (3, "")
    assert capfd.readouterr() == ("out0\nout1\nout2\n", "err0\nerr1\nerr2\n")
    path, text = kept(err)
    assert sorted(text.decode().splitlines()) == ["err0", "err1", "err2", "out0", "out1", "out2"]
    assert err == "job turn: the whole output is in %s\n" % path
    assert [str(one) for one in outputs(pond)] == [path]
    assert pond.record()[0]["output"] == path


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_when_both_streams_go_to_one_place_their_order_is_as_it_was(pond):
    program = started(pond, BOTH, stderr=subprocess.STDOUT)
    said = program.communicate(timeout=30)[0].decode()
    assert program.returncode == 3
    lines = "out0\nerr0\nout1\nerr1\nout2\nerr2\n"
    assert said.startswith(lines)
    assert kept(said)[1].decode() == lines


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_caller_that_stops_reading_does_not_stop_the_copy_or_the_command(pond):
    program = started(pond, "for n in range(20000):\n    print('line %d' % n)\n", stderr=subprocess.PIPE)
    assert program.stdout.readline() == b"line 0\n"
    program.stdout.close()
    err = program.stderr.read().decode()
    assert program.wait(timeout=30) == 0
    assert kept(err)[1].count(b"\n") == 20000


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("mask", [0o000, 0o277])
def test_the_folder_and_the_file_are_closed_to_others_from_the_start(pond, capfd, mask):
    look = ("import os, stat, sys\nfolder = sys.argv[1]\nnames = os.listdir(folder)\n"
            "print(oct(stat.S_IMODE(os.stat(folder).st_mode)), [oct(stat.S_IMODE(os.stat(os.path.join(folder, n)).st_mode)) "
            "for n in names])\n")
    pond.turns.mkdir()
    before = os.umask(mask)
    try:
        code = pond.turn("--", *python(look, str(pond.turns / "default" / "outputs")))[0]
    finally:
        os.umask(before)
    assert code == 0
    assert capfd.readouterr().out == "0o700 ['0o600']\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_with_no_output_nothing_is_kept_and_a_line_says_so(pond, capfd):
    code, _, err = pond.turn("--no-output", "--", *python(BOTH))
    assert code == 3
    assert err == "job turn: --no-output: nothing of what the command prints is kept\n"
    assert outputs(pond) == []
    assert "output" not in pond.record()[0]
    assert capfd.readouterr().out == "out0\nout1\nout2\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_folder_that_cannot_be_written_in_is_one_line_and_the_command_runs(pond, capfd):
    (pond.turns / "default").mkdir(parents=True)
    (pond.turns / "default" / "outputs").write_text("a file in the way")
    code, _, err = pond.turn("--", *python(BOTH))
    assert code == 3
    assert err.startswith("job turn: the output is not kept: ")
    assert err.count("\n") == 1
    assert "output" not in pond.record()[0]
    assert capfd.readouterr().out == "out0\nout1\nout2\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_disk_that_fills_part_way_is_said_once_and_the_command_runs_on(pond, capfd, monkeypatch):
    from lobstertools import kept_output

    def full(_fd, _data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(kept_output, "keep", full)
    code, _, err = pond.turn("--", *python(BOTH))
    assert code == 3
    assert err.count("the output is no longer kept: No space left on device") == 1
    assert "the whole output is in" not in err
    assert capfd.readouterr() == ("out0\nout1\nout2\n", "err0\nerr1\nerr2\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_output_that_is_not_text_is_kept_as_it_came(pond, capfdbinary):
    code, _, err = pond.turn("--", *python("import sys\nsys.stdout.buffer.write(b'\\xff\\x00\\xfe\\r\\n')\n"))
    assert code == 0
    assert capfdbinary.readouterr().out == b"\xff\x00\xfe\r\n"
    assert kept(err)[1] == b"\xff\x00\xfe\r\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_command_stopped_in_the_middle_leaves_what_it_had_written(pond):
    program = started(pond, "import time\nprint('early', flush=True)\ntime.sleep(30)\n", stderr=subprocess.PIPE)
    assert program.stdout.readline() == b"early\n"
    program.send_signal(signal.SIGINT)
    err = program.stderr.read().decode()
    assert program.wait(timeout=30) == 130
    assert kept(err[err.index("job turn: the whole output"):])[1].startswith(b"early\n")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_program_left_running_with_the_output_open_does_not_hold_job_turn(pond, capfd, monkeypatch):
    from lobstertools import kept_output
    monkeypatch.setattr(kept_output, "QUIET", 0.2)
    leave = ("import subprocess, sys\nleft = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
             "print(left.pid, flush=True)\n")
    code, _, err = pond.turn("--", *python(leave))
    os.kill(int(capfd.readouterr().out), signal.SIGKILL)
    assert code == 0
    assert "job turn: a program the command started still has its output open: what it writes from now on goes nowhere\n" in err
    assert kept(err)[1].strip().isdigit()


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_at_a_terminal_the_command_keeps_it_and_nothing_is_kept(pond, capfd, monkeypatch):
    from lobstertools import kept_output
    monkeypatch.setattr(kept_output, "at_terminal", lambda: True)
    code, _, err = pond.turn("--", *python(BOTH))
    assert code == 3
    assert err == "job turn: at a terminal: the command has it as it is, and nothing is kept\n"
    assert outputs(pond) == []


def test_a_turn_inside_a_turn_keeps_none_of_its_own(pond, monkeypatch):
    monkeypatch.setenv("LOBSTER_JOB_TURN", str(pond.turns / "default"))
    code, _, err = pond.turn("--", *python("pass"))
    assert (code, err) == (0, "job turn: inside a turn already: running at once\n")
    assert outputs(pond) == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_nothing_is_removed_and_a_large_folder_is_said(pond, capfd, monkeypatch):
    from lobstertools import kept_output
    monkeypatch.setattr(kept_output, "MOST", 10)
    first = kept(pond.turn("--", *python("print('0123456789' * 2)"))[2])[0]
    err = pond.turn("--", *python("print('0123456789' * 2)"))[2]
    assert os.path.exists(first)
    assert len(outputs(pond)) == 2
    assert "job turn: kept outputs in %s now take 0 MB; job turn removes none: move away the old ones by hand\n" % (
        pond.turns / "default" / "outputs") in err
