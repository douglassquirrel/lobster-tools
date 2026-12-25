"""whole: files written whole, and a stop held back over a few steps (Request 66). Every order of stop and fault is tried with
stopeach, which finds the calls to the system by running."""
import errno
import os
import pathlib
import re
import signal
import stat
import threading

import pytest

from lobstertools import stopeach

FULL = OSError(errno.ENOSPC, "No space left on device")
STOPS = [signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGQUIT]
EITHER = pytest.mark.parametrize("stop", [signal.SIGTERM, FULL], ids=["a stop", "a full disk"])


@pytest.fixture(autouse=True)
def signals_as_they_were():
    """A test that fails may leave the process with its signals shut off, and the tests after it would fail for that."""
    mask, before = signal.pthread_sigmask(signal.SIG_BLOCK, []), {signum: signal.getsignal(signum) for signum in STOPS}
    yield
    for signum, handler in before.items():
        signal.signal(signum, handler)
    signal.pthread_sigmask(signal.SIG_SETMASK, mask)


@pytest.fixture(autouse=True)
def without_the_macs_slow_flush(request, monkeypatch):
    """F_FULLFSYNC waits for the drive itself: some 10 ms a time, a thousand times in these tests."""
    if "whole_as_it_is" not in request.fixturenames:
        from lobstertools import whole
        monkeypatch.setattr(whole, "FULL", None)


@pytest.fixture
def whole_as_it_is():
    """Asked for by a test that wants the module as it is."""


class Pond:
    """A folder with an invented film: film, credits, licences; made anew for each run."""

    def __init__(self, folder):
        self.folder = folder

    def path(self, name):
        return str(self.folder / name)

    def make(self, **texts):
        for name in os.listdir(self.folder):
            os.chmod(self.path(name), 0o644)
            os.remove(self.path(name))
        for name, text in texts.items():
            (self.folder / name).write_text(text)

    def there(self):
        return {name: (self.folder / name).read_text() for name in sorted(os.listdir(self.folder))}


@pytest.fixture
def pond(tmp_path):
    return Pond(tmp_path)


@pytest.fixture
def no_links(monkeypatch):
    """A disk without hard links, as exFAT answers."""
    def link(*_, **__):
        raise OSError(errno.ENOTSUP, "Operation not supported")
    monkeypatch.setattr(os, "link", link)


# write_whole

def test_a_file_is_written_whole_and_keeps_its_mode(pond):
    from lobstertools import whole
    pond.make(film="old")
    os.chmod(pond.path("film"), 0o640)
    whole.write_whole(pond.path("film"), b"new")
    assert pond.there() == {"film": "new"} and os.stat(pond.path("film")).st_mode & 0o777 == 0o640


def test_a_file_that_was_not_there_has_the_mode_any_new_file_has(pond):
    from lobstertools import whole
    (pond.folder / "plain").write_text("x")
    whole.write_whole(pond.path("film"), b"new")
    assert os.stat(pond.path("film")).st_mode == os.stat(pond.path("plain")).st_mode


def test_a_link_stays_a_link_and_its_file_is_written(pond):
    from lobstertools import whole
    pond.make(real="old")
    os.symlink("real", pond.path("film"))
    whole.write_whole(pond.path("film"), b"new")
    assert os.readlink(pond.path("film")) == "real" and pond.there() == {"film": "new", "real": "new"}


@EITHER
def test_a_file_stopped_anywhere_is_the_old_or_the_new_and_nothing_is_beside_it(pond, stop):
    from lobstertools import whole

    def look(ended):
        assert pond.there() in ({"film": "old"}, {"film": "new"})
        if isinstance(ended, OSError) and not getattr(ended, "done", False):
            assert pond.there() == {"film": "old"}

    places = stopeach.after_each(lambda: whole.write_whole(pond.path("film"), b"new"), look, stop, scene=lambda: pond.make(film="old"))
    assert {"posix.fsync", "posix.replace"} <= set(places)


def test_what_could_not_be_removed_is_named(pond, monkeypatch):
    from lobstertools import whole
    pond.make(film="old")

    def refused(*_, **__):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(os, "replace", refused)
    monkeypatch.setattr(os, "remove", refused)
    with pytest.raises(whole.NotPut) as caught:
        whole.write_whole(pond.path("film"), b"new")
    (left,) = caught.value.left
    assert os.path.dirname(left) == str(pond.folder) and pathlib.Path(left).read_text() == "new"
    assert str(caught.value) == "%s is not written: Input/output error; left behind: %s" % (pond.path("film"), left)
    assert caught.value.errno == errno.EIO


