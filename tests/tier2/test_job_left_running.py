"""A job whose runner stopped before it ended: whether it still runs is asked of a lock the job inherited, which no
other program can hold, and not of its process number, which the system can give to another."""
import errno
import os
import shlex
import signal

import pytest
from job_helpers import COMMAND, NOW, dead_pid

from lobstertools import job

ME = os.getpid()    # a number that is alive and is not the job's: a stranger's
GO_ON = ", so the queue stopped with 0 waiting; to go on, run it again:\n  %s run\nor cancel what should not run\n" % (
    shlex.quote(COMMAND))
NOT_KNOWN = {ME: "it is not known whether it still runs: process %d is there, but may be another program" % ME,
             None: "it is not known whether it still runs: its process number was not recorded"}


@pytest.fixture
def signals(monkeypatch):
    sent = []
    monkeypatch.setattr(job, "stop_job", sent.append)
    return sent


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_job_outlives_a_killed_runner_and_is_known_by_its_lock_alone(scene):
    scene.hold("A")
    scene.add("A")
    runner = scene.start_runner()
    record = scene.queue / "running" / "0001" / "started.json"
    scene.wait_until(lambda: scene.log() and record.exists() and record.read_text("utf-8").endswith("}\n"))
    runner.send_signal(signal.SIGKILL)
    runner.communicate(timeout=10)
    record.rename(scene.tmp / "taken away")     # so nothing but the lock can tell
    assert "no runner: still running" in scene.run("list")[1]
    assert scene.run("run") == (3, "", ("job: job 0001 is still running (its process number was not recorded), with no "
                                       "runner to record its end; wait for it to end\n"))
    scene.go("A")
    scene.wait_until(lambda: "no runner: interrupted" in scene.run("list")[1])
    code, _, err = scene.run("run")
    assert code == 1 and "it is no longer running" in err
    assert scene.read("done", "0001", "ended.json")["interrupted"] is True


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_strangers_program_with_the_jobs_number_does_not_keep_the_queue_shut(scene):
    scene.left_running("0001", ME, held=False)
    assert "no runner: interrupted  sleep 1\n" in scene.run("list")[1]
    assert scene.run("run") == (1, "", "job: job 0001 was interrupted: its runner stopped before it ended, and it is no "
                                       "longer running" + GO_ON)
    assert scene.ids("done") == ["0001"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_strangers_program_with_the_jobs_number_is_never_sent_a_signal(scene, signals):
    scene.left_running("0001", ME, held=False)
    assert scene.run("cancel", "--running", "1") == (
        3, "", ("job: job 0001 is no longer running, but its runner stopped before recording its end; the next job run "
                "marks it interrupted\n"))
    assert signals == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_wait_says_a_job_was_interrupted_though_a_stranger_has_its_number(scene):
    scene.left_running("0001", ME, held=False)
    assert scene.run("wait", "--timeout", "0.1") == (
        0, "Job 0001 was interrupted: its runner stopped before it ended, and it is no longer running\n", "")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("pid", [ME, None], ids=["a number", "no number"])
def test_with_no_lock_to_ask_it_is_not_known_whether_the_job_runs(scene, signals, pid):
    scene.left_running("0001", pid)
    assert "  0001  since %s, process %s, no runner: not known whether it still runs  sleep 1\n" % (
        NOW if pid else "?", pid or "?") in scene.run("list")[1]
    assert scene.run("wait", "--timeout", "0.1") == (
        0, "Job 0001 was interrupted: its runner stopped before it ended, and %s\n" % NOT_KNOWN[pid], "")
    assert scene.run("cancel", "--running", "1") == (
        3, "", "job: job 0001 is not stopped: its runner is gone, and %s\n" % NOT_KNOWN[pid])
    assert signals == []
    assert scene.run("run") == (1, "", "job: job 0001 was interrupted: its runner stopped before it ended, and %s; look "
                                       "before you go on%s" % (NOT_KNOWN[pid], GO_ON))
    assert scene.ids("done") == ["0001"]


def test_with_no_lock_a_number_that_is_gone_is_a_job_that_is_gone(scene):
    scene.left_running("0001", dead_pid())
    assert "no runner: interrupted  sleep 1\n" in scene.run("list")[1]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_cancel_running_of_a_job_with_no_number_recorded_stops_nothing(scene, signals):
    scene.left_running("0001", None, held=True)
    assert scene.run("cancel", "--running", "1") == (
        3, "", "job: job 0001 is running, but its process number was not recorded, so it cannot be stopped from here\n")
    assert signals == []


def fail_to_write(monkeypatch, name):
    """Every write of a job's NAME ends as on a full disk."""
    write = job.write_new

    def full(path, data):
        if os.path.basename(path) == name:
            raise OSError(errno.ENOSPC, "No space left on device", path)
        write(path, data)

    monkeypatch.setattr(job, "write_new", full)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_start_that_cannot_be_recorded_is_told_and_the_job_waited_for(scene, monkeypatch):
    fail_to_write(monkeypatch, "started.json")
    scene.add("A")
    code, out, err = scene.run("run")
    assert code == 0 and out.endswith("Queue default is empty: ran 1 job\n")
    assert err == ("job: job 0001 runs, but its start could not be recorded: No space left on device: %s\n"
                   % (scene.queue / "running" / "0001" / "started.json"))
    assert scene.read("done", "0001", "ended.json")["exit"] == 0


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_end_that_cannot_be_recorded_is_an_error_in_plain_words(scene, monkeypatch):
    fail_to_write(monkeypatch, "ended.json")
    scene.add("A")
    code, _, err = scene.run("run")
    assert (code, err) == (1, "job: could not read or write %s: No space left on device\n"
                           % (scene.queue / "running" / "0001" / "ended.json"))
