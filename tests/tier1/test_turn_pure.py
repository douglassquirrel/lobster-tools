"""job turn's pure parts (Request 27; PLAN.md "`job turn`"): which places are before mine, and what each is doing."""
import pytest

WAITING = pytest.mark.xfail(strict=True, reason="waiting for the code")


def place(number, state="waiting", how="turn", held=True, project="pond"):
    return {"number": number, "state": state, "how": how, "held": held, "project": project,
            "asked": "09:00", "started": "09:05", "pid": 7, "command": "pytest -q"}


@WAITING
def test_the_places_before_mine_are_those_held_with_a_lower_number_but_for_a_short_one():
    from lobstertools import turn
    places = [place(1, held=False), place(2, "running"), place(3, "running", "under"), place(4),
              place(5, "running", "at most"), place(6), place(7)]
    assert [p["number"] for p in turn.in_the_way(places, 6)] == [2, 4, 5]
    assert turn.in_the_way(places, 2) == []


@WAITING
def test_the_line_for_a_wait_says_how_many_are_before_and_who_runs_since_when():
    from lobstertools import turn
    assert turn.why_waiting([place(2, "running"), place(4)]) == (
        "waiting: 2 before this; pond has the turn since 09:05: pytest -q")
    assert turn.why_waiting([place(2, "running"), place(5, "running", "at most", project="brook")]) == (
        "waiting: 2 before this; pond has the turn since 09:05: pytest -q; "
        "brook runs beside, its --at-most passed, since 09:05: pytest -q")
    assert turn.why_waiting([place(4)]) == "waiting: 1 before this; pond is waiting since 09:00: pytest -q"


@WAITING
def test_the_project_is_self_in_the_nearest_lobster_conf_upwards_or_the_folders_name(tmp_path):
    from lobstertools import turn
    inner = tmp_path / "pond-code" / "pond" / "tests"
    inner.mkdir(parents=True)
    assert turn.project_of(str(inner)) == "tests"
    (tmp_path / "pond-code" / "lobster.conf").write_text("KIND=code\nSELF=pond\n")
    assert turn.project_of(str(inner)) == "pond"
    (tmp_path / "pond-code" / "lobster.conf").write_text("no equals sign\n")
    assert turn.project_of(str(inner)) == "tests"
