"""stopeach.after_each: a function is run again and again, and stopped at each of its calls to the system in turn (Request 66)."""
import errno
import fcntl
import os
import signal
import subprocess
import sys

import pytest

FULL = OSError(errno.ENOSPC, "No space left on device")


@pytest.fixture
def scene(tmp_path):
    """A function that makes the scene anew: `text` holds "old", and `new` holds "new"."""
    def make():
        for name in os.listdir(tmp_path):
            os.remove(str(tmp_path / name))
        (tmp_path / "text").write_text("old")
        (tmp_path / "new").write_text("new")
    make.folder = tmp_path
    make.text = str(tmp_path / "text")
    make.new = str(tmp_path / "new")
    return make


def there(scene):
    return {name: (scene.folder / name).read_text() for name in sorted(os.listdir(scene.folder))}


@pytest.mark.parametrize("stop", [signal.SIGTERM, FULL])
def test_a_gap_between_two_calls_is_found_and_its_place_said(scene, stop):
    from lobstertools import stopeach

    def gap():
        os.rename(scene.text, scene.text + ".old")
        os.rename(scene.new, scene.text)

    def look(ended):
        assert "text" in there(scene)

    with pytest.raises(AssertionError, match=r"stopped at posix\.rename, call \d of the run"):
        stopeach.after_each(gap, look, stop, scene=scene)


def test_a_function_with_no_gap_passes_and_each_place_is_told(scene):
    from lobstertools import stopeach
    seen = []

    def sound():
        with open(scene.new, "w") as handle:
            handle.write("newer")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(scene.new, scene.text)

    def look(ended):
        seen.append((type(ended).__name__, there(scene)["text"]))
        assert there(scene)["text"] in ("old", "newer")

    places = stopeach.after_each(sound, look, signal.SIGTERM, scene=scene)
    assert [place.split(".")[-1] for place in places if "enter" not in place] == [
        "open", "write", "flush", "fileno", "fsync", "__exit__", "replace"]
    assert seen[0] == ("NoneType", "newer") and seen[-1] == ("Stopped", "newer")
    assert [text for _, text in seen[1:-1]] == ["old"] * (len(places) - 1)


def test_an_error_stands_in_place_of_the_call_which_is_not_made(scene):
    from lobstertools import stopeach
    seen = []

    def look(ended):
        seen.append((ended, there(scene)["text"]))

    assert stopeach.after_each(lambda: os.replace(scene.new, scene.text), look, FULL, scene=scene) == ["posix.replace"]
    assert seen == [(None, "new"), (FULL, "old")]


def test_a_program_started_is_a_call_too(scene):
    from lobstertools import stopeach
    places = stopeach.after_each(lambda: subprocess.run(["/usr/bin/true"], check=False), lambda ended: None, FULL, scene=scene)
    assert "_posixsubprocess.fork_exec" in places


def test_what_only_reckons_or_writes_to_memory_is_no_call(scene):
    import io

    from lobstertools import stopeach
    assert stopeach.after_each(lambda: (os.fspath("a"), os.path.join("a", "b"), io.StringIO().write("x"), os.getpid(), os.stat(scene.new)),
                               lambda ended: None, FULL, scene=scene) == ["posix.stat"]


def test_the_handler_and_the_profiler_from_before_are_put_back(scene):
    from lobstertools import stopeach
    before = signal.getsignal(signal.SIGTERM), sys.getprofile()
    stopeach.after_each(lambda: os.replace(scene.new, scene.text), lambda ended: None, signal.SIGTERM, scene=scene)
    assert (signal.getsignal(signal.SIGTERM), sys.getprofile()) == before


def test_a_run_that_fails_of_itself_is_not_taken_for_a_stop(scene):
    from lobstertools import stopeach
    with pytest.raises(FileNotFoundError):
        stopeach.after_each(lambda: os.replace(scene.new + "?", scene.text), lambda ended: None, FULL, scene=scene)


def test_a_run_that_never_comes_to_its_end_is_given_up(scene):
    from lobstertools import stopeach

    def stubborn():
        for _ in range(12):
            os.listdir(str(scene.folder))

    with pytest.raises(AssertionError, match="more than 10 calls to the system"):
        stopeach.after_each(stubborn, lambda ended: None, FULL, scene=scene, most=10)


