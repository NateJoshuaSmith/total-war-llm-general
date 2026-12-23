import json
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import GroupMoveIntent, LineIntent, MoveIntent
from tw_general.services.cavalry_orders import waiting_spot
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.flank_reserve import waiting_spot as reserve_spot
from tw_general.services.gun_position import gun_position_orders
from tw_general.services.line_advance import (
    AdvanceTrack,
    enemy_wins_on_time,
    plan_advance,
)
from tw_general.services.line_order import LineFront, line_moves
from tw_general.services.line_regroup import regroup_orders
from tw_general.services.skirmish_spot import skirmish_spot_orders
from tw_general.services.unit_abilities import AbilityBook

_LINE = "Inf_Line_Austrian_German_Fusiliers"
_LIGHT = "Inf_Light_Austrian_Grenzers"
_TABLE = {
    _LINE: ["square_formation"],
    _LIGHT: ["light_infantry_behaviour"],
}


def _unit(
    alliance: int,
    index: int,
    x: float,
    z: float,
    *,
    kind: UnitType = UnitType.inf,
    men: int = 100,
    routing: bool = False,
) -> Unit:
    return Unit(
        alliance=alliance,
        army=1,
        index=index,
        x=x,
        z=z,
        men=men,
        initial_men=100,
        type=kind,
        routing=routing,
        shattered=False,
        gone=False,
        ammo=10,
        bearing=0.0,
    )


def _state(*units: Unit, tick: int = 4) -> BattleState:
    return BattleState(tick=tick, units=list(units))


def _book(*indexes: int, light: tuple[int, ...] = ()) -> AbilityBook:
    names = {index: _LINE for index in indexes}
    names.update({index: _LIGHT for index in light})
    return AbilityBook(_TABLE, names)


def _row(enemy_z: float = 600.0) -> tuple[BattleState, LineFront, AbilityBook]:
    ours = [
        _unit(2, 3, -70, 0, men=120),
        _unit(2, 5, 70, 0, men=110),
        _unit(2, 6, 0, 0, men=100),
        _unit(2, 7, 0, -40, men=90),
    ]
    enemy = _unit(1, 1, 0, enemy_z)
    book = _book(3, 5, 6, 7)
    state = _state(*ours, enemy)
    front = LineFront()
    front.remember_line(state, 2, LineIntent(z=0), book)
    return state, front, book


def _plan(
    state: BattleState,
    front: LineFront,
    track: AdvanceTrack,
    *,
    enabled: bool = True,
    squared: tuple[int, ...] = (),
    general_holds: bool = False,
    now_s: float = 0.0,
) -> LineIntent | None:
    return plan_advance(
        state,
        2,
        front,
        track,
        enabled=enabled,
        squared=squared,
        general_holds=general_holds,
        now_s=now_s,
    )


def test_xml_clock_not_lua_alliance_turns_the_rule_on() -> None:
    assert enemy_wins_on_time(1, 0) is True
    assert enemy_wins_on_time(0, 0) is False
    assert enemy_wins_on_time(1, 1) is False
    assert enemy_wins_on_time(None, 0) is False
    assert enemy_wins_on_time(1, None) is False


def test_attack_battle_steps_60_m_and_waits_a_minute() -> None:
    state, front, _book_ = _row(600)
    track = AdvanceTrack()
    first = _plan(state, front, track, now_s=0)
    assert first is not None
    assert first.z == 60
    assert first.x_center == 0
    assert track.note == "stepping to z=60"
    front.remember_line(state, 2, first, _book_)
    second = _plan(state, front, track, now_s=30)
    assert second is None
    third = _plan(state, front, track, now_s=60)
    assert third is not None
    assert third.z == 120


def test_enemy_200_m_away_does_not_step() -> None:
    state, front, _book_ = _row(200)
    track = AdvanceTrack()
    assert _plan(state, front, track) is None
    assert track.note == "in contact"


def test_enemy_closing_25_m_does_not_step() -> None:
    state, front, _book_ = _row(600)
    track = AdvanceTrack()
    assert _plan(state, front, track, now_s=0) is not None
    front.z = 60
    closer = _row(575)[0]
    track.last_step_s = 0
    held = _plan(closer, front, track, now_s=60)
    assert held is None
    assert track.note == "holding (enemy closing)"


def test_enemy_cavalry_within_250_m_does_not_step() -> None:
    state, front, _book_ = _row(600)
    cavalry = _unit(1, 2, 0, 240, kind=UnitType.cav)
    threatened = _state(*state.units, cavalry)
    track = AdvanceTrack()
    assert _plan(threatened, front, track) is None
    assert track.note == "holding (cavalry near)"


def test_a_unit_in_square_does_not_step() -> None:
    state, front, _book_ = _row(600)
    track = AdvanceTrack()
    assert _plan(state, front, track, squared=(3,)) is None
    assert track.note == "holding (square)"


def test_the_generals_own_line_does_not_step() -> None:
    state, front, _book_ = _row(600)
    track = AdvanceTrack()
    assert _plan(state, front, track, general_holds=True) is None