# put_if_free

def test_a_free_name_is_given_and_a_taken_one_is_not(pond):
    from lobstertools import whole
    pond.make(ready="new")
    whole.put_if_free(pond.path("ready"), pond.path("film"))
    assert pond.there() == {"film": "new"}
    pond.make(ready="new", film="theirs")
    with pytest.raises(FileExistsError):
        whole.put_if_free(pond.path("ready"), pond.path("film"))
    assert pond.there() == {"film": "theirs", "ready": "new"}


def test_on_a_disk_without_links_too(pond, no_links):
    test_a_free_name_is_given_and_a_taken_one_is_not(pond)


def test_a_name_somebody_takes_just_before_stays_theirs(pond, monkeypatch):
    from lobstertools import whole
    link = os.link

    def theirs_first(ready, path):
        (pond.folder / "film").write_text("theirs")
        link(ready, path)

    pond.make(ready="new")
    monkeypatch.setattr(os, "link", theirs_first)
    with pytest.raises(FileExistsError):
        whole.put_if_free(pond.path("ready"), pond.path("film"))
    assert pond.there() == {"film": "theirs", "ready": "new"}


@EITHER
@pytest.mark.parametrize("links", [True, False])
def test_a_name_stopped_anywhere_is_whole_or_free(pond, stop, links, request):
    from lobstertools import whole
    if not links:
        request.getfixturevalue("no_links")

    def look(ended):
        assert pond.there() in ({"film": "new"}, {"ready": "new"})
        if isinstance(ended, OSError) and not getattr(ended, "done", False):
            assert pond.there() == {"ready": "new"}

    stopeach.after_each(lambda: whole.put_if_free(pond.path("ready"), pond.path("film")), look, stop, scene=lambda: pond.make(ready="new"))


# put_together

OLD = {"credits": "old", "film": "old", "licences": "old"}
NEW = {"credits": "new", "film": "new", "licences": "new"}
READY = {"credits.r": "new", "film.r": "new", "licences.r": "new"}


def put_all(pond):
    """The three finished files, each to its name; the film is the main one."""
    from lobstertools import whole
    whole.put_together([(pond.path(name + ".r"), pond.path(name)) for name in ("licences", "credits")], (pond.path("film.r"), pond.path("film")))


@pytest.mark.parametrize("before", [OLD, {}, {"film": "old"}, {"credits": "old"}])
def test_several_files_are_put_and_nothing_is_left_beside_them(pond, before):
    pond.make(**before, **READY)
    put_all(pond)
    assert pond.there() == NEW


@EITHER
@pytest.mark.parametrize("before", [OLD, {}, {"film": "old", "credits": "old"}])
def test_several_files_stopped_anywhere_are_all_the_old_or_all_the_new(pond, stop, before):
    from lobstertools import whole

    def look(ended):
        named = {os.path.basename(path) for path in ended.left} if isinstance(ended, whole.NotPut) else set()
        there = {name: text for name, text in pond.there().items() if name not in named}
        assert there in (NEW, dict(before, **READY))

    stopeach.after_each(lambda: put_all(pond), look, stop, scene=lambda: pond.make(**before, **READY))


def test_the_main_file_is_never_there_without_the_others_even_after_a_kill(pond, monkeypatch):
    """A kill cannot be caught: what a run has done up to each of its renames is looked at from outside."""
    replace, seen = os.replace, []

    def looked_at(one, other):
        replace(one, other)
        there = pond.there()
        if "film" in there:
            seen.append({name: there.get(name) for name in OLD})

    monkeypatch.setattr(os, "replace", looked_at)
    pond.make(**OLD, **READY)
    put_all(pond)
    assert seen == [NEW]


def test_an_old_file_set_aside_that_cannot_be_removed_is_named_and_the_new_ones_stay(pond, monkeypatch):
    from lobstertools import whole

    def refused(path):
        raise OSError(errno.EIO, "Input/output error")

    pond.make(**OLD, **READY)
    monkeypatch.setattr(os, "remove", refused)
    with pytest.raises(whole.NotPut, match="the files are put, but Input/output error; left behind: ") as caught:
        put_all(pond)
    assert caught.value.done and len(caught.value.left) == 3 and {name: pond.there()[name] for name in NEW} == NEW


# held_back

