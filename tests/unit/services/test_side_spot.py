import json
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import MoveIntent
from tw_general.services.auto_engage import STAND_OFF_M, auto_engage_orders
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.contact import split_line_contact
from tw_general.services.join_fight import join_fight_orders
from tw_general.services.line_march import dropouts
from tw_general.services.line_order import LineFront
from tw_general.services.line_regroup import regroup_orders
from tw_general.services.report import distance
from tw_general.services.side_spot import (
    FORWARD_MAX_M,
    LANE_M,
    SIDE_CLEAR_M,
    SIDE_REACH_M,
    SIDE_STEP_M,
    across_facing,
    fighting_line_ids,
    pick_side_spots,
    side_report,
    side_spot_orders,
    spot_is_free,
)
from tw_general.services.state_parser import parse_state
from tw_general.services.unit_abilities import AbilityBook

_LINE = "Inf_Line_Austrian_German_Fusiliers"
_LIGHT = "Inf_Light_Austrian_Grenzers"
_TABLE = {
    _LINE: ["square_formation"],
    _LIGHT: ["light_infantry_behaviour"],
}
_EIGHT = (2, 3, 4, 5, 6, 7, 8, 9)
_EIGHT_X = (-175.0, -125.0, -75.0, -25.0, 25.0, 75.0, 125.0, 175.0)
_FLANK = "flanking is off for now: the line fights as a group"
REPLAY = Path(__file__).resolve().parents[2] / "fixtures" / "replay" / "test9_side"
TICK_194 = Path(__file__).resolve().parents[2] / "fixtures" / "replay" / "test9_tick194.txt"
TICK_150 = Path(__file__).resolve().parents[2] / "fixtures" / "replay" / "test9_tick150.txt"
TICK_140 = Path(__file__).resolve().parents[2] / "fixtures" / "replay" / "test9_tick140.txt"
TICK_147 = Path(__file__).resolve().parents[2] / "fixtures" / "replay" / "test9_tick147.txt"


def _unit(
    alliance: int,
    index: int,
    x: float,
    z: float,
    *,
    kind: UnitType = UnitType.inf,
    men: int = 100,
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
        routing=False,
        shattered=False,
        gone=False,
        ammo=10,
        bearing=0.0,
    )


def _state(*units: Unit, tick: int = 4) -> BattleState:
    return BattleState(tick=tick, units=list(units), reflexes=[])


def _book(*indexes: int, light: tuple[int, ...] = ()) -> AbilityBook:
    types = {index: _LINE for index in indexes}
    types.update({index: _LIGHT for index in light})
    return AbilityBook(_TABLE, types)


def _front() -> LineFront:
    front = LineFront()
    front.form(200.0, 0.0, 82.0, list(_EIGHT))
    front.angle = 0.0
    front.axis = 90.0
    return front


def _fight_state() -> tuple[BattleState, AbilityBook, LineFront]:
    ours = [
        _unit(2, 2, _EIGHT_X[0], 80.0),
        _unit(2, 3, _EIGHT_X[1], 80.0),
        _unit(2, 4, _EIGHT_X[2], 200.0),
        _unit(2, 5, _EIGHT_X[3], 200.0),
        _unit(2, 6, _EIGHT_X[4], 200.0),
        _unit(2, 7, _EIGHT_X[5], 200.0),
        _unit(2, 8, _EIGHT_X[6], 80.0),
        _unit(2, 9, _EIGHT_X[7], 80.0),
    ]
    enemies = [_unit(1, 10 + index, x, 280.0) for index, x in enumerate(_EIGHT_X)]
    return _state(*ours, *enemies), _book(*_EIGHT), _front()


