"""model-manager-tools' Request 80: job turn keeps the whole output of what it ran.

Every writer here has an end of its own (a fixed number of lines), and what a test starts is killed with its group when it
ends. A test run can be stopped from outside, so the first matters most: on 27 December 2026 a writer without end, run
against code with no limit, outlived its stopped run and wrote 177 GB."""
import contextlib
import fcntl
import os
import re
import signal
import subprocess
import sys
import time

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
    yield Pond(scene, monkeypatch)
    for program in scene.runners:       # however the test ended: no writer outlives it. Each was started in a group of its own.
        with contextlib.suppress(OSError):
            os.killpg(program.pid, signal.SIGKILL)


def turned(pond, *argv):
    """`job turn` with all it says, the line that names the file among it."""
    pond.by_hand()
    return pond.scene.run("turn", "--as", "pond", *argv)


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
                               cwd=str(pond.scene.tmp), stdout=subprocess.PIPE, start_new_session=True, **how)
    pond.scene.runners.append(program)
    return program


def test_both_streams_reach_the_caller_apart_and_the_file_has_all_of_it(pond, capfd):
    code, out, err = turned(pond, "--", *python(BOTH))
    assert (code, out) == (3, "")
    assert capfd.readouterr() == ("out0\nout1\nout2\n", "err0\nerr1\nerr2\n")
    path, text = kept(err)
    assert sorted(text.decode().splitlines()) == ["err0", "err1", "err2", "out0", "out1", "out2"]
    assert err == "job turn: the whole output is in %s\n" % path
    assert [str(one) for one in outputs(pond)] == [path]
    assert pond.record()[0]["output"] == path


def test_when_both_streams_go_to_one_place_their_order_is_as_it_was(pond):
    program = started(pond, BOTH, stderr=subprocess.STDOUT)
    said = program.communicate(timeout=30)[0].decode()
    assert program.returncode == 3
    lines = "out0\nerr0\nout1\nerr1\nout2\nerr2\n"
    assert said.startswith(lines)
    assert kept(said)[1].decode() == lines


def test_a_caller_that_stops_reading_does_not_stop_the_copy_or_the_command(pond):
    program = started(pond, "for n in range(20000):\n    print('line %d' % n)\n", stderr=subprocess.PIPE)
    assert program.stdout.readline() == b"line 0\n"
    program.stdout.close()
    err = program.stderr.read().decode()
    assert program.wait(timeout=30) == 0
    assert kept(err)[1].count(b"\n") == 20000


@pytest.mark.parametrize("mask", [0o000, 0o027])
def test_the_folder_and_the_file_are_closed_to_others_from_the_start(pond, capfd, mask):
    look = ("import os, stat, sys\nfolder = sys.argv[1]\nnames = os.listdir(folder)\n"
            "print(oct(stat.S_IMODE(os.stat(folder).st_mode)), [oct(stat.S_IMODE(os.stat(os.path.join(folder, n)).st_mode)) "
            "for n in names])\n")
    (pond.turns / "default" / "places").mkdir(parents=True)      # the queue's own folders are there already
    before = os.umask(mask)
    try:
        code = turned(pond, "--", *python(look, str(pond.turns / "default" / "outputs")))[0]
    finally:
        os.umask(before)
    assert code == 0
    assert capfd.readouterr().out == "0o700 ['0o600']\n"


def test_with_no_output_nothing_is_kept_and_a_line_says_so(pond, capfd):
    code, _, err = turned(pond, "--no-output", "--", *python(BOTH))
    assert code == 3
    assert err == "job turn: --no-output: nothing of what the command prints is kept\n"
    assert outputs(pond) == []
    assert "output" not in pond.record()[0]
    assert capfd.readouterr().out == "out0\nout1\nout2\n"


def test_a_folder_that_cannot_be_written_in_is_one_line_and_the_command_runs(pond, capfd):
    (pond.turns / "default").mkdir(parents=True)
    (pond.turns / "default" / "outputs").write_text("a file in the way")
    code, _, err = turned(pond, "--", *python(BOTH))
    assert code == 3
    assert err.startswith("job turn: the output is not kept: ")
    assert err.count("\n") == 1
    assert "output" not in pond.record()[0]
    assert capfd.readouterr().out == "out0\nout1\nout2\n"