@pytest.fixture
def acted():
    """The stops acted on, by a handler that was there before."""
    seen = []
    before = {signum: signal.signal(signum, lambda signum, frame: seen.append(signum)) for signum in STOPS}
    yield seen
    for signum, handler in before.items():
        signal.signal(signum, handler)


@pytest.mark.parametrize("signum", STOPS)
def test_each_different_stop_is_acted_on_after_the_steps_and_once(acted, signum):
    from lobstertools import whole
    handlers = [signal.getsignal(one) for one in STOPS]
    with whole.held_back():
        signal.raise_signal(signum)
        for one in (signal.SIGTERM, signal.SIGHUP):
            signal.raise_signal(one)
        signal.raise_signal(signum)
        assert acted == []
    assert acted == list(dict.fromkeys([signum, signal.SIGTERM, signal.SIGHUP]))
    assert [signal.getsignal(one) for one in STOPS] == handlers


def test_one_inside_another_waits_for_the_outer_one(acted):
    from lobstertools import whole
    with whole.held_back():
        with whole.held_back():
            signal.raise_signal(signal.SIGHUP)
        assert acted == []
    assert acted == [signal.SIGHUP]


def test_a_stop_that_was_ignored_stays_ignored(acted):
    from lobstertools import whole
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    with whole.held_back():
        assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
        signal.raise_signal(signal.SIGHUP)
    assert acted == []


def test_an_error_in_the_steps_comes_through_and_the_stop_too(acted):
    from lobstertools import whole
    with pytest.raises(KeyError), whole.held_back():
        signal.raise_signal(signal.SIGTERM)
        raise KeyError("x")
    assert acted == [signal.SIGTERM]


def test_in_another_thread_it_holds_nothing_and_harms_nothing(acted):
    from lobstertools import whole
    done = []

    def work():
        with whole.held_back():
            done.append(True)

    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    assert done == [True]


def test_stopped_anywhere_the_steps_are_all_done_or_none_and_the_handlers_are_back(pond):
    from lobstertools import whole
    before = [signal.getsignal(one) for one in STOPS if one != signal.SIGTERM]

    def steps():
        with whole.held_back():
            os.rename(pond.path("a"), pond.path("b"))
            os.rename(pond.path("b"), pond.path("c"))

    def look(ended):
        assert pond.there() in ({"a": "x"}, {"c": "x"})
        assert [signal.getsignal(one) for one in STOPS if one != signal.SIGTERM] == before
        assert not signal.pthread_sigmask(signal.SIG_BLOCK, [])

    stopeach.after_each(steps, look, signal.SIGTERM, scene=lambda: pond.make(a="x"))


def test_a_program_started_inside_can_still_be_stopped(pond):
    from lobstertools import whole
    with whole.held_back():
        assert not signal.pthread_sigmask(signal.SIG_BLOCK, [])


# What the fresh reading of 624d46e found (gardener, 25 December 2026)

class Alarm(BaseException):
    """What a handler of the caller's own raises, for a signal that is not held back."""


def test_text_given_for_bytes_leaves_nothing_beside(pond):
    from lobstertools import whole
    pond.make(film="old")
    with pytest.raises(TypeError):
        whole.write_whole(pond.path("film"), "text")
    assert pond.there() == {"film": "old"}


@pytest.mark.parametrize("error", [Alarm("rang"), KeyError("x")])
def test_any_error_at_any_call_is_undone(pond, error):
    def look(ended):
        named = {os.path.basename(path) for path in getattr(ended, "left", [])}
        assert {name: text for name, text in pond.there().items() if name not in named} in (NEW, dict(OLD, **READY))

    stopeach.after_each(lambda: put_all(pond), look, error, scene=lambda: pond.make(**OLD, **READY))


def test_paths_of_pathlib_are_named_as_well(pond, monkeypatch):
    from lobstertools import whole

    def refused(*_, **__):
        raise OSError(errno.EIO, "Input/output error")

    pond.make(ready="new")
    monkeypatch.setattr(os, "remove", refused)
    with pytest.raises(whole.NotPut) as caught:
        whole.put_if_free(pond.folder / "ready", pond.folder / "film")
    assert caught.value.left == [pond.path("film")] and not caught.value.done