def _drop(tmp_path: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    folder = tmp_path / "commander"
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": request_id, "plan": "Hold", "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def _report(tmp_path: Path) -> str:
    payload = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    return str(payload["report"])


def _decider(tmp_path: Path, book: AbilityBook) -> CommanderDecider:
    decider = CommanderDecider(
        tmp_path / "commander",
        tmp_path / "run",
        abilities=book,
        full_report_every=100,
    )
    decider.prepare()
    return decider


def _form_eight(tmp_path: Path, decider: CommanderDecider) -> None:
    start = _state(
        *[_unit(2, unit, x, 40.0) for unit, x in zip(_EIGHT, _EIGHT_X, strict=True)],
        _unit(1, 11, 0.0, 500.0),
        tick=4,
    )
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")


def test_free_units_take_side_spots_beside_the_fight() -> None:
    state, book, front = _fight_state()
    fighting, free = split_line_contact(state, 2, front, abilities=book)
    assert {unit.index for unit in fighting} == {4, 5, 6, 7}
    assert {unit.index for unit in free} == {2, 3, 8, 9}
    orders, picks = side_spot_orders(state, 2, front, abilities=book, facing=0.0)
    by_unit = {order.unit: order for order in orders}
    assert set(by_unit) == {2, 3, 8, 9}
    assert by_unit[3].x == pytest.approx(_EIGHT_X[2] - SIDE_STEP_M)
    assert by_unit[2].x == pytest.approx(_EIGHT_X[2] - 2 * SIDE_STEP_M)
    assert by_unit[8].x == pytest.approx(_EIGHT_X[5] + SIDE_STEP_M)
    assert by_unit[9].x == pytest.approx(_EIGHT_X[5] + 2 * SIDE_STEP_M)
    spots = [(order.x, order.z) for order in orders]
    for order in orders:
        nearest = min(
            distance(order.x, order.z, foe.x, foe.z) for foe in state.units if foe.alliance == 1
        )
        assert nearest == pytest.approx(STAND_OFF_M, abs=1.0)
        assert order.angle == pytest.approx(0.0)
    for index, first in enumerate(spots):
        for second in spots[index + 1 :]:
            assert distance(first[0], first[1], second[0], second[1]) >= SIDE_CLEAR_M
    assert {pick.unit for pick in picks if pick.side == "left"} == {2, 3}
    assert {pick.unit for pick in picks if pick.side == "right"} == {8, 9}


def test_a_crowded_first_spot_takes_the_next_one_out() -> None:
    state, book, front = _fight_state()
    fighting, free = split_line_contact(state, 2, front, abilities=book)
    unit = next(item for item in free if item.index == 3)
    first_x = _EIGHT_X[2] - SIDE_STEP_M
    picks = pick_side_spots(
        state,
        2,
        fighting,
        [unit],
        0.0,
        reserved=[(first_x + 20.0, 195.0)],
    )
    assert picks[0].spot is not None
    assert picks[0].spot[0] == pytest.approx(_EIGHT_X[2] - 2 * SIDE_STEP_M)


def test_a_spot_behind_a_fighting_unit_is_never_chosen() -> None:
    state, book, front = _fight_state()
    fighting, free = split_line_contact(state, 2, front, abilities=book)
    behind = (_EIGHT_X[2] + 20.0, 195.0)
    assert not spot_is_free(
        behind,
        friends=[],
        reserved=[],
        fighting=fighting,
        facing=0.0,
        enemies=[unit for unit in state.units if unit.alliance == 1],
    )
    picks = pick_side_spots(state, 2, fighting, free, 0.0)
    for pick in picks:
        if pick.spot is None:
            continue
        for fighter in fighting:
            assert abs(pick.spot[0] - fighter.x) >= SIDE_CLEAR_M


def test_no_side_spot_in_musket_range_walks_forward_in_lane() -> None:
    ours = [
        _unit(2, 2, -175.0, 120.0),
        _unit(2, 4, -75.0, 200.0),
        _unit(2, 5, -25.0, 200.0),
    ]
    enemy = _unit(1, 11, -175.0, 280.0)
    state = _state(*ours, enemy)
    book = _book(2, 4, 5)
    front = LineFront()
    front.form(200.0, 0.0, 82.0, [2, 4, 5])
    front.angle = 0.0
    orders, picks = side_spot_orders(state, 2, front, abilities=book, facing=0.0)
    by_unit = {order.unit: order for order in orders}
    assert 2 in by_unit
    assert by_unit[2].x == pytest.approx(-175.0)
    assert by_unit[2].z == pytest.approx(280.0 - STAND_OFF_M)
    pick2 = next(pick for pick in picks if pick.unit == 2)
    assert pick2.kind == "forward"
    assert pick2.spot is not None


def test_fighting_units_get_no_move_from_regroup_march_or_side() -> None:
    state, book, front = _fight_state()
    held = fighting_line_ids(state, 2, front, abilities=book)
    assert held == {4, 5, 6, 7}
    regroup = regroup_orders(state, 2, abilities=book, front=front)
    assert {order.unit for order in regroup}.isdisjoint(held)
    dropped = dropouts(state, 2, list(_EIGHT), squared=(), ordered=())
    remaining = [unit for unit in _EIGHT if unit not in set(dropped) and unit not in held]
    assert set(remaining).isdisjoint(held)
    orders, _picks = side_spot_orders(state, 2, front, abilities=book, facing=0.0)
    assert {order.unit for order in orders}.isdisjoint(held)


def test_join_and_auto_engage_skip_line_units_and_keep_light_infantry() -> None:
    state, book, front = _fight_state()
    light = _unit(2, 10, 0.0, 40.0)
    enemy = _unit(1, 20, 0.0, 160.0)
    mixed = _state(*state.units, light, enemy)
    book = _book(*_EIGHT, light=(10,))
    line_ids = {2, 3, 4, 5, 6, 7, 8, 9}
    idle = frozenset(f"a2.1.{index}" for index in (*_EIGHT, 10))
    engaged = auto_engage_orders(mixed, 2, idle, (), (), skip=line_ids)
    assert [order.unit for order in engaged] == [10]
    joined, _holding = join_fight_orders(mixed, 2, front, abilities=book, skip=line_ids)
    assert all(order.unit not in line_ids for order in joined)


def test_flank_orders_are_refused_and_line_attack_and_cavalry_move_are_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start = _state(
        _unit(2, 1, 0.0, -40.0, kind=UnitType.cav),
        *[_unit(2, unit, x, 40.0) for unit, x in zip(_EIGHT, _EIGHT_X, strict=True)],
        _unit(2, 10, 200.0, -20.0, kind=UnitType.cav),
        _unit(1, 11, 0.0, 500.0),
        tick=4,
    )
    book = _book(*_EIGHT)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    later = _state(*start.units, tick=5)
    for action, payload in (
        ("detach", {"action": "detach", "unit": 3}),
        ("line_wheel", {"action": "line_wheel", "end": "left", "angle": 30}),
        ("line_shift", {"action": "line_shift", "dx": 40}),
        ("move", {"action": "move", "unit": 3, "x": 10, "z": 20, "run": False}),
    ):
        _drop(tmp_path, 5, [payload])
        sent = decider.decide(later, "ignored")
        reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
        assert _FLANK in reasons
        assert not any(isinstance(order, MoveIntent) and order.unit == 3 for order in sent.orders)
        del action
    _drop(tmp_path, 6, [{"action": "line_attack", "target": 11}])
    attack = decider.decide(_state(*start.units, tick=6), "ignored")
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert _FLANK not in reasons
    assert attack.orders
    _drop(tmp_path, 7, [{"action": "move", "unit": 10, "x": 180, "z": -40, "run": False}])
    horse = decider.decide(_state(*start.units, tick=7), "ignored")
    assert any(isinstance(order, MoveIntent) and order.unit == 10 for order in horse.orders)


def test_the_report_has_no_open_flank_and_names_side_moves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book, _front_unused = _fight_state()
    decider = _decider(tmp_path, book)
    _form_eight(tmp_path, decider)
    arrived = _state(*state.units, tick=5)
    _drop(tmp_path, 5, [])
    decider.decide(arrived, "ignored")
    report = _report(tmp_path)
    assert "open" not in report or "flank" not in report
    assert "flank" not in report or "open:" not in report
    assert "side:" in report
    assert "left of the fight" in report or "right of the fight" in report


def test_tick_194_unit_3_gets_no_order_when_the_spot_is_across_the_line() -> None:
    state = parse_state(TICK_194.read_text(encoding="ascii"))
    unit3 = next(unit for unit in state.units if unit.alliance == 1 and unit.index == 3)
    assert unit3.x == pytest.approx(-175.3, abs=0.1)
    assert unit3.z == pytest.approx(199.5, abs=0.1)
    front = LineFront()
    ours = [
        unit
        for unit in state.units
        if unit.alliance == 1 and unit.army == 1 and unit.type is UnitType.inf and unit.men > 0
    ]
    ordered = sorted(ours, key=lambda unit: (unit.x, unit.index))
    front.form(
        sum(unit.z for unit in ordered) / len(ordered),
        0.0,
        82.0,
        [unit.index for unit in ordered],
    )
    front.angle = 180.0
    orders, picks = side_spot_orders(state, 1, front, facing=180.0)
    assert not any(order.unit == 3 for order in orders)
    pick3 = next(pick for pick in picks if pick.unit == 3)
    assert pick3.holding
    assert pick3.spot is None
    report = side_report(picks)
    assert report is not None
    assert "unit 3 holding (no free spot)" in report
    far = (174.2, 188.9)
    assert distance(unit3.x, unit3.z, far[0], far[1]) > SIDE_REACH_M
    for order in orders:
        unit = next(item for item in state.units if item.alliance == 1 and item.index == order.unit)
        sideways = abs(
            across_facing(order.x, order.z, 180.0) - across_facing(unit.x, unit.z, 180.0)
        )
        assert sideways <= LANE_M


def test_tick_150_units_3_to_6_hold_when_nothing_is_in_their_lane() -> None:
    state = parse_state(TICK_150.read_text(encoding="ascii"))
    front = LineFront()
    ours = [
        unit
        for unit in state.units
        if unit.alliance == 1 and unit.army == 1 and unit.type is UnitType.inf and unit.men > 0
    ]
    ordered = sorted(ours, key=lambda unit: (unit.x, unit.index))
    front.form(
        sum(unit.z for unit in ordered) / len(ordered),
        0.0,
        82.0,
        [unit.index for unit in ordered],
    )
    front.angle = 183.2
    fighting, free = split_line_contact(state, 1, front)
    assert fighting == []
    assert {unit.index for unit in free} >= {3, 4, 5, 6}
    orders, picks = side_spot_orders(state, 1, front, facing=183.2)
    by_unit = {order.unit: order for order in orders}
    for unit_id in (3, 4, 5, 6):
        assert unit_id not in by_unit
        pick = next(item for item in picks if item.unit == unit_id)
        assert pick.holding
        assert pick.spot is None
        assert pick.kind != "forward"


def test_tick_147_unit_8_gets_no_forward_move() -> None:
    state = parse_state(TICK_147.read_text(encoding="ascii"))
    unit8 = next(unit for unit in state.units if unit.alliance == 1 and unit.index == 8)
    assert unit8.x == pytest.approx(121.1, abs=0.1)
    assert unit8.z == pytest.approx(237.0, abs=0.1)
    front = LineFront()
    ours = [
        unit
        for unit in state.units
        if unit.alliance == 1 and unit.army == 1 and unit.type is UnitType.inf and unit.men > 0
    ]
    ordered = sorted(ours, key=lambda unit: (unit.x, unit.index))
    front.form(
        sum(unit.z for unit in ordered) / len(ordered),
        0.0,
        82.0,
        [unit.index for unit in ordered],
    )
    front.angle = 181.0
    orders, picks = side_spot_orders(state, 1, front, facing=181.0)
    pick8 = next(pick for pick in picks if pick.unit == 8)
    assert pick8.kind != "forward"
    assert pick8.holding
    assert pick8.spot is None
    assert not any(order.unit == 8 for order in orders)
    far = (117.8, 45.3)
    assert distance(unit8.x, unit8.z, far[0], far[1]) > FORWARD_MAX_M


def test_tick_140_unit_3_gets_no_forward_move() -> None:
    state = parse_state(TICK_140.read_text(encoding="ascii"))
    unit3 = next(unit for unit in state.units if unit.alliance == 1 and unit.index == 3)
    assert unit3.x == pytest.approx(-124.4, abs=0.1)
    assert unit3.z == pytest.approx(179.7, abs=0.1)
    front = LineFront()
    ours = [
        unit
        for unit in state.units
        if unit.alliance == 1 and unit.army == 1 and unit.type is UnitType.inf and unit.men > 0
    ]
    ordered = sorted(ours, key=lambda unit: (unit.x, unit.index))
    front.form(
        sum(unit.z for unit in ordered) / len(ordered),
        0.0,
        82.0,
        [unit.index for unit in ordered],
    )
    front.angle = 181.0
    orders, picks = side_spot_orders(state, 1, front, facing=181.0)
    pick3 = next(pick for pick in picks if pick.unit == 3)
    assert pick3.kind != "forward"
    assert pick3.holding
    assert pick3.spot is None
    assert not any(order.unit == 3 for order in orders)


def test_replay_side_spots_keep_line_destinations_45_m_apart() -> None:
    paths = sorted(REPLAY.glob("state_tick*.txt"))
    assert len(paths) == 31
    front = LineFront()
    first = parse_state(paths[0].read_text(encoding="ascii"))
    ours = [
        unit
        for unit in first.units
        if unit.alliance == 2 and unit.army == 1 and unit.type is UnitType.inf and unit.men > 0
    ]
    ordered = sorted(ours, key=lambda unit: (unit.x, unit.index))
    front.form(
        sum(unit.z for unit in ordered) / len(ordered),
        0.0,
        82.0,
        [unit.index for unit in ordered],
    )
    front.angle = 0.0
    memory: dict[int, object] = {}
    for path in paths:
        state = parse_state(path.read_text(encoding="ascii"))
        orders, picks = side_spot_orders(
            state,
            2,
            front,
            memory=memory,  # type: ignore[arg-type]
            now_s=state.tick * 3.0,
            facing=0.0,
        )
        dest = {
            unit.index: (unit.x, unit.z)
            for unit in state.units
            if unit.alliance == 2 and unit.army == 1 and unit.type is UnitType.inf and unit.men > 0
        }
        assigned: list[int] = []
        for order in orders:
            dest[order.unit] = (order.x, order.z)
            assigned.append(order.unit)
        for pick in picks:
            if pick.spot is not None:
                dest[pick.unit] = pick.spot
                if pick.unit not in assigned:
                    assigned.append(pick.unit)
        for unit in assigned:
            spot = dest[unit]
            for other, point in dest.items():
                if other == unit:
                    continue
                assert distance(spot[0], spot[1], point[0], point[1]) >= SIDE_CLEAR_M
