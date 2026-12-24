import json
from pathlib import Path

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import ToggleIntent
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.toggle_guard import ToggleTrack, drop_repeat_toggles


def _unit(alliance: int, index: int) -> Unit:
    return Unit(
        alliance=alliance,
        army=1,
        index=index,
        x=0.0,
        z=0.0,
        men=100,
        type=UnitType.inf,
    )


def _state(tick: int) -> BattleState:
    return BattleState(tick=tick, units=[_unit(2, 3), _unit(2, 5), _unit(2, 7), _unit(1, 1)])


def test_repeat_guard_drops_already_on_and_keeps_off_to_on() -> None:
    track = ToggleTrack()
    kept, notes = drop_repeat_toggles(
        [
            ToggleIntent(action="fire_at_will", unit=3, on=True),
            ToggleIntent(action="fire_at_will", unit=5, on=True),
            ToggleIntent(action="fire_at_will", unit=7, on=True),
        ],
        track,
    )
    assert kept == []
    assert notes == ["fire at will already on for 3, 5, 7"]
    kept, notes = drop_repeat_toggles(
        [ToggleIntent(action="fire_at_will", unit=3, on=False)],
        track,
    )
    assert [order.unit for order in kept] == [3]
    assert notes == []
    track.note(3, "fire_at_will", False)
    kept, notes = drop_repeat_toggles(
        [ToggleIntent(action="fire_at_will", unit=3, on=True)],
        track,
    )
    assert len(kept) == 1
    assert kept[0].on is True
    assert notes == []


def test_commander_drops_a_repeat_toggle_and_notes_it(tmp_path: Path) -> None:
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run")
    decider.prepare()
    decider.decide(_state(1), "ignored")
    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps(
            {
                "request_id": 1,
                "plan": "Fire",
                "orders": [
                    {"action": "fire_at_will", "unit": 3, "on": True},
                    {"action": "fire_at_will", "unit": 5, "on": True},
                    {"action": "fire_at_will", "unit": 7, "on": True},
                ],
            }
        ),
        encoding="utf-8",
    )
    sent = decider.decide(_state(2), "ignored")
    assert sent.orders == []
    result = json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))
    assert result["accepted"] == []
    assert result["rejected"] == []
    assert result["notes"] == ["fire at will already on for 3, 5, 7"]
    request = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    assert request["last_result"]["notes"] == ["fire at will already on for 3, 5, 7"]

    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps(
            {
                "request_id": 2,
                "plan": "Hold fire",
                "orders": [{"action": "fire_at_will", "unit": 3, "on": False}],
            }
        ),
        encoding="utf-8",
    )
    off = decider.decide(_state(3), "ignored")
    assert off.orders == [ToggleIntent(action="fire_at_will", unit=3, on=False)]

    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps(
            {
                "request_id": 3,
                "plan": "Fire again",
                "orders": [{"action": "fire_at_will", "unit": 3, "on": True}],
            }
        ),
        encoding="utf-8",
    )
    on = decider.decide(_state(4), "ignored")
    assert on.orders == [ToggleIntent(action="fire_at_will", unit=3, on=True)]