def test_the_last_step_stops_at_160_m() -> None:
    ours = [
        _unit(2, 3, -70, -80, men=120),
        _unit(2, 5, 70, -80, men=110),
        _unit(2, 6, 0, -80, men=100),
    ]
    enemy = _unit(1, 1, 0, 400)
    book = _book(3, 5, 6)
    state = _state(*ours, enemy)
    front = LineFront()
    front.remember_line(state, 2, LineIntent(z=200), book)
    track = AdvanceTrack()
    stepped = _plan(state, front, track)
    assert stepped is not None
    assert stepped.z == 240
    assert track.note == "stepping to z=240"


def test_after_a_step_enemy_at_180_m_halts_and_forms() -> None:
    state, front, book = _row(600)
    track = AdvanceTrack()
    stepped = _plan(state, front, track, now_s=0)
    assert stepped is not None
    front.remember_line(state, 2, stepped, book)
    close = _row(240)[0]
    halt = _plan(close, front, track, now_s=30)
    assert halt is not None
    assert halt.z == pytest.approx(-10)
    assert track.note == "in contact"
    again = _plan(close, front, track, now_s=40)
    assert again is None


def test_defend_battle_never_steps() -> None:
    state, front, _book_ = _row(600)
    track = AdvanceTrack()
    assert _plan(state, front, track, enabled=False) is None
    assert track.note == "off"


def test_regroup_reserve_cavalry_skirmish_and_guns_follow_the_new_line() -> None:
    ours = [
        _unit(2, 3, -105, 0, men=120),
        _unit(2, 4, 0, -80),
        _unit(2, 5, 105, 0, men=110),
        _unit(2, 6, -35, 40, men=100),
        _unit(2, 7, 35, 0, men=90),
        _unit(2, 8, 140, -80, kind=UnitType.cav),
        _unit(2, 9, 0, -120, kind=UnitType.art),
    ]
    enemy = _unit(1, 1, 0, 600)
    book = _book(3, 5, 6, 7, light=(4,))
    state = _state(*ours, enemy)
    front = LineFront()
    front.remember_line(state, 2, LineIntent(z=0), book)
    track = AdvanceTrack()
    stepped = _plan(state, front, track)
    assert stepped is not None
    front.remember_line(state, 2, stepped, book)
    assert front.z == 60

    slot = front.slot_of(3)
    assert slot is not None
    assert slot[1] == 60
    moved = [
        unit.model_copy(update={"z": 0.0})
        if unit.alliance == 2 and unit.type is UnitType.inf
        else unit
        for unit in state.units
    ]
    regroup_state = _state(*moved, tick=30)
    regrouped = regroup_orders(regroup_state, 2, abilities=book, front=front, now_s=90)
    assert regrouped
    assert all(order.z == 60 for order in regrouped)

    reserve = reserve_spot(front, state, 2)
    assert reserve is not None
    assert reserve[1] == 20

    wait = waiting_spot(ours[5], state, 2, front, (140, -80))
    assert wait is not None
    assert wait[1] == -20

    lights = skirmish_spot_orders(
        _state(_unit(2, 4, 0, -40), *ours[0:1], *ours[2:], enemy),
        2,
        front,
        abilities=book,
        now_s=90,
    )
    assert lights
    assert lights[0].z == 68

    guns = gun_position_orders(
        state,
        2,
        front,
        abilities=book,
        now_s=0,
    )
    gun_moves = [order for order in guns if isinstance(order, MoveIntent)]
    assert gun_moves
    assert gun_moves[0].z <= 60 - 80


def _drop(tmp_path: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    folder = tmp_path / "commander"
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": request_id, "plan": "Hold", "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def test_commander_marks_the_step_and_reports_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, _front, book = _row(600)
    decider = CommanderDecider(
        tmp_path / "commander",
        tmp_path / "run",
        abilities=book,
        must_attack=True,
    )
    decider.prepare()
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 0}])
    decider.decide(state, "ignored")
    formed = [
        _unit(2, 3, -82, 0, men=120),
        _unit(2, 5, 82, 0, men=110),
        _unit(2, 6, 0, 0, men=100),
        _unit(2, 7, 0, 0, men=90),
        _unit(1, 1, 0, 600),
    ]
    later = _state(*formed, tick=5)
    _drop(tmp_path, 4, [])
    sent = decider.decide(later, "ignored")
    moves = [order for order in sent.orders if isinstance(order, MoveIntent)]
    assert moves
    assert [order for order in sent.orders if isinstance(order, GroupMoveIntent)] == []
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    marked = [item for item in accepted if isinstance(item, dict) and item.get("mark") == "advance"]
    assert marked
    assert all(item.get("run") is False for item in marked if item.get("action") == "move")
    assert all(item.get("z") == 60 for item in marked if item.get("action") == "move")
    report = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    assert "advance: stepping to z=60" in str(report["report"])
    assert line_moves(later, 2, LineIntent(z=60), book)