def test_a_disk_that_fills_part_way_is_said_once_and_the_command_runs_on(pond, capfd, monkeypatch):
    from lobstertools import kept_output

    def full(_fd, _data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(kept_output, "keep", full)
    code, _, err = turned(pond, "--", *python(BOTH))
    assert code == 3
    assert err.count("No space left on device; the command runs on") == 1
    assert "the whole output is in" not in err
    assert capfd.readouterr() == ("out0\nout1\nout2\n", "err0\nerr1\nerr2\n")


def test_output_that_is_not_text_is_kept_as_it_came(pond, capfdbinary):
    code, _, err = turned(pond, "--", *python("import sys\nsys.stdout.buffer.write(b'\\xff\\x00\\xfe\\r\\n')\n"))
    assert code == 0
    assert capfdbinary.readouterr().out == b"\xff\x00\xfe\r\n"
    assert kept(err)[1] == b"\xff\x00\xfe\r\n"


def test_a_command_stopped_in_the_middle_leaves_what_it_had_written(pond):
    program = started(pond, "import time\nprint('early', flush=True)\ntime.sleep(30)\n", stderr=subprocess.PIPE)
    assert program.stdout.readline() == b"early\n"
    program.send_signal(signal.SIGINT)
    err = program.stderr.read().decode()
    assert program.wait(timeout=30) == 130
    assert kept(err[err.index("job turn: the whole output"):])[1].startswith(b"early\n")


def test_a_program_left_running_with_the_output_open_does_not_hold_job_turn(pond, capfd, monkeypatch):
    from lobstertools import kept_output
    monkeypatch.setattr(kept_output, "QUIET", 0.2)
    leave = ("import subprocess, sys\nleft = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
             "print(left.pid, flush=True)\n")
    code, _, err = turned(pond, "--", *python(leave))
    os.kill(int(capfd.readouterr().out), signal.SIGKILL)
    assert code == 0
    assert "job turn: a program the command started still has its output open: what it writes from now on goes nowhere\n" in err
    assert kept(err)[1].strip().isdigit()


def test_at_a_terminal_the_command_keeps_it_and_nothing_is_kept(pond, capfd, monkeypatch):
    from lobstertools import kept_output
    monkeypatch.setattr(kept_output, "at_terminal", lambda: True)
    code, _, err = turned(pond, "--", *python(BOTH))
    assert code == 3
    assert err == "job turn: at a terminal: the command has it as it is, and nothing is kept\n"
    assert outputs(pond) == []


def test_a_turn_inside_a_turn_keeps_none_of_its_own(pond, monkeypatch):
    monkeypatch.setenv("LOBSTER_JOB_TURN", str(pond.turns / "default"))
    code, _, err = turned(pond, "--", *python("pass"))
    assert (code, err) == (0, "job turn: inside a turn already: running at once\n")
    assert outputs(pond) == []


def test_a_large_folder_is_said(pond, capfd, monkeypatch):
    from lobstertools import kept_output
    monkeypatch.setattr(kept_output, "MOST", 10)
    first = kept(turned(pond, "--", *python("print('0123456789' * 2)"))[2])[0]
    err = turned(pond, "--", *python("print('0123456789' * 2)"))[2]
    assert os.path.exists(first)
    assert len(outputs(pond)) == 2
    assert "job turn: kept outputs in %s now take 0 MB; job turn keeps the last 20 and removes older ones\n" % (
        pond.turns / "default" / "outputs") in err


# gardener's reading of a6caf0e: seven points

def says(err):
    return [line for line in err.splitlines() if line.startswith("job turn: ")]


def test_under_secrets_run_nothing_is_kept(pond, capfd, monkeypatch):
    monkeypatch.setenv("LOBSTER_SECRETS_RUN", "1")
    code, _, err = turned(pond, "--", *python(BOTH))
    assert code == 3
    assert err == "job turn: under secrets run: nothing is kept, so that no value is written to disk\n"
    assert outputs(pond) == [] and "output" not in pond.record()[0]


def test_an_inner_no_output_under_a_keeping_turn_is_refused(pond, monkeypatch):
    monkeypatch.setenv("LOBSTER_JOB_TURN", str(pond.turns / "default"))
    monkeypatch.setenv("LOBSTER_JOB_KEEPS", "yes")
    code, _, err = turned(pond, "--no-output", "--", *python("pass"))
    assert code == 2
    assert err == ("job turn: --no-output: the job turn this one is inside keeps all that is printed; give --no-output to that one\n")
    assert outputs(pond) == []


@pytest.mark.parametrize("flags", [(), ("--no-output",)])
def test_an_outer_no_output_holds_for_a_turn_inside_it_in_another_queue(pond, monkeypatch, flags):
    monkeypatch.setenv("LOBSTER_JOB_KEEPS", "no")
    code, _, err = turned(pond, *flags, "--", *python("pass"))
    assert code == 0 and outputs(pond) == []
    assert says(err)


@pytest.mark.parametrize(("flags", "keeps"),[((), "yes"), (("--no-output",), "no")])
def test_the_command_is_told_whether_its_output_is_kept(pond, capfd, flags, keeps):
    assert turned(pond, *flags, "--", *python("import os\nprint(os.environ.get('LOBSTER_JOB_KEEPS'))"))[0] == 0
    assert capfd.readouterr().out == keeps + "\n"


def test_a_project_can_switch_keeping_off_in_its_lobster_conf(pond, capfd):
    (pond.scene.tmp / "lobster.conf").write_text("SELF=pond\nKEEP_OUTPUT=no\n", encoding="utf-8")
    code, _, err = turned(pond, "--", *python(BOTH))
    assert code == 3
    assert err == "job turn: lobster.conf says KEEP_OUTPUT=no: nothing is kept\n"
    assert outputs(pond) == []


def test_after_a_failed_write_the_part_is_named_and_recorded(pond, capfd, monkeypatch):
    from lobstertools import kept_output
    writes = []

    def fills(fd, data):
        writes.append(data)
        if len(writes) > 1:
            raise OSError(28, "No space left on device")
        os.write(fd, data)

    monkeypatch.setattr(kept_output, "keep", fills)
    # the second line waits until the first is in the file, so that they never arrive in one read (five seconds at most)
    wait = ("import os, sys, time\nprint('a', flush=True)\nfolder = sys.argv[1]\n"
            "for _ in range(500):\n    if any(os.path.getsize(os.path.join(folder, n)) for n in os.listdir(folder)):\n        break\n"
            "    time.sleep(0.01)\nprint('b')")
    code, _, err = turned(pond, "--", *python(wait, str(pond.turns / "default" / "outputs")))
    assert code == 0
    path = str(outputs(pond)[0])
    assert "job turn: the output is kept only up to here, in %s: No space left on device; the command runs on\n" % path in err
    assert pond.record()[0]["output"] == path and pond.record()[0]["output_part"] is True


def test_one_run_keeps_no_more_than_the_limit(pond, capfd, monkeypatch):
    from lobstertools import kept_output
    monkeypatch.setattr(kept_output, "LIMIT", 10)
    code, _, err = turned(pond, "--", *python("print('0123456789' * 3)"))
    assert code == 0
    path = str(outputs(pond)[0])
    assert outputs(pond)[0].read_bytes() == b"0123456789"
    assert "job turn: kept only the first 0 MB, in %s\n" % path in err
    assert capfd.readouterr().out == "0123456789" * 3 + "\n"
    assert pond.record()[0]["output_part"] is True


def with_a_changed(pond, change, code):
    """`job turn` as a program, with one of kept_output's limits CHANGEd so that a test need not wait for the real one."""
    script = "import sys\nfrom lobstertools import job, kept_output\nkept_output.%s\nsys.exit(job.main(sys.argv[1:]))" % change
    program = subprocess.Popen(
        [sys.executable, "-c", script, "turn", "--as", "pond", "--", *python(code)], cwd=str(pond.scene.tmp),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ, PYTHONPATH=os.path.dirname(COMMAND)),
        start_new_session=True)
    pond.scene.runners.append(program)
    return program