def test_an_error_is_not_put_in_place_of_a_call_about_signals_but_a_signal_comes_after_one(scene):
    """No disk or network makes those fail, and one left out would leave the test's own process with its signals shut off."""
    from lobstertools import stopeach

    def shut_off():
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGHUP])
        os.replace(scene.new, scene.text)
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)

    assert stopeach.after_each(shut_off, lambda ended: None, FULL, scene=scene) == ["posix.replace"]
    assert "_signal.pthread_sigmask" in stopeach.after_each(shut_off, lambda ended: None, signal.SIGTERM, scene=scene)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, [signal.SIGHUP])


def test_a_last_run_that_fails_of_itself_is_no_end(scene):
    """The stop before left something behind that the scene does not clear, so the run after it refuses at once."""
    from lobstertools import stopeach
    lock = []

    def locking():
        if lock:
            raise RuntimeError("locked")
        lock.append(True)
        os.listdir(str(scene.folder))
        os.listdir(str(scene.folder))
        lock.clear()

    with pytest.raises(AssertionError, match=r"the run after the stop at posix.listdir, call 1, .*RuntimeError: locked"):
        stopeach.after_each(locking, lambda ended: None, signal.SIGTERM, scene=scene)


def test_runs_that_make_other_calls_each_time_are_no_end(scene):
    from lobstertools import stopeach
    times = iter([3, 3, 3, 1, 1])

    def changing():
        for _ in range(next(times)):
            os.listdir(str(scene.folder))

    with pytest.raises(AssertionError, match="the runs do not make the same calls"):
        stopeach.after_each(changing, lambda ended: None, FULL, scene=scene)


def test_a_call_that_calls_python_inside_is_stopped_at_its_own_return(scene):
    from lobstertools import stopeach
    seen = []

    def opener(path, flags):
        return os.open(path, flags | os.O_CREAT)

    def nested():
        handle = open(scene.text + ".part", "wb", opener=opener)      # noqa: SIM115  (the moment after it is what is looked at)
        seen.append("after")
        handle.close()

    counts = []
    places = stopeach.after_each(nested, lambda ended: counts.append((type(ended).__name__, len(seen))) or seen.clear(),
                                 signal.SIGTERM, scene=scene)
    assert places[:2] == ["io.open", "posix.open"] or places[:2] == ["_io.open", "posix.open"]
    assert counts[1] == ("Stopped", 0) and counts[2] == ("Stopped", 0)


def test_whatever_look_raises_the_place_is_said(scene):
    from lobstertools import stopeach
    with pytest.raises(AssertionError, match=r"stopped at posix\.rename, call 1 of the run .*FileNotFoundError"):
        stopeach.after_each(lambda: (os.rename(scene.text, scene.text + "1"), os.rename(scene.text + "1", scene.text)),
                            lambda ended: os.stat(scene.text), signal.SIGTERM, scene=scene)


# What the second reading, of e5195d6, found (gardener, 25 December 2026)

def test_a_wrong_branch_for_ctrl_c_is_found(scene):
    from lobstertools import stopeach

    def wrong():
        try:
            os.replace(scene.new, scene.text)
            os.listdir(str(scene.folder))
        except KeyboardInterrupt:
            os.remove(scene.text)

    with pytest.raises(AssertionError, match=r"stopped at posix\.replace, call 1 of the run"):
        stopeach.after_each(wrong, lambda ended: os.stat(scene.text), signal.SIGINT, scene=scene)


def test_a_keyboard_interrupt_given_as_the_error_does_not_end_the_test(scene):
    from lobstertools import stopeach
    stop, ends = KeyboardInterrupt(), []
    try:
        places = stopeach.after_each(lambda: os.replace(scene.new, scene.text), ends.append, stop, scene=scene)
    except KeyboardInterrupt:       # pytest would take it for a real one, and end
        places = "it came out"
    assert places == ["posix.replace"] and ends == [None, stop]


def test_a_sound_branch_for_ctrl_c_is_run(scene):
    from lobstertools import stopeach
    ends = []

    def sound():
        try:
            os.rename(scene.text, scene.text + ".old")
            os.rename(scene.new, scene.text)
        except KeyboardInterrupt:
            os.replace(scene.text + ".old", scene.text)
            raise

    def look(ended):
        ends.append(ended)
        assert "text" in there(scene)

    assert stopeach.after_each(sound, look, signal.SIGINT, scene=scene) == ["posix.rename"] * 2
    assert [isinstance(ended, KeyboardInterrupt) and isinstance(ended, stopeach.Stopped) for ended in ends] == [False, True, True]