def test_finished_files_are_flushed_first_and_the_old_ones_removed_last(pond, monkeypatch):
    from lobstertools import whole
    done = []
    for name in ("replace", "remove"):
        real = getattr(os, name)
        monkeypatch.setattr(os, name, lambda *paths, real=real, name=name: (real(*paths), done.append((name, os.path.basename(paths[-1])))))
    monkeypatch.setattr(whole, "to_disk", lambda path: done.append(("flush", os.path.basename(path))))
    monkeypatch.setattr(whole, "settle", lambda folder: done.append(("settle", "")))
    pond.make(film="old", credits="old", **READY)
    put_all(pond)
    assert [name if name in ("flush", "settle") else "%s %s" % (name, path.split(".old-")[0]) for name, path in done] == [
        "flush", "flush", "flush", "replace .film", "settle", "replace .credits", "replace licences", "replace credits", "settle",
        "replace film", "settle", "remove .film", "remove .credits", "settle"]


@pytest.mark.parametrize(("others", "main", "why"), [
    ([("a.r", "x")], ("b.r", "x"), "x comes twice"), ([("a.r", "Film")], ("b.r", "film"), "film comes twice"),
    ([("a.r", "b.r")], ("b.r", "c"), "b.r comes twice"), ([("a.r", "x")], ("a.r", "y"), "a.r comes twice"),
    ([("a.r", "x")], ("none.r", "y"), "none.r"), ([("a.r", "x")], ("folder", "y"), "folder is no file"),
    ([("a.r", "folder")], ("b.r", "y"), "folder is a folder")])
def test_what_cannot_go_well_is_refused_before_anything_is_moved(tmp_path, others, main, why):
    from lobstertools import whole
    (tmp_path / "folder").mkdir()
    for name in ("a.r", "b.r"):
        (tmp_path / name).write_text(name)
    before = sorted(os.listdir(tmp_path))
    with pytest.raises((ValueError, OSError), match=re.escape(why)):
        whole.put_together([(tmp_path / one, tmp_path / other) for one, other in others], (tmp_path / main[0], tmp_path / main[1]))
    assert sorted(os.listdir(tmp_path)) == before and (tmp_path / "a.r").read_text() == "a.r"


def test_when_one_cannot_be_put_back_what_hangs_on_it_is_left_and_named(pond, monkeypatch):
    """The new credits cannot go back to their ready name, so the old ones are not put over them, and the old film stays aside."""
    from lobstertools import whole
    replace = os.replace

    def broken(one, other):
        if one.endswith("film.r") or (one.endswith("credits") and other.endswith("credits.r")):
            raise OSError(errno.EIO, "Input/output error")
        replace(one, other)

    pond.make(**OLD, **READY)
    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(whole.NotPut) as caught:
        put_all(pond)
    there, left = pond.there(), [os.path.basename(path) for path in caught.value.left]
    assert there["credits"] == "new" and "film" not in there and there["licences"] == "old"
    assert [name.split(".old-")[0] for name in left] == ["credits", ".credits", ".film"] and all(name in there for name in left)


def test_an_error_of_write_whole_names_the_callers_file(pond):
    from lobstertools import whole
    with pytest.raises(FileNotFoundError) as caught:
        whole.write_whole(pond.path("nowhere/film"), b"x")
    assert caught.value.filename == os.path.realpath(pond.path("nowhere/film"))


def test_a_folder_the_disk_cannot_flush_is_passed_over_and_a_real_fault_is_said(pond, monkeypatch):
    from lobstertools import whole
    fsync, answer = os.fsync, [errno.EINVAL]

    def folders_fail(held):
        if stat.S_ISDIR(os.fstat(held).st_mode):
            raise OSError(answer[0], "said the disk")
        fsync(held)

    monkeypatch.setattr(os, "fsync", folders_fail)
    whole.write_whole(pond.path("film"), b"one")
    answer[0] = errno.EIO
    with pytest.raises(whole.NotPut, match="film is written, but said the disk") as caught:
        whole.write_whole(pond.path("film"), b"two")
    assert caught.value.done and caught.value.left == [] and pond.there() == {"film": "two"}


def test_a_handler_that_raises_while_the_handlers_go_back_leaves_none_of_ours(acted, monkeypatch):
    from lobstertools import whole
    real, rang, before = signal.signal, [], [signal.getsignal(one) for one in STOPS]

    def ringing(signum, handler):
        if signum == signal.SIGTERM and handler in before and not rang:
            rang.append(True)
            raise Alarm("rang")
        return real(signum, handler)

    with pytest.raises(Alarm), whole.held_back():
        monkeypatch.setattr(signal, "signal", ringing)
    monkeypatch.undo()
    assert [signal.getsignal(one) for one in STOPS] == before
    assert not signal.pthread_sigmask(signal.SIG_BLOCK, [])