def test_past_the_limit_with_the_caller_gone_the_command_is_ended_by_its_pipe(pond):
    # 40 MB at most, never without end: a test run against code with no limit keeps all of it (27 December: one filled the disk)
    program = with_a_changed(pond, "LIMIT = 100000", "import sys\nfor _ in range(20000):\n    sys.stdout.write('y\\n' * 1000)\n")
    assert program.stdout.readline() == b"y\n"
    program.stdout.close()
    assert program.wait(timeout=30) != 0


def test_a_reader_of_both_streams_that_goes_leaves_the_exit_code(pond):
    program = started(pond, "import sys\nfor n in range(20000):\n    print(n)\nsys.exit(3)\n", stderr=subprocess.STDOUT)
    program.stdout.readline()
    program.stdout.close()
    assert program.wait(timeout=30) == 3


def test_a_slow_reader_still_gets_the_end(pond, monkeypatch):
    """The command ends while the caller takes nothing for longer than a pipe's quiet: nothing is lost."""
    # few enough bytes that the command can end while nothing is read: two full pipes and the piece in hand
    program = started(pond, "print('x' * 140000)\nprint('LAST')\n", stderr=subprocess.PIPE)
    time.sleep(2)
    said = program.stdout.read()
    err = program.stderr.read().decode()
    assert said.endswith(b"LAST\n")
    assert kept(err)[1].endswith(b"LAST\n")


