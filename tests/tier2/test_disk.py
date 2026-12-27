"""disk: say how much room the disk has, and wait until it is low or falling fast (bernstein's Request 157; PLAN.md "The disk").

No test fills a disk or asks the real one: the room is given by a function put in place, and the clock moves only when `disk`
sleeps. The files searched are invented ones in the test's own folder. The module is imported inside each test, so that these
tests could be committed, marked as waiting, before it existed."""
import contextlib
import importlib
import io
import json
import os
import pathlib
import subprocess
import sys
import threading
import time

import pytest

COMMAND = pathlib.Path(__file__).resolve().parents[2] / "disk"
GB = 1024 ** 3


class Desk:
    """`disk` with the room, the clock and the places it searches all given by the test."""

    def __init__(self, tmp, patch):
        self.disk = importlib.import_module("lobstertools.disk")
        self.tmp, self.patch = tmp, patch
        self.now, self.frees, self.looks = 1000000.0, [100], 0
        self.searched = tmp / "searched"
        self.searched.mkdir()
        patch.setattr(self.disk, "room", self.room)
        patch.setattr(self.disk, "clock", lambda: self.now)
        patch.setattr(self.disk, "sleep", self.sleep)
        patch.setattr(self.disk, "places", lambda: [str(self.searched)])

    def room(self, _path):
        """The next of `frees` (GB free of 500; None: it cannot be asked); the last is given again and again."""
        free = self.frees[min(self.looks, len(self.frees) - 1)]
        self.looks += 1
        return None if free is None else self.disk.Room(int(free * GB), 500 * GB)

    def sleep(self, seconds):
        self.now += seconds
        assert self.looks < 1000, "waited for ever"

    def run(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = self.disk.main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def file(self, name, size=1000, age=0, data=True):
        """A file of SIZE bytes under the searched folder, last written AGE seconds before now; without DATA it is sparse."""
        path = self.searched / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as handle:
            if data:
                handle.write(b"x" * size)
            else:
                handle.truncate(size)
        os.utime(path, (self.now - age, self.now - age))
        return path


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return Desk(tmp_path, monkeypatch)


# status

def test_status_says_the_room_free_and_the_whole(desk):
    desk.frees = [166.23]
    assert desk.run("status") == (0, "Disk: 166.2 GB free of 500.0 GB\n", "")


def test_status_as_json(desk):
    desk.frees = [166.23]
    code, out, _ = desk.run("status", "--json")
    assert code == 0 and json.loads(out) == {"free_gb": 166.2, "total_gb": 500.0}


def test_status_of_a_disk_that_cannot_be_asked_is_never_fine(desk):
    desk.frees = [None]
    code, out, err = desk.run("status")
    assert (code, out) == (4, "") and err.startswith("disk: the room on the disk cannot be read")


# wait --below

def test_wait_returns_at_once_under_the_mark_and_says_which(desk):
    desk.frees = [19.9]
    code, out, _ = desk.run("wait", "--below", "20")
    assert code == 0 and out.splitlines()[0] == "Disk: 19.9 GB free of 500.0 GB: under the mark of 20 GB"
    assert desk.looks == 1


@pytest.mark.parametrize("free", [20, 21])
def test_at_the_mark_or_over_it_goes_on_waiting_to_the_timeout(desk, free):
    desk.frees = [free]
    code, out, err = desk.run("wait", "--below", "20", "--timeout", "60", "--every", "10")
    assert (code, out) == (5, "") and "nothing to report" in err and desk.looks == 7


def test_wait_returns_when_the_room_goes_under_the_mark_later(desk):
    desk.frees = [100, 100, 5]
    code, out, _ = desk.run("wait", "--below", "20")
    assert code == 0 and out.startswith("Disk: 5.0 GB free") and desk.looks == 3


def test_a_disk_that_cannot_be_asked_later_on_ends_the_wait(desk):
    desk.frees = [100, None]
    code, out, err = desk.run("wait", "--below", "20")
    assert (code, out) == (4, "") and "cannot be read" in err


# wait --falling

def test_a_fall_of_more_than_the_mark_within_the_minutes_is_told(desk):
    desk.frees = [100, 95, 89]
    code, out, _ = desk.run("wait", "--falling", "10", "--within", "5")
    assert code == 0
    assert out.splitlines()[0] == ("Disk: 89.0 GB free of 500.0 GB: down 11.0 GB within 5 minutes, more than the mark "
                                   "of 10 GB")


def test_a_fall_too_slow_for_the_minutes_is_not_told(desk):
    desk.frees = [100 - n for n in range(100)]          # 1 GB a minute: never more than 5 GB within 5 minutes
    code, out, _ = desk.run("wait", "--falling", "10", "--within", "5", "--every", "60", "--timeout", "1800")
    assert (code, out) == (5, "")


def test_room_that_came_back_is_counted_from_its_highest(desk):
    desk.frees = [50, 90, 85, 79]
    code, out, _ = desk.run("wait", "--falling", "10", "--within", "5")
    assert code == 0 and "down 11.0 GB" in out and desk.looks == 4


def test_both_conditions_may_stand_and_the_line_says_which_was_met(desk):
    desk.frees = [30, 15]
    code, out, _ = desk.run("wait", "--below", "20", "--falling", "100", "--within", "5")
    assert code == 0 and "under the mark of 20 GB" in out.splitlines()[0]


@pytest.mark.parametrize("argv", [
    ["wait"], ["wait", "--falling", "10"], ["wait", "--within", "5"], ["wait", "--below", "0"],
    ["wait", "--below", "-1"], ["wait", "--below", "nan"], ["wait", "--below", "20", "--every", "0.5"],
    ["wait", "--below", "20", "--timeout", "-1"], ["wait", "--below", "20", "--below", "30"],
    ["wait", "--belo", "20"], ["status", "--jso"], [],
])
def test_a_wrong_argument_is_refused_before_the_disk_is_asked(desk, argv):
    code, out, err = desk.run(*argv)
    assert (code, out) == (2, "") and err and desk.looks == 0


# the likely cause

def test_the_line_comes_before_the_search_for_the_cause(desk, monkeypatch):
    said = []

    def search(*_args):
        said.append(sys.stdout.getvalue())
        return [], False

    monkeypatch.setattr(desk.disk, "largest", search)
    desk.frees = [1]
    assert desk.run("wait", "--below", "20")[0] == 0
    assert said and said[0].startswith("Disk: 1.0 GB free")


def test_the_largest_files_written_lately_are_named_five_at_most(desk):
    for number in range(1, 8):
        desk.file("new%d" % number, size=number * 2000000)
    desk.file("old", size=50000000, age=16 * 60)
    desk.frees = [1]
    lines = desk.run("wait", "--below", "20")[1].splitlines()
    assert lines[1] == "Largest files written in the last 15 minutes:"
    assert [line.split(os.sep)[-1] for line in lines[2:]] == ["new7", "new6", "new5", "new4", "new3"]
    assert lines[2].split()[:2] == ["13", "MB"]


def test_a_sparse_file_counts_for_what_it_takes_on_the_disk(desk):
    desk.file("sparse", size=3 * GB, data=False)
    desk.file("real", size=2000000)
    desk.frees = [1]
    lines = desk.run("wait", "--below", "20")[1].splitlines()
    assert lines[2].endswith(os.sep + "real")


def test_a_file_that_vanishes_and_a_folder_that_cannot_be_read_do_no_harm(desk, monkeypatch):
    desk.file("here", size=2000000)
    desk.file("gone", size=9000000)
    locked = desk.searched / "locked"
    locked.mkdir()
    os.chmod(locked, 0)

    def stat(path, **kwargs):
        if str(path).endswith("gone"):
            raise FileNotFoundError(2, "gone")
        return os.stat(path, **kwargs)

    monkeypatch.setattr(desk.disk, "stat", stat)
    desk.frees = [1]
    try:
        code, out, err = desk.run("wait", "--below", "20")
    finally:
        os.chmod(locked, 0o700)
    assert code == 0 and "here" in out and "gone" not in out and err == ""


def test_links_are_not_followed_and_names_are_made_printable(desk):
    outside = desk.tmp / "outside"
    outside.mkdir()
    (outside / "elsewhere").write_bytes(b"x" * 9000000)
    (desk.searched / "link").symlink_to(outside)
    desk.file("bad\x1b\nname", size=2000000)
    desk.frees = [1]
    out = desk.run("wait", "--below", "20")[1]
    assert "elsewhere" not in out and "bad??name" in out and len(out.splitlines()) == 3


def test_no_file_written_lately_is_said(desk):
    desk.file("old", age=3600)
    desk.frees = [1]
    assert desk.run("wait", "--below", "20")[1].splitlines()[1] == (
        "No file written in the last 15 minutes was found where it looked: %s" % desk.searched)


def test_a_search_that_takes_too_long_says_so_and_the_wait_still_ends(desk, monkeypatch):
    for number in range(3):
        desk.file("d%d/f" % number, size=2000000)
    ticks = iter(range(0, 10000, 6))        # every look at the search's clock is 6 s later
    monkeypatch.setattr(desk.disk, "monotonic", lambda: next(ticks))
    desk.frees = [1]
    code, out, _ = desk.run("wait", "--below", "20")
    assert code == 0 and out.startswith("Disk: 1.0 GB free")
    assert out.splitlines()[-1] == "The search was stopped after 10 seconds: there may be others."


def test_it_writes_nothing(desk):
    desk.file("a", size=2000000)
    before = sorted(str(path) for path in desk.tmp.rglob("*"))
    desk.frees = [1]
    desk.run("wait", "--below", "20")
    desk.run("status")
    assert sorted(str(path) for path in desk.tmp.rglob("*")) == before


# the command itself

def test_the_command_runs_as_a_program_and_help_names_its_verbs():
    done = subprocess.run([sys.executable, str(COMMAND), "--help"], capture_output=True, text=True, timeout=30, check=False)
    assert done.returncode == 0 and "status" in done.stdout and "wait" in done.stdout


def test_the_real_room_of_a_folder_is_free_no_more_than_the_whole(tmp_path):
    found = importlib.import_module("lobstertools.disk").room(str(tmp_path))
    assert 0 <= found.free <= found.total


def test_the_room_of_a_folder_that_is_not_there_is_not_known(tmp_path):
    assert importlib.import_module("lobstertools.disk").room(str(tmp_path / "none")) is None


# What must never hold the warning back

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_other_apps_folders_are_not_entered(desk, monkeypatch):
    # macOS asks the person before a program may look in these, and the program waits for the answer
    monkeypatch.setenv("HOME", str(desk.searched))
    for folder in ("Containers", "Group Containers"):
        desk.file(os.path.join("Library", folder, "app", "theirs"), size=9000000)
    desk.file(os.path.join("Library", "Caches", "cached"), size=2000000)
    desk.frees = [1]
    out = desk.run("wait", "--below", "20")[1]
    assert "theirs" not in out and "cached" in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_folder_that_never_answers_does_not_hold_the_wait(desk, monkeypatch):
    desk.file("a-found", size=2000000)
    desk.file(os.path.join("z", "stuck"), size=2000000)
    answered = threading.Event()

    def stat(path, **kwargs):
        if str(path).endswith("stuck"):
            answered.wait(20)           # longer than the search is given; bounded, so that no test hangs
        return os.stat(path, **kwargs)

    monkeypatch.setattr(desk.disk, "stat", stat)
    monkeypatch.setattr(desk.disk, "SEARCH", 0.2)
    monkeypatch.setattr(desk.disk, "GRACE", 0.2, raising=False)
    desk.frees = [1]
    started = time.monotonic()
    code, out, _ = desk.run("wait", "--below", "20")
    answered.set()
    assert code == 0 and time.monotonic() - started < 5
    assert "a-found" in out and out.splitlines()[-1].startswith("The search was stopped")
