"""A full disk, or a runner cut off, never leaves a queue that can no longer be run (gardener's Request 145, what runs and
stops, mend 2)."""
import errno
import json

import pytest

from lobstertools import whole

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")


def full_disk_for(monkeypatch, name):
    """The disk is full once the file is made: the flush of anything being written for NAME fails."""
    real = whole.flush

    def full(handle):
        import fcntl
        path = fcntl.fcntl(handle, 50, b"\0" * 1024).partition(b"\0")[0].decode()     # F_GETPATH
        if name in path:
            raise OSError(errno.ENOSPC, "No space left on device")
        real(handle)

    monkeypatch.setattr(whole, "flush", full)


def left_running(scene, ended):
    scene.add("A")
    scene.queue.joinpath("running").mkdir(exist_ok=True)
    (scene.queue / "waiting" / "0001").rename(scene.queue / "running" / "0001")
    if ended is not None:
        (scene.queue / "running" / "0001" / "ended.json").write_text(ended)


def test_an_end_that_could_not_be_written_leaves_no_file_and_the_next_run_goes_on(scene, monkeypatch):
    full_disk_for(monkeypatch, "ended.json")
    scene.add("A")
    code, _, err = scene.run("run")
    assert code == 1 and "No space left on device" in err
    assert not (scene.queue / "running" / "0001" / "ended.json").exists()
    monkeypatch.undo()
    code, _, err = scene.run("run")
    assert "File exists" not in err and scene.ids("done") == ["0001"]


def test_a_whole_end_of_a_job_left_running_is_taken_at_its_word(scene):
    left_running(scene, json.dumps({"ended": "2026-11-21T16:30:00+00:00", "exit": 0, "signal": None, "interrupted": False}))
    scene.add("B")
    code, out, err = scene.run("run")
    assert (code, err) == (0, "") and "job 0001 had ended: exit 0" in out
    assert scene.ids("done") == ["0001", "0002"]


def test_a_whole_end_that_failed_stops_the_queue_and_says_how(scene):
    left_running(scene, json.dumps({"ended": "2026-11-21T16:30:00+00:00", "exit": 3, "signal": None, "interrupted": False}))
    scene.add("B")
    code, _, err = scene.run("run")
    assert code == 1 and "job 0001 had ended: exit 3" in err and scene.ids("done") == ["0001"]


def test_a_cut_end_is_written_anew_as_interrupted(scene):
    left_running(scene, "")
    code, _, err = scene.run("run")
    assert code == 1 and "was interrupted" in err and "File exists" not in err
    assert scene.read("done", "0001", "ended.json")["interrupted"] is True


def test_a_job_that_could_not_be_added_is_not_in_the_queue(scene, monkeypatch):
    full_disk_for(monkeypatch, "job.json")
    code, _, err = scene.run("add", "--", "true")
    assert code == 1 and "No space left on device" in err and "Traceback" not in err
    assert scene.ids("waiting") == []


def test_a_job_that_cannot_be_read_is_not_run_and_is_said_in_words(scene):
    scene.add("A")
    (scene.queue / "waiting" / "0001" / "job.json").write_text("")
    code, _, err = scene.run("run")
    assert code == 1 and "job 0001 cannot be read, so it was not run" in err and scene.ids("done") == ["0001"]
