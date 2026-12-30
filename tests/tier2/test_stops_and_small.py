"""What runs and stops, mends 4 to 7 (gardener's Request 145)."""
import io
import os
import pathlib
import signal
import subprocess
import sys
import time

import pytest
from each_helpers import bench, eachstub_is_never_written_over  # noqa: F401  (the fixtures)

from lobstertools import each, green, secrets, turn, whole

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")


def test_secrets_run_does_not_wait_for_what_its_command_left_holding_the_output():
    code = ("import sys, os, signal\n"
            "from lobstertools import secrets\n"
            "relay = secrets.Relay(lambda: False)\n"
            "raise SystemExit(secrets.run_command(['/bin/sh', '-c', 'echo said; /bin/sleep 8 & exit 0'], dict(os.environ),"
            " [b'invented-value'], relay))\n")
    began = time.monotonic()
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30, check=False,
                          cwd=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    assert done.returncode == 0 and done.stdout == "said\n" and time.monotonic() - began < 6
    assert "still has the output open" in done.stderr


def test_a_stop_before_the_command_exists_is_kept_also_in_a_terminals_foreground():
    sent = []
    relay = secrets.Relay(lambda: True)
    relay.handle(signal.SIGINT, None)
    relay.attach(type("Child", (), {"send_signal": lambda self, signum: sent.append(signum)})())
    assert sent == [signal.SIGINT]


def test_each_forgets_an_item_that_has_ended():
    relay = secrets.Relay(lambda: False)
    assert each.run_item(["/usr/bin/true"], relay) == 0
    assert relay.child is None


def test_a_stop_before_a_plain_run_means_the_command_never_runs(tmp_path):
    stop = each.Stop()
    stop.signum = signal.SIGTERM
    assert turn.run(["/usr/bin/touch", str(tmp_path / "ran")], None, stop, None) == 128 + signal.SIGTERM
    assert not (tmp_path / "ran").exists()


def test_every_list_of_what_a_stop_is_holds_sigquit():
    assert set(secrets.PASSED_ON) == set(green.Stops.SIGNALS) == set(whole.SIGNALS)


def test_names_that_are_no_utf8_come_through_each(bench, monkeypatch):  # noqa: F811
    class Bytes(io.StringIO):
        buffer = io.BytesIO(b"caf\xff\n")

    bench.capfd.readouterr()
    code = each.main(["--from", "-", "--", "archive-ask", "{}"], stdin=Bytes("caf\udcff\n"))
    out, _ = bench.capfd.readouterr()
    assert code == 0 and "\\udcff" in out


def test_a_folder_that_is_gone_is_no_traceback_for_job(tmp_path, monkeypatch):
    from lobstertools import job

    def gone():
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(os, "getcwd", gone)
    err = io.StringIO()
    monkeypatch.setattr(sys, "stderr", err)
    assert job.main(["list"]) != 0 and "Traceback" not in err.getvalue()


def test_a_line_of_the_record_is_written_whole(tmp_path, monkeypatch):
    turns = turn.Turns(str(tmp_path), "default")
    turns.make()
    real = os.write
    monkeypatch.setattr(os, "write", lambda fd, data: real(fd, data[:5]))
    turns.record({"project": "pond", "exit": 0})
    assert pathlib.Path(turns.runs).read_text() == '{"project": "pond", "exit": 0}\n'
