"""film-director-tools' Request 74: session-check start says the free room on the project's disk, and tells of it when it is
low or not known (PLAN.md "The disk"). The room is given by a function put in place."""
import importlib

import pytest
from test_session_check import env, facts, tell  # noqa: F401  (env: fixture)

GB = 1024 ** 3


def room(monkeypatch, free):
    def given(_path):
        disk = importlib.import_module("lobstertools.disk")
        return None if free is None else disk.Room(int(free * GB), 500 * GB)

    monkeypatch.setattr("lobstertools.disk.room", given)
    monkeypatch.delenv("LOBSTER_DISK_LOW_GB", raising=False)


def about_the_disk(lines):
    return [line for line in lines if line.startswith("disk")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_start_says_the_room_as_a_fact(env, monkeypatch):  # noqa: F811
    room(monkeypatch, 100)
    _, out, _ = env.run("start")
    assert about_the_disk(facts(out)) == ["disk: 100.0 GB free of 500.0 GB"] and about_the_disk(tell(out)) == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_under_20_gb_start_tells_of_it(env, monkeypatch):  # noqa: F811
    room(monkeypatch, 19)
    code, out, _ = env.run("start")
    assert code == 1
    assert about_the_disk(tell(out)) == [
        "disk: only 19.0 GB free on the disk of this folder, under 20 GB: start nothing that writes much"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_room_that_cannot_be_asked_is_told_as_not_known(env, monkeypatch):  # noqa: F811
    room(monkeypatch, None)
    code, out, _ = env.run("start")
    assert code == 3
    assert about_the_disk(tell(out)) == ["disk: the free room on the disk of this folder is not known"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_mark_is_the_setting_where_there_is_one(env, monkeypatch):  # noqa: F811
    room(monkeypatch, 40)
    (env.home / ".lobster-tools.conf").write_text("DISK_LOW_GB=50\n", encoding="utf-8")
    _, out, _ = env.run("start")
    assert about_the_disk(tell(out)) == [
        "disk: only 40.0 GB free on the disk of this folder, under 50 GB: start nothing that writes much"]


def test_end_does_not_ask_of_the_disk(env, monkeypatch):  # noqa: F811
    room(monkeypatch, 1)
    _, out, _ = env.run("end")
    assert about_the_disk(out.splitlines()) == []
