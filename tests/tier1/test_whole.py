"""whole: files written whole, and a stop held back over a few steps (Request 66). Every order of stop and fault is tried with
stopeach, which finds the calls to the system by running."""
import errno
import os
import pathlib
import signal
import threading

import pytest

from lobstertools import stopeach

FULL = OSError(errno.ENOSPC, "No space left on device")
STOPS = [signal.SIGTERM, signal.SIGHUP, signal.SIGINT]
EITHER = pytest.mark.parametrize("stop", [signal.SIGTERM, FULL], ids=["a stop", "a full disk"])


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

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_is_written_whole_and_keeps_its_mode(pond):
    from lobstertools import whole
    pond.make(film="old")
    os.chmod(pond.path("film"), 0o640)
    whole.write_whole(pond.path("film"), b"new")
    assert pond.there() == {"film": "new"} and os.stat(pond.path("film")).st_mode & 0o777 == 0o640


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_file_that_was_not_there_has_the_mode_any_new_file_has(pond):
    from lobstertools import whole
    (pond.folder / "plain").write_text("x")
    whole.write_whole(pond.path("film"), b"new")
    assert os.stat(pond.path("film")).st_mode == os.stat(pond.path("plain")).st_mode


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_link_stays_a_link_and_its_file_is_written(pond):
    from lobstertools import whole
    pond.make(real="old")
    os.symlink("real", pond.path("film"))
    whole.write_whole(pond.path("film"), b"new")
    assert os.readlink(pond.path("film")) == "real" and pond.there() == {"film": "new", "real": "new"}


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@EITHER
def test_a_file_stopped_anywhere_is_the_old_or_the_new_and_nothing_is_beside_it(pond, stop):
    from lobstertools import whole

    def look(ended):
        assert pond.there() in ({"film": "old"}, {"film": "new"})
        if isinstance(ended, OSError):
            assert pond.there() == {"film": "old"}

    places = stopeach.after_each(lambda: whole.write_whole(pond.path("film"), b"new"), look, stop, scene=lambda: pond.make(film="old"))
    assert {"posix.fsync", "posix.replace"} <= set(places)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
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

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_free_name_is_given_and_a_taken_one_is_not(pond):
    from lobstertools import whole
    pond.make(ready="new")
    whole.put_if_free(pond.path("ready"), pond.path("film"))
    assert pond.there() == {"film": "new"}
    pond.make(ready="new", film="theirs")
    with pytest.raises(FileExistsError):
        whole.put_if_free(pond.path("ready"), pond.path("film"))
    assert pond.there() == {"film": "theirs", "ready": "new"}


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_on_a_disk_without_links_too(pond, no_links):
    test_a_free_name_is_given_and_a_taken_one_is_not(pond)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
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


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@EITHER
@pytest.mark.parametrize("links", [True, False])
def test_a_name_stopped_anywhere_is_whole_or_free(pond, stop, links, request):
    from lobstertools import whole
    if not links:
        request.getfixturevalue("no_links")

    def look(ended):
        assert pond.there() in ({"film": "new"}, {"ready": "new"})
        if isinstance(ended, OSError):
            assert pond.there() == {"ready": "new"}

    stopeach.after_each(lambda: whole.put_if_free(pond.path("ready"), pond.path("film")), look, stop, scene=lambda: pond.make(ready="new"))


# put_together

OLD = {"credits": "old", "film": "old", "licences": "old"}
NEW = {"credits": "new", "film": "new", "licences": "new"}
READY = {"credits.r": "new", "film.r": "new", "licences.r": "new"}


def together(pond):
    from lobstertools import whole
    whole.put_together([(pond.path(name + ".r"), pond.path(name)) for name in ("licences", "credits", "film")])


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("before", [OLD, {}, {"film": "old"}, {"credits": "old"}])
def test_several_files_are_put_and_nothing_is_left_beside_them(pond, before):
    pond.make(**before, **READY)
    together(pond)
    assert pond.there() == NEW


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@EITHER
@pytest.mark.parametrize("before", [OLD, {}, {"film": "old", "credits": "old"}])
def test_several_files_stopped_anywhere_are_all_the_old_or_all_the_new(pond, stop, before):
    def look(ended):
        assert pond.there() in (NEW, dict(before, **READY))

    stopeach.after_each(lambda: together(pond), look, stop, scene=lambda: pond.make(**before, **READY))


@pytest.mark.xfail(strict=True, reason="waiting for the code")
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
    together(pond)
    assert seen == [NEW]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_old_file_set_aside_that_cannot_be_removed_is_named_and_the_new_ones_stay(pond, monkeypatch):
    from lobstertools import whole

    def refused(path):
        raise OSError(errno.EIO, "Input/output error")

    pond.make(**OLD, **READY)
    monkeypatch.setattr(os, "remove", refused)
    with pytest.raises(whole.NotPut, match="the files are put, but Input/output error; left behind: ") as caught:
        together(pond)
    assert len(caught.value.left) == 3 and {name: pond.there()[name] for name in NEW} == NEW


# held_back

@pytest.fixture
def acted():
    """The stops acted on, by a handler that was there before."""
    seen = []
    before = {signum: signal.signal(signum, lambda signum, frame: seen.append(signum)) for signum in STOPS}
    yield seen
    for signum, handler in before.items():
        signal.signal(signum, handler)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("signum", STOPS)
def test_a_stop_is_acted_on_after_the_steps_and_once(acted, signum):
    from lobstertools import whole
    handlers = [signal.getsignal(one) for one in STOPS]
    with whole.held_back():
        signal.raise_signal(signum)
        signal.raise_signal(signal.SIGTERM)
        assert acted == []
    assert acted == [signum]
    assert [signal.getsignal(one) for one in STOPS] == handlers


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_one_inside_another_waits_for_the_outer_one(acted):
    from lobstertools import whole
    with whole.held_back():
        with whole.held_back():
            signal.raise_signal(signal.SIGHUP)
        assert acted == []
    assert acted == [signal.SIGHUP]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_stop_that_was_ignored_stays_ignored(acted):
    from lobstertools import whole
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    with whole.held_back():
        assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
        signal.raise_signal(signal.SIGHUP)
    assert acted == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_error_in_the_steps_comes_through_and_the_stop_too(acted):
    from lobstertools import whole
    with pytest.raises(KeyError), whole.held_back():
        signal.raise_signal(signal.SIGTERM)
        raise KeyError("x")
    assert acted == [signal.SIGTERM]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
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


@pytest.mark.xfail(strict=True, reason="waiting for the code")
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


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_program_started_inside_can_still_be_stopped(pond):
    from lobstertools import whole
    with whole.held_back():
        assert not signal.pthread_sigmask(signal.SIG_BLOCK, [])