def test_a_stop_as_the_mask_is_set_does_not_leave_the_mask(acted, monkeypatch):
    from lobstertools import whole
    real, rang = signal.pthread_sigmask, []

    def ringing(how, signals):
        got = real(how, signals)
        if how == signal.SIG_BLOCK and signals and not rang:
            rang.append(True)
            raise Alarm("rang")
        return got

    monkeypatch.setattr(signal, "pthread_sigmask", ringing)
    with pytest.raises(Alarm), whole.held_back():
        pass
    monkeypatch.undo()
    assert not signal.pthread_sigmask(signal.SIG_BLOCK, [])


def test_on_a_mac_the_drive_itself_is_told_to_write(pond, monkeypatch, whole_as_it_is):
    import fcntl

    from lobstertools import whole
    told = []
    monkeypatch.setattr(fcntl, "fcntl", lambda held, what: told.append(what))
    whole.write_whole(pond.path("film"), b"new")
    assert told == ([fcntl.F_FULLFSYNC] * 2 if hasattr(fcntl, "F_FULLFSYNC") else [])


# What the second reading, of e5195d6, found (gardener, 25 December 2026)

WAYS = {
    "write_whole": (lambda whole, pond: whole.write_whole(pond.path("film"), b"new"), {"film": "old"}, {"film": "new"}),
    "put_if_free": (lambda whole, pond: whole.put_if_free(pond.path("ready"), pond.path("film")), {"ready": "new"}, {"film": "new"}),
    "put_together": (lambda whole, pond: put_all(pond), dict(OLD, **READY), NEW)}


@pytest.mark.parametrize(("name", "links"), [("write_whole", True), ("put_if_free", True), ("put_if_free", False), ("put_together", True)])
def test_a_time_limit_that_raises_just_after_any_call_loses_nothing(pond, name, links, request):
    """SIGALRM with a handler of the caller's own, which raises between a step and the note of it."""
    from lobstertools import whole
    if not links:
        request.getfixturevalue("no_links")
    run, before, after = WAYS[name]

    def look(ended):
        assert pond.there() in (before, after) and not isinstance(ended, whole.NotPut)

    stopeach.after_each(lambda: run(whole, pond), look, signal.SIGALRM, scene=lambda: pond.make(**before))


@pytest.fixture
def tidied_away(monkeypatch):
    """Somebody removes the ready name just as the file has its new one."""
    link = os.link

    def link_and_tidy(ready, path):
        link(ready, path)
        os.unlink(ready)

    monkeypatch.setattr(os, "link", link_and_tidy)


def test_a_ready_name_somebody_tidied_away_does_not_cost_the_finished_file(pond, tidied_away):
    from lobstertools import whole
    pond.make(ready="new")
    whole.put_if_free(pond.path("ready"), pond.path("film"))
    assert pond.there() == {"film": "new"}


def test_the_last_name_of_a_finished_file_is_never_undone(pond, tidied_away, monkeypatch):
    """The ready name is gone, and then the disk refuses: the file stays under its new name, and that is said."""
    from lobstertools import whole

    def refused(folder):
        raise OSError(errno.EIO, "Input/output error")

    pond.make(ready="new")
    monkeypatch.setattr(whole, "settle", refused)
    with pytest.raises(whole.NotPut) as caught:
        whole.put_if_free(pond.path("ready"), pond.path("film"))
    assert pond.there() == {"film": "new"} and caught.value.left == [pond.path("film")] and not caught.value.done


@pytest.fixture
def drive(pond, monkeypatch):
    """A drive that answers the full flush with an error: the function sets which."""
    from lobstertools import whole

    def answers(name):
        def told(held, what):
            raise OSError(getattr(errno, name), "said the drive")
        monkeypatch.setattr(whole.fcntl, "fcntl", told)

    monkeypatch.setattr(whole, "FULL", 51)
    pond.make(**OLD, **READY)
    return answers


@pytest.mark.parametrize("answer", ["EIO", "ENOSPC"])
def test_a_drive_that_says_it_has_not_written_keeps_the_old_files(pond, drive, answer):
    drive(answer)
    with pytest.raises(OSError, match="said the drive"):
        put_all(pond)
    assert pond.there() == dict(OLD, **READY)


@pytest.mark.parametrize("answer", ["EINVAL", "ENOTSUP", "EOPNOTSUPP", "ENOTTY"])
def test_a_disk_that_does_not_know_the_full_flush_is_passed_over(pond, drive, answer):
    drive(answer)
    put_all(pond)
    assert pond.there() == NEW