def test_a_reader_that_takes_nothing_does_not_hold_job_turn_after_a_stop(pond):
    program = with_a_changed(pond, "QUIET = 0.2", "print('x' * 500000, flush=True)\nimport time\ntime.sleep(30)")
    assert program.stdout.read(1) == b"x"
    program.send_signal(signal.SIGTERM)
    assert program.wait(timeout=20) == 143
    assert ("job turn: the reader has taken nothing since the command ended: nothing more is passed on to it\n"
            in program.stderr.read().decode())


def test_the_path_is_known_while_the_run_goes_on_and_the_name_says_whose_it_is(pond):
    program = started(pond, "import time\nprint('up', flush=True)\ntime.sleep(30)\n", stderr=subprocess.PIPE)
    assert program.stdout.readline() == b"up\n"
    place = pond.places()[0]
    assert place["output"] == str(outputs(pond)[0])
    assert "-pond-" in outputs(pond)[0].name
    program.send_signal(signal.SIGTERM)
    program.wait(timeout=20)


def test_left_while_still_being_written_to_it_is_not_called_whole(pond, capfd, monkeypatch):
    from lobstertools import kept_output
    monkeypatch.setattr(kept_output, "QUIET", 0.6)
    # the left program ends by itself after 200 lines, ten seconds at most; the command ends only once it has printed its first
    sign = str(pond.scene.tmp / "left-is-writing")
    on = ("import time\nfor n in range(200):\n    print(n, flush=True)\n    open(%r, 'w').close()\n    time.sleep(0.05)\n" % sign)
    leave = ("import os, subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', %r])\n"
             "for _ in range(500):\n    if os.path.exists(%r):\n        break\n    time.sleep(0.01)\n" % (on, sign))
    code, _, err = turned(pond, "--", *python(leave))
    assert code == 0
    assert "job turn: the output up to here is in %s\n" % outputs(pond)[0] in err
    assert "the whole output is in" not in err
    assert pond.record()[0]["output_part"] is True


@pytest.mark.parametrize(("conf", "said"), [
    ("SELF=pond\nKEEP_OUTPUT=never\n",
     "job turn: lobster.conf says KEEP_OUTPUT='never', which is neither yes nor no: nothing is kept\n"),
    ("SELF=pond\nKEEP_OUTPUT no\n", "so nothing is kept\n")])
def test_a_lobster_conf_that_is_not_clear_keeps_nothing(pond, capfd, conf, said):
    (pond.scene.tmp / "lobster.conf").write_text(conf, encoding="utf-8")
    code, _, err = turned(pond, "--", *python("pass"))
    assert code == 0 and err.endswith(said) and err.count("\n") == 1
    assert outputs(pond) == []


def test_a_project_name_cannot_lead_the_file_out_of_its_folder(pond, capfd):
    pond.by_hand()
    assert pond.scene.run("turn", "--as", "a b/../c", "--", *python("pass"))[0] == 0
    assert len(outputs(pond)) == 1 and "-a-b-..-c-" in outputs(pond)[0].name


