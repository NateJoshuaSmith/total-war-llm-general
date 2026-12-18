import json
import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from tw_general.models.battle_state import BattleState, Unit
from tw_general.models.wing import Wing, WingRoster
from tw_general.repositories.wing_roster import WingRosterRepository
from tw_general.services.wing_roster import WingRosterService, neighbour_edges


def test_reassign_gives_a_unit_one_owner_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "commander" / "roster.json"
    service = WingRosterService(path)
    service.set_intent("centre", "Advance")
    service.reassign(2, "left")
    service.reassign(1, "left")
    service.reassign(3, "right")
    service.reassign(1, "right")
    service.reassign(8, "guns")
    assert service.owner(2) == "left"
    assert service.roster().units_of("left") == [2]
    assert service.roster().units_of("right") == [1, 3]
    assert service.owner(8) == "guns"
    assert service.roster().intent_of("centre") == "Advance"

    service.reassign(1, "general")
    assert service.owner(1) == "general"
    assert 1 not in service.roster().units_of("right")

    loaded = WingRosterRepository(path).load()
    assert loaded.units_of("centre") == []
    assert loaded.intent_of("centre") == "Advance"
    assert loaded.owner(3) == "right"
    assert loaded.owner(1) == "general"
    assert not Path(str(path) + ".tmp").exists()


def test_a_missing_roster_belongs_to_the_general(tmp_path: Path) -> None:
    path = tmp_path / "roster.json"
    service = WingRosterService(path)
    service.reload()
    assert service.roster() == WingRoster()
    assert service.owner(3) == "general"

    service.reassign(3, "left")
    path.unlink()
    service.reload()
    assert service.owner(3) == "general"


def test_a_bad_roster_keeps_the_previous_one(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    path = tmp_path / "roster.json"
    service = WingRosterService(path)
    service.reassign(1, "left")
    path.write_text("{", encoding="utf-8")
    service.reload()
    service.reload()
    assert service.owner(1) == "left"
    assert caplog.text.count("roster not loaded") == 1
    path.write_text(
        json.dumps({"wings": [{"name": "left", "units": [1]}, {"name": "right", "units": [1]}]}),
        encoding="utf-8",
    )
    service.reload()
    service.reload()
    assert service.owner(1) == "left"
    assert caplog.text.count("roster not loaded") == 2


def test_wing_names_and_intent_are_checked(tmp_path: Path) -> None:
    service = WingRosterService(tmp_path / "roster.json")
    with pytest.raises(ValidationError):
        Wing(name="general", units=[1])
    with pytest.raises(ValidationError):
        service.reassign(1, "left/right")
    with pytest.raises(ValidationError):
        service.reassign(0, "left")
    with pytest.raises(ValidationError):
        service.set_intent("left", "two\nlines")
    with pytest.raises(ValidationError):
        WingRoster(wings=[Wing(name="left", units=[1]), Wing(name="left", units=[2])])
    assert service.owner(1) == "general"


def test_hand_back_clears_the_units_and_keeps_the_intent(tmp_path: Path) -> None:
    service = WingRosterService(tmp_path / "roster.json")
    service.set_intent("left", "Hold")
    service.reassign(2, "left")
    service.reassign(1, "left")
    assert service.hand_back("left") == [1, 2]
    assert service.owner(1) == "general"
    assert service.roster().units_of("left") == []
    assert service.roster().intent_of("left") == "Hold"
    assert service.hand_back("left") == []
    assert service.hand_back("missing") == []


def test_neighbour_edges_follow_average_x() -> None:
    roster = WingRoster(
        wings=[
            Wing(name="left", units=[1, 5]),
            Wing(name="centre", units=[2]),
            Wing(name="reserve", units=[4]),
            Wing(name="right", units=[3]),
        ]
    )
    state = BattleState(
        tick=1,
        units=[
            Unit(alliance=2, army=1, index=1, x=-100, z=0, men=100),
            Unit(alliance=2, army=1, index=2, x=0, z=0, men=100),
            Unit(alliance=2, army=1, index=3, x=100, z=0, men=100),
            Unit(alliance=2, army=1, index=4, x=0, z=-40, men=100),
            Unit(alliance=2, army=1, index=5, x=-500, z=0, men=0),
        ],
    )
    centre = neighbour_edges(roster, state, "centre", 2)
    assert list(centre) == ["left", "reserve"]
    assert centre["left"] == {"x_min": -100.0, "x_max": -100.0}
    assert centre["reserve"] == {"x_min": 0.0, "x_max": 0.0}
    assert list(neighbour_edges(roster, state, "left", 2)) == ["centre"]
    assert neighbour_edges(roster, state, "missing", 2) == {}