def test_a_ctrl_c_that_is_not_the_stop_given_ends_the_test(scene):
    from lobstertools import stopeach
    times = []

    def interrupted():
        os.listdir(str(scene.folder))
        times.append(True)
        if len(times) == 2:
            raise KeyboardInterrupt
        os.listdir(str(scene.folder))

    with pytest.raises(KeyboardInterrupt):
        stopeach.after_each(interrupted, lambda ended: None, signal.SIGTERM, scene=scene)


def lock_by_number(path, work):
    held = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        work()
    finally:
        os.close(held)


def lock_by_with(path, work):
    with open(path, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        work()


def lock_by_name_alone(path, work):
    held = open(path, "w")      # noqa: SIM115  (closed as the function ends, by Python: what is looked at)
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    work()


@pytest.mark.parametrize("locking", [lock_by_number, lock_by_with])
def test_a_lock_let_go_of_by_the_function_itself_is_free_after_a_stop(scene, tmp_path_factory, locking):
    lock_is_let_go_of(scene, tmp_path_factory, locking, signal.SIGTERM)


@pytest.mark.parametrize(("locking", "stop"), [
    (lock_by_number, FULL), (lock_by_with, FULL), (lock_by_name_alone, FULL), (lock_by_name_alone, signal.SIGTERM)])
def test_a_lock_that_the_scene_does_not_touch_is_let_go_of_between_runs(scene, tmp_path_factory, locking, stop):
    lock_is_let_go_of(scene, tmp_path_factory, locking, stop)


def lock_is_let_go_of(scene, tmp_path_factory, locking, stop):
    from lobstertools import stopeach
    lock = str(tmp_path_factory.mktemp("lock") / "lock")

    def look(ended):
        assert not isinstance(ended, BlockingIOError)

    places = stopeach.after_each(lambda: locking(lock, lambda: os.replace(scene.new, scene.text)), look, stop, scene=scene)
    assert "fcntl.flock" in places and "posix.replace" in places


def test_a_close_that_fails_has_let_go_of_the_file(scene):
    from lobstertools import stopeach
    numbers = []

    def closing():
        numbers.append(os.open(scene.text, os.O_RDONLY))
        os.close(numbers[-1])

    def look(ended):
        with pytest.raises(OSError, match="Bad file descriptor"):
            os.fstat(numbers[-1])

    assert stopeach.after_each(closing, look, FULL, scene=scene) == ["posix.open", "posix.close"]


def test_the_error_given_carries_nothing_from_one_run_to_the_next(scene):
    from lobstertools import stopeach
    carried, stop = [], OSError(errno.ENOSPC, "No space left on device")

    def again():
        carried.append((stop.__traceback__, stop.__context__))
        try:
            os.stat(scene.text + "?")
        except FileNotFoundError:
            os.replace(scene.new, scene.text)

    stopeach.after_each(again, lambda ended: None, stop, scene=scene)
    assert carried == [(None, None)] * 4 and (stop.__traceback__, stop.__context__) == (None, None)


def test_a_run_in_which_no_call_is_seen_is_an_error(scene):
    import functools

    from lobstertools import stopeach
    with pytest.raises(AssertionError, match="nothing was stopped: no call to the system was seen in the run"):
        stopeach.after_each(functools.partial(os.replace, scene.new, scene.text), lambda ended: None, FULL, scene=scene)


def test_a_pytest_fail_in_look_is_told_with_its_place(scene):
    from lobstertools import stopeach

    def look(ended):
        if ended is not None:
            pytest.fail("the film is gone")

    with pytest.raises(AssertionError, match=r"stopped at posix\.replace, call 1 of the run .*the film is gone"):
        stopeach.after_each(lambda: os.replace(scene.new, scene.text), look, FULL, scene=scene)


def test_what_look_raises_after_the_first_run_is_said_to_be_of_that_run(scene):
    from lobstertools import stopeach
    with pytest.raises(AssertionError, match="the first run, which nothing stopped: FileNotFoundError"):
        stopeach.after_each(lambda: os.remove(scene.text), lambda ended: os.stat(scene.text), FULL, scene=scene)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_keyboard_interrupt_the_function_raises_in_answer_to_the_stop_does_not_end_the_test(scene):
    from lobstertools import stopeach
    ends = []

    def answering():
        try:
            os.replace(scene.new, scene.text)
        except KeyboardInterrupt:
            raise KeyboardInterrupt from None

    try:
        places = stopeach.after_each(answering, ends.append, signal.SIGINT, scene=scene)
    except KeyboardInterrupt:       # pytest would take it for a real one, and end
        places = "it came out"
    assert places == ["posix.replace"] and [type(ended) for ended in ends] == [type(None), KeyboardInterrupt]