def test_a_stuck_reader_of_both_streams_does_not_hold_job_turn_by_its_own_lines(pond):
    """With 2>&1 job turn's own lines go to the reader that takes nothing: it must not wait on them for ever."""
    script = "import sys\nfrom lobstertools import job, kept_output\nkept_output.QUIET = 0.2\nsys.exit(job.main(sys.argv[1:]))"
    program = subprocess.Popen(
        [sys.executable, "-c", script, "turn", "--as", "pond", "--",
         *python("print('x' * 500000, flush=True)\nimport time\ntime.sleep(30)")], cwd=str(pond.scene.tmp),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONPATH=os.path.dirname(COMMAND)),
        start_new_session=True)
    pond.scene.runners.append(program)
    assert program.stdout.read(1) == b"x"
    program.send_signal(signal.SIGTERM)
    assert program.wait(timeout=25) == 143


def named(pond, number):
    """A file as job turn names one, from long ago."""
    folder = pond.turns / "default" / "outputs"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ("20200101T0000%02dZ-pond-%04d-1.out" % (number, number))
    path.write_text("old %d\n" % number)
    os.utime(path, (1577836800 + number, 1577836800 + number))      # last changed then too, 1 January 2020
    return path


def test_the_last_twenty_of_a_queue_are_kept(pond, capfd):
    old = [named(pond, number) for number in range(1, 23)]
    path = kept(turned(pond, "--", *python("print('new')"))[2])[0]
    assert [str(one) for one in outputs(pond)] == [str(one) for one in old[3:]] + [path]


def test_only_files_it_made_itself_are_removed(pond, capfd):
    old = [named(pond, number) for number in range(1, 22)]
    folder = old[0].parent
    (folder / "notes.txt").write_text("mine")
    (folder / "20190101T000000Z.out").write_text("mine too")
    (folder / "20190101T000000Z-pond-0001-1.out.bak").write_text("and mine")
    (folder / "20190101T000000Z-pond-0002-1.out").symlink_to(folder / "notes.txt")
    (folder / "20190101T000000Z-pond-0003-1.out").mkdir()
    before = {one.name for one in folder.iterdir()}
    assert turned(pond, "--", *python("pass"))[0] == 0
    after = {one.name for one in folder.iterdir()}
    assert before - after == {old[0].name, old[1].name}


# gardener's reading of 01e349c: seven points

def test_a_file_another_run_holds_locked_is_not_removed(pond, capfd):
    old = [named(pond, number) for number in range(1, 22)]
    with open(old[0], "rb") as held:            # as the run that is writing it holds it
        fcntl.flock(held, fcntl.LOCK_EX)
        assert turned(pond, "--", *python("pass"))[0] == 0
    assert old[0].exists() and not old[1].exists() and old[2].exists()      # 22 files with the new one: two are beyond 20


def test_the_newest_twenty_go_by_their_last_change_not_by_when_the_run_began(pond, capfd):
    old = [named(pond, number) for number in range(1, 22)]
    os.utime(old[0], (1600000000, 1600000000))              # the run that began first ended last
    assert turned(pond, "--", *python("pass"))[0] == 0
    assert old[0].exists() and not old[1].exists() and not old[2].exists()


def test_nothing_changed_within_the_last_day_is_removed(pond, capfd):
    fresh = [named(pond, number) for number in range(1, 26)]
    for path in fresh:
        os.utime(path)
    assert turned(pond, "--", *python("pass"))[0] == 0
    assert all(path.exists() for path in fresh) and len(outputs(pond)) == 26


@pytest.mark.parametrize("setting", ["no", "never"])
@pytest.mark.parametrize("same_queue", [True, False])
def test_a_folder_that_switches_keeping_off_is_refused_inside_a_keeping_turn(pond, monkeypatch, same_queue, setting):
    if same_queue:
        monkeypatch.setenv("LOBSTER_JOB_TURN", str(pond.turns / "default"))
    monkeypatch.setenv("LOBSTER_JOB_KEEPS", "yes")
    (pond.scene.tmp / "lobster.conf").write_text("SELF=pond\nKEEP_OUTPUT=%s\n" % setting, encoding="utf-8")
    ran = pond.scene.tmp / "ran"
    code, _, err = turned(pond, "--", *python("import sys\nopen(sys.argv[1], 'w').close()", str(ran)))
    assert code == 2 and not ran.exists() and outputs(pond) == []
    assert "KEEP_OUTPUT" in err
    assert "the job turn this one is inside keeps all that is printed; give --no-output to that one\n" in err