def test_one_place_by_two_spellings_of_its_folder_is_refused(tmp_path):
    from lobstertools import whole
    (tmp_path / "Out").mkdir()
    if not (tmp_path / "out").exists():
        pytest.skip("this disk tells Out from out")
    for name in ("a.r", "b.r"):
        (tmp_path / name).write_text(name)
    with pytest.raises(ValueError, match="comes twice"):
        whole.put_together([(tmp_path / "a.r", tmp_path / "Out" / "x")], (tmp_path / "b.r", tmp_path / "out" / "x"))
    assert (tmp_path / "a.r").read_text() == "a.r" and (tmp_path / "b.r").read_text() == "b.r" and not os.listdir(tmp_path / "Out")


@pytest.mark.parametrize("twins", [("credits", "licences"), ("credits.r", "licences.r")])
def test_two_names_of_one_file_may_both_be_old_or_both_be_ready(pond, twins):
    pond.make(**OLD, **READY)
    os.remove(pond.path(twins[1]))
    os.link(pond.path(twins[0]), pond.path(twins[1]))
    put_all(pond)
    assert pond.there() == NEW


def test_a_ready_file_that_is_a_target_too_by_another_name_is_refused(pond):
    pond.make(**OLD, **READY)
    os.remove(pond.path("credits"))
    os.link(pond.path("film.r"), pond.path("credits"))
    with pytest.raises(ValueError, match="comes twice"):
        put_all(pond)


def test_every_signal_with_a_handler_of_the_programs_own_is_held_back_and_no_other():
    from lobstertools import whole
    rang = []
    before = signal.signal(signal.SIGALRM, lambda signum, frame: rang.append(signum))
    try:
        with whole.held_back():
            signal.raise_signal(signal.SIGALRM)
            assert rang == [] and signal.getsignal(signal.SIGUSR1) == signal.SIG_DFL
        assert rang == [signal.SIGALRM]
    finally:
        signal.signal(signal.SIGALRM, before)


def test_a_stop_noted_is_acted_on_also_when_putting_a_handler_back_raises(acted, monkeypatch):
    from lobstertools import whole
    real, rang, before = signal.signal, [], [signal.getsignal(one) for one in STOPS]

    def ringing(signum, handler):
        if handler in before and not rang:
            rang.append(True)
            raise Alarm("rang")
        return real(signum, handler)

    with pytest.raises(Alarm), whole.held_back():
        signal.raise_signal(signal.SIGTERM)
        monkeypatch.setattr(signal, "signal", ringing)
    monkeypatch.undo()
    assert acted == [signal.SIGTERM]


def test_not_put_comes_out_of_another_process_as_it_was():
    import pickle

    from lobstertools import whole
    error = pickle.loads(pickle.dumps(whole.NotPut("x is put, but ", OSError(errno.EIO, "said the disk"), ["y"], done=True)))
    assert (type(error), str(error), error.left, error.done, error.errno) == (
        whole.NotPut, "x is put, but said the disk; left behind: y", ["y"], True, errno.EIO)


@pytest.mark.parametrize("name", ["write_whole", "put_if_free"])
def test_a_file_just_made_is_undone_also_when_the_with_around_it_cannot_begin(pond, name, no_links, monkeypatch):
    """Python 3.14 and newer tell of the start of a `with` as of a call, so stopeach puts an error there."""
    from lobstertools import whole

    class Opened:
        def __init__(self, path, how):
            self.handle = open(path, how)      # noqa: SIM115  (closed below)

        def __enter__(self):
            self.handle.close()
            raise OSError(errno.EIO, "Input/output error")

        def __exit__(self, *_):
            """Never come to."""

        def close(self):
            self.handle.close()
            raise OSError(errno.EIO, "Input/output error")

    run, before, _ = WAYS[name]
    pond.make(**before)
    monkeypatch.setattr(whole, "open", Opened, raising=False)
    with pytest.raises(OSError, match="Input/output error"):
        run(whole, pond)
    assert pond.there() == before


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_held_back_gives_what_has_come_so_far(acted):
    """For who waits inside it, and must know that a stop is there (Request 67)."""
    from lobstertools import whole
    with whole.held_back() as came:
        assert came == []
        signal.raise_signal(signal.SIGHUP)
        assert came == [signal.SIGHUP] and acted == []
    assert acted == [signal.SIGHUP]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_held_back_in_another_thread_gives_an_empty_list():
    from lobstertools import whole
    seen = []

    def work():
        with whole.held_back() as came:
            seen.append(came)

    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    assert seen == [[]]
