"""A clock turned by hand for the tests of wait: the wall clock (LOBSTER_MAIL_NOW) and the monotonic clock move together
when it sleeps, and a hook may act at a given minute."""
from datetime import datetime, timedelta

import pytest

from lobstertools import mail

START = datetime.fromisoformat("2026-10-10T10:00:00+01:00")   # conftest's NOW: 09:00:00Z


@pytest.fixture
def fake_time(monkeypatch):
    """Sleep moves both clocks; at[minute] runs once when the clock first reaches that minute;
    beats records the heartbeat file's text and the duty's age in minutes at every sleep."""
    state = {"t": 0.0, "at": {}, "beats": [], "ages": [], "box": None}

    def set_wall(seconds):
        monkeypatch.setenv("LOBSTER_MAIL_NOW", (START + timedelta(seconds=seconds)).isoformat())

    def sleep(seconds):
        state["t"] += seconds
        set_wall(state["t"])
        for minute in sorted(state["at"]):
            if state["t"] >= minute * 60:
                state["at"].pop(minute)()
        box = state["box"]
        if box is not None and (box / "duty" / "heartbeat").exists():
            text = (box / "duty" / "heartbeat").read_text()
            if not state["beats"] or state["beats"][-1] != text:
                state["beats"].append(text)
            beat = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
            state["ages"].append((START + timedelta(seconds=state["t"]) - beat).total_seconds() / 60)

    monkeypatch.setattr(mail.time, "monotonic", lambda: state["t"])
    monkeypatch.setattr(mail.time, "sleep", sleep)
    state["set_wall"] = set_wall
    return state