def test_a_part_of_the_output_is_named_on_the_last_line_at_the_limit(pond, capfd, monkeypatch):
    from lobstertools import kept_output
    monkeypatch.setattr(kept_output, "LIMIT", 10)
    err = turned(pond, "--", *python("print('0123456789' * 3)"))[2]
    assert err.endswith("job turn: a part of the output is in %s\n" % outputs(pond)[0])


def test_a_part_of_the_output_is_named_on_the_last_line_after_a_failed_write(pond, capfd, monkeypatch):
    from lobstertools import kept_output

    def full(_fd, _data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(kept_output, "keep", full)
    err = turned(pond, "--", *python("print('a')"))[2]
    assert err.endswith("job turn: a part of the output is in %s\n" % outputs(pond)[0])


def test_a_write_of_a_place_that_fails_leaves_what_it_said(tmp_path, monkeypatch):
    from lobstertools import turn
    path = tmp_path / "0001"
    path.write_bytes(b'{"number": 1, "state": "running"}\n')

    def full(*_):
        raise OSError(28, "No space left on device")

    fd = os.open(path, os.O_RDWR)
    try:
        monkeypatch.setattr(os, "pwrite", full)
        with pytest.raises(OSError):
            turn.write_entry(fd, {"number": 1, "state": "ended"})
    finally:
        monkeypatch.undo()
        os.close(fd)
    assert path.read_bytes() == b'{"number": 1, "state": "running"}\n'


def test_a_held_place_that_cannot_be_read_is_in_the_way(pond):
    free = pond.other("filler")
    next((pond.turns / "default" / "places").iterdir()).write_bytes(b"")     # as a write on a full disk could leave it
    try:
        code, out, _ = pond.turn("--dry-run", "--", "true")
        assert code == 0 and out.startswith("Would run in its turn")
        code, out, _ = pond.scene.run("list", "--turns")
        assert code == 0 and "(its place cannot be read)" in out
    finally:
        free()


def test_the_help_says_that_older_files_are_removed(pond):
    code, out, _ = pond.scene.run("turn", "--help")
    said = " ".join(out.split())
    assert code == 0 and "none is removed" not in said and "older ones are removed" in said


# Keep only where a project asks for it (gardener's third turn; product-manager's yes, 27 December 16:23Z)

WANTING = "job turn: nothing is kept: no lobster.conf here says KEEP_OUTPUT=yes\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("conf", [None, "", "SELF=pond\nKIND=code\n"])
def test_a_project_that_does_not_ask_has_nothing_kept_and_is_told_how(pond, capfd, conf):
    path = pond.scene.tmp / "lobster.conf"
    path.unlink() if conf is None else path.write_text(conf, encoding="utf-8")
    code, _, err = turned(pond, "--", *python(BOTH))
    assert (code, err) == (3, WANTING)
    assert outputs(pond) == [] and "output" not in pond.record()[0]
    assert capfd.readouterr() == ("out0\nout1\nout2\n", "err0\nerr1\nerr2\n")


def test_a_line_in_a_folder_above_asks_for_every_folder_under_it(pond, capfd, monkeypatch):
    below = pond.scene.tmp / "a" / "b"
    below.mkdir(parents=True)
    (pond.scene.tmp / "a" / "lobster.conf").write_text("SELF=pond\n", encoding="utf-8")
    monkeypatch.chdir(below)
    assert kept(turned(pond, "--", *python("print('a')"))[2])[1] == b"a\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_command_of_a_project_that_does_not_ask_is_not_marked_so_a_turn_inside_it_may_keep(pond, capfd):
    (pond.scene.tmp / "lobster.conf").write_text("", encoding="utf-8")
    assert turned(pond, "--", *python("import os\nprint(os.environ.get('LOBSTER_JOB_KEEPS'))"))[0] == 0
    assert capfd.readouterr().out == "None\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_inside_a_keeping_turn_a_folder_that_says_nothing_goes_along_without_a_word(pond, monkeypatch):
    monkeypatch.setenv("LOBSTER_JOB_KEEPS", "yes")
    (pond.scene.tmp / "lobster.conf").write_text("", encoding="utf-8")
    code, _, err = turned(pond, "--", *python("pass"))
    assert (code, err) == (0, "") and outputs(pond) == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_help_says_what_a_project_writes_to_have_output_kept(pond):
    code, out, _ = pond.scene.run("turn", "--help")
    assert code == 0 and "KEEP_OUTPUT=yes" in out
