"""film-director-tools' Request 74: job turn says when the disk of the folder it runs in is getting full, and only says it
(PLAN.md "The disk"). The room is given by a function put in place; no disk is filled or asked."""
import importlib
import sys

import pytest
from test_job_turn import Pond

GB = 1024 ** 3


@pytest.fixture
def pond(scene, monkeypatch):
    pond = Pond(scene, monkeypatch)
    monkeypatch.delenv("LOBSTER_DISK_LOW_GB", raising=False)
    pond.asked = []
    pond.free = 100.0

    def room(path):
        disk = importlib.import_module("lobstertools.disk")
        pond.asked.append(path)
        return None if pond.free is None else disk.Room(int(pond.free * GB), 500 * GB)

    monkeypatch.setattr("lobstertools.disk.room", room)
    return pond


def command(code=3):
    return ["--", sys.executable, "-c", "import sys\nprint('ran')\nsys.exit(%d)" % code]


def turned(pond, *argv):
    pond.by_hand()
    return pond.scene.run("turn", "--as", "pond", "--no-output", *argv)


QUIET = "job turn: --no-output: nothing of what the command prints is kept\n"


def low(free, mark=20):
    return "job turn: only %s GB free on the disk of this folder, under %s GB: the command begins all the same\n" % (free, mark)


def test_under_20_gb_it_is_said_and_the_command_runs_with_its_own_code(pond, capfd, monkeypatch):
    monkeypatch.chdir(pond.scene.tmp)
    pond.free = 19.9
    code, out, err = turned(pond, *command())
    assert (code, out) == (3, "") and capfd.readouterr().out == "ran\n"
    assert low("19.9") in err
    assert pond.asked == ["."]          # asked of "." so that a folder gone meanwhile is "not known", not a fault


@pytest.mark.parametrize("free", [20, 21, 400])
def test_at_the_mark_or_over_it_nothing_is_said(pond, capfd, free):
    pond.free = free
    assert turned(pond, *command()) == (3, "", QUIET)


def test_a_room_that_cannot_be_asked_is_said_as_not_known(pond, capfd):
    pond.free = None
    code, _, err = turned(pond, *command())
    assert code == 3 and "job turn: the free room of the disk is not known: the command begins all the same\n" in err


def test_the_mark_is_the_setting_where_there_is_one(pond, capfd):
    (pond.home / ".lobster-tools.conf").write_text("DISK_LOW_GB=50\n", encoding="utf-8")
    pond.free = 40
    assert low("40.0", 50) in turned(pond, *command())[2]


@pytest.mark.parametrize("setting", ["lots", "-1", "nan"])
def test_a_setting_that_is_no_number_of_gb_is_said_and_20_is_used(pond, capfd, monkeypatch, setting):
    monkeypatch.setenv("LOBSTER_DISK_LOW_GB", setting)
    pond.free = 19
    code, _, err = turned(pond, *command())
    assert code == 3 and "job turn: LOBSTER_DISK_LOW_GB: %r is not a number of GB; 20 is used\n" % setting in err
    assert low("19.0") in err


def test_it_is_said_for_a_short_run_and_for_a_turn_inside_a_turn(pond, capfd, monkeypatch):
    pond.free = 1
    assert low("1.0") in turned(pond, "--under", "1m", *command())[2]
    monkeypatch.setenv("LOBSTER_JOB_TURN", str(pond.turns / "default"))
    assert low("1.0") in turned(pond, *command())[2]


def test_a_dry_run_asks_nothing(pond):
    pond.free = 1
    assert "GB free" not in turned(pond, "--dry-run", *command())[2]
    assert pond.asked == []


def test_a_wrong_setting_in_the_file_is_named_as_the_file_names_it(pond, capfd):
    (pond.home / ".lobster-tools.conf").write_text("DISK_LOW_GB=lots\n", encoding="utf-8")
    assert "job turn: DISK_LOW_GB: 'lots' is not a number of GB; 20 is used\n" in turned(pond, *command())[2]


def test_a_folder_removed_while_it_waited_does_not_stop_the_command(pond, capfd, monkeypatch):
    gone = pond.scene.tmp / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    code, _, err = turned(pond, "--", "/bin/sh", "-c", "exit 3")
    assert code == 3 and "Traceback" not in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_folder_that_was_gone_already_keeps_nothing_and_the_command_runs(pond, capfd, monkeypatch):
    gone = pond.scene.tmp / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    pond.by_hand()
    code, _, err = pond.scene.run("turn", "--as", "pond", "--", "/bin/sh", "-c", "exit 3")
    assert code == 3 and "Traceback" not in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_folder_removed_while_it_waited_is_still_judged_by_the_settings_above_it(pond, capfd, monkeypatch):
    gone = pond.scene.tmp / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    free = pond.other("filler")

    def remove_and_free():
        gone.rmdir()
        free()

    pond.at[3] = remove_and_free
    pond.by_hand()
    code, _, err = pond.scene.run("turn", "--as", "pond", "--", "/bin/sh", "-c", "exit 3")
    assert code == 3 and "Traceback" not in err
    assert "job turn: the whole output is in " in err          # the pond's lobster.conf, a folder up, says yes
