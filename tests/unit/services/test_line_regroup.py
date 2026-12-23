import json
import math
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import LineIntent, MoveIntent
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.line_order import LineFront, line_facing
from tw_general.services.line_regroup import regroup_orders
from tw_general.services.state_parser import parse_state
from tw_general.services.unit_abilities import AbilityBook

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "replay"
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
    bearing: float = 0.0,
    routing: bool = False,
    shattered: bool = False,
    gone: bool = False,
) -> Unit:
    return Unit(
        alliance=alliance,
        army=1,
        index=index,
        x=x,
        z=z,
        men=0 if gone else men,
        initial_men=100,
        type=kind,
        routing=routing,
        shattered=shattered,
        gone=gone,
        ammo=10,
        bearing=bearing,
    )


def _state(*units: Unit, tick: int = 4) -> BattleState:
    return BattleState(tick=tick, units=list(units))


def _book(types: dict[int, str]) -> AbilityBook:
    return AbilityBook(_TABLE, types)


def _healthy() -> tuple[BattleState, AbilityBook]:
    ours = [
        _unit(2, 1, 0, -80, kind=UnitType.cav),
        _unit(2, 2, 0, -40, kind=UnitType.art),
        _unit(2, 3, -70, 0),
        _unit(2, 4, -200, 8),
        _unit(2, 5, 70, 0),
        _unit(2, 6, 0, 0),
    ]
    enemy = [
        _unit(1, 1, 0, 400, kind=UnitType.cav),
        _unit(1, 3, 0, 360),
    ]
    types = {3: _LINE, 4: _LIGHT, 5: _LINE, 6: _LINE}
    return _state(*ours, *enemy), _book(types)


def _front(
    state: BattleState,
    book: AbilityBook,
    *,
    z: float = 0.0,
    spacing: float = 82.0,
    alliance: int = 2,
) -> LineFront:
    front = LineFront()
    front.remember_line(state, alliance, LineIntent(z=z, spacing=spacing), book)
    return front


def test_a_unit_far_from_its_slot_walks_there_even_when_facing_is_off() -> None:
    state, book = _healthy()
    front = _front(state, book)
    far = [
        unit.model_copy(update={"x": 200.0, "z": 0.0, "bearing": 90.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    orders = regroup_orders(_state(*far), 2, abilities=book, front=front)
    moved = [order for order in orders if order.unit == 6]
    assert len(moved) == 1
    slot = front.slot_of(6)
    assert slot is not None
    assert moved[0].x == slot[0]
    assert moved[0].z == slot[1]
    assert math.hypot(moved[0].x - 200.0, moved[0].z - 0.0) > 30.0
    assert moved[0].angle == line_facing(0.0, 0.0, (0.0, 380.0))


def test_a_unit_near_its_slot_and_facing_off_turns_in_place() -> None:
    state, book = _healthy()
    near = [
        unit.model_copy(update={"x": 10.0, "z": 0.0, "bearing": 90.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    orders = regroup_orders(_state(*near), 2, abilities=book, front=_front(state, book))
    moved = [order for order in orders if order.unit == 6]
    assert len(moved) == 1
    assert moved[0].x == 10.0
    assert moved[0].z == 0.0
    assert moved[0].run is False
    enemy = (0.0, 380.0)
    assert moved[0].angle == line_facing(0.0, 0.0, enemy)


def test_a_unit_facing_away_gets_a_facing_only_order() -> None:
    state, book = _healthy()
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    front = _front(state, book)
    orders = regroup_orders(_state(*turned), 2, abilities=book, front=front)
    assert len(orders) == 1
    order = orders[0]
    unit = next(item for item in turned if item.index == 6)
    assert order.unit == 6
    assert order.x == unit.x
    assert order.z == unit.z
    assert order.run is False
    assert order.width == 70
    assert order.angle == 0.0


def test_regroup_slot_walks_share_the_line_facing() -> None:
    state, book = _healthy()
    front = _front(state, book)
    shifted = []
    for unit in state.units:
        if unit.alliance == 1:
            shifted.append(unit.model_copy(update={"x": 80.0}))
        elif unit.alliance == 2 and unit.index in {3, 5, 6}:
            shifted.append(unit.model_copy(update={"x": unit.x + 40.0, "bearing": 90.0}))
        else:
            shifted.append(unit)
    orders = regroup_orders(_state(*shifted), 2, abilities=book, front=front)
    walked = [order for order in orders if order.unit in {3, 5, 6}]
    assert len(walked) >= 2
    shared = line_facing(0.0, 0.0, (80.0, 380.0))
    assert {order.angle for order in walked} == {shared}


def test_turn_in_place_uses_the_shared_line_facing() -> None:
    state, book = _healthy()
    front = _front(state, book)
    shifted = []
    for unit in state.units:
        if unit.alliance == 1:
            shifted.append(unit.model_copy(update={"x": 80.0}))
        elif unit.index == 3:
            shifted.append(unit.model_copy(update={"x": -60.0, "z": 0.0, "bearing": 90.0}))
        else:
            shifted.append(unit)
    orders = regroup_orders(_state(*shifted), 2, abilities=book, front=front)
    moved = [order for order in orders if order.unit == 3]
    assert len(moved) == 1
    assert moved[0].x == -60.0
    assert moved[0].z == 0.0
    shared = line_facing(0.0, 0.0, (80.0, 380.0))
    own = math.degrees(math.atan2(80.0 - (-60.0), 380.0 - 0.0))
    assert moved[0].angle == pytest.approx(shared)
    assert moved[0].angle != pytest.approx(own)


def test_a_drifted_unit_gets_a_slot_move() -> None:
    state, book = _healthy()
    drifted = [
        unit.model_copy(update={"x": 50.0, "z": 0.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    orders = regroup_orders(_state(*drifted), 2, abilities=book, front=_front(state, book))
    moved = [order for order in orders if order.unit == 6]
    assert len(moved) == 1
    assert moved[0].run is False
    assert moved[0].x != 50.0 or moved[0].z != 0.0
    assert math.hypot(moved[0].x - 50.0, moved[0].z - 0.0) > 30.0


def test_a_healthy_line_gets_no_regroup_order() -> None:
    state, book = _healthy()
    assert regroup_orders(state, 2, abilities=book, front=_front(state, book)) == []


def test_no_order_for_a_unit_in_square() -> None:
    state, book = _healthy()
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    assert (
        regroup_orders(_state(*turned), 2, abilities=book, squared={6}, front=_front(state, book))
        == []
    )


def test_no_order_for_an_engaged_unit() -> None:
    state, book = _healthy()
    close = [
        *state.units,
        _unit(1, 4, 0, 80),
    ]
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit for unit in close
    ]
    orders = regroup_orders(_state(*turned), 2, abilities=book, front=_front(state, book))
    assert all(order.unit != 6 for order in orders)


def test_no_order_when_the_unit_lost_men() -> None:
    state, book = _healthy()
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    assert (
        regroup_orders(_state(*turned), 2, abilities=book, lost_men={6}, front=_front(state, book))
        == []
    )


def test_no_order_when_the_general_already_ordered_the_unit() -> None:
    state, book = _healthy()
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    assert (
        regroup_orders(_state(*turned), 2, abilities=book, ordered={6}, front=_front(state, book))
        == []
    )


def test_no_order_while_the_cooldown_has_not_expired() -> None:
    state, book = _healthy()
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    assert (
        regroup_orders(
            _state(*turned),
            2,
            abilities=book,
            cooldown_until={6: 80.0},
            now_s=20.0,
            front=_front(state, book),
        )
        == []
    )


def test_no_order_when_fewer_than_three_line_units_remain() -> None:
    state, book = _healthy()
    remaining = [unit for unit in state.units if unit.index != 5]
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in remaining
    ]
    assert regroup_orders(_state(*turned), 2, abilities=book, front=_front(state, book)) == []


def test_skirmisher_gun_cavalry_and_general_are_left_alone() -> None:
    state, book = _healthy()
    turned = [unit.model_copy(update={"bearing": 180.0}) for unit in state.units]
    orders = regroup_orders(_state(*turned), 2, abilities=book, front=_front(state, book))
    assert {order.unit for order in orders} <= {3, 5, 6}


def test_no_order_when_the_target_is_within_85_m_of_enemy_infantry() -> None:
    ours = [
        _unit(2, 3, -70, 0, men=120),
        _unit(2, 5, 0, -80, men=80),
        _unit(2, 6, 70, 0, men=100),
    ]
    enemy = _unit(1, 3, 0, 50)
    book = _book({3: _LINE, 5: _LINE, 6: _LINE})
    formed = _state(
        _unit(2, 3, -70, 0, men=120),
        _unit(2, 5, 0, 0, men=80),
        _unit(2, 6, 70, 0, men=100),
        enemy,
    )
    orders = regroup_orders(_state(*ours, enemy), 2, abilities=book, front=_front(formed, book))
    assert all(order.unit != 5 for order in orders)


def test_no_order_for_a_backward_move_over_15_m() -> None:
    ours = [
        _unit(2, 3, -70, 0),
        _unit(2, 5, 70, 0),
        _unit(2, 6, 0, 40),
    ]
    enemy = _unit(1, 3, 0, 400)
    book = _book({3: _LINE, 5: _LINE, 6: _LINE})
    formed = _state(
        _unit(2, 3, -70, 0),
        _unit(2, 5, 70, 0),
        _unit(2, 6, 0, 0),
        enemy,
    )
    orders = regroup_orders(_state(*ours, enemy), 2, abilities=book, front=_front(formed, book))
    assert all(order.unit != 6 for order in orders)


def test_replay_healthy_line_gets_no_regroup_orders() -> None:
    folder = FIXTURES / "commander_full"
    paths = sorted(folder.glob("*.txt"))[:4]
    assert paths
    for path in paths:
        state = parse_state(path.read_bytes().decode("ascii"))
        assert regroup_orders(state, 2) == [], path.name


def test_a_commander_hold_marks_regroup_and_honours_the_cooldown(tmp_path: Path) -> None:
    state, book = _healthy()
    turned_units = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.prepare()
    decider.decide(state, "ignored")
    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps({"request_id": 4, "plan": "Form", "orders": [{"action": "line", "z": 0}]}),
        encoding="utf-8",
    )
    decider.decide(state, "ignored")
    start = BattleState(tick=5, units=turned_units)
    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps({"request_id": 5, "plan": "Hold", "orders": []}),
        encoding="utf-8",
    )
    sent = decider.decide(start, "ignored")
    regrouped = [
        order for order in sent.orders if isinstance(order, MoveIntent) and order.unit == 6
    ]
    assert len(regrouped) == 1
    accepted = json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))
    assert any(
        item.get("mark") == "regroup" and item.get("unit") == 6 for item in accepted["accepted"]
    )
    later = BattleState(tick=6, units=turned_units)
    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps({"request_id": 6, "plan": "Hold", "orders": []}),
        encoding="utf-8",
    )
    again = decider.decide(later, "ignored")
    assert all(not (isinstance(order, MoveIntent) and order.unit == 6) for order in again.orders)


def test_no_template_means_no_regroup() -> None:
    state, book = _healthy()
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    assert regroup_orders(_state(*turned), 2, abilities=book) == []


def test_template_slots_stay_fixed_when_units_move() -> None:
    state, book = _healthy()
    front = _front(state, book)
    first_pos = [
        unit.model_copy(update={"x": 40.0, "z": 0.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    second_pos = [
        unit.model_copy(update={"x": -40.0, "z": 10.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    first = regroup_orders(_state(*first_pos), 2, abilities=book, front=front)
    second = regroup_orders(_state(*second_pos, tick=5), 2, abilities=book, front=front)
    moved_first = next(order for order in first if order.unit == 6)
    moved_second = next(order for order in second if order.unit == 6)
    assert moved_first.x == moved_second.x == 0.0
    assert moved_first.z == moved_second.z == 0.0
    dests = sorted(order.x for order in first)
    assert all(dests[i + 1] - dests[i] >= 70.0 for i in range(len(dests) - 1))


def test_a_new_line_replaces_the_template() -> None:
    state, book = _healthy()
    front = _front(state, book, z=0.0)
    front.remember_line(state, 2, LineIntent(z=40), book)
    drifted = [
        unit.model_copy(update={"x": 50.0, "z": 0.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    orders = regroup_orders(_state(*drifted), 2, abilities=book, front=front)
    moved = next(order for order in orders if order.unit == 6)
    assert moved.z == 40.0
    assert moved.x == 0.0


def test_men_count_does_not_swap_slots() -> None:
    state, book = _healthy()
    front = _front(state, book)
    changed = [
        unit.model_copy(update={"men": 40, "x": 50.0}) if unit.index == 3 else unit
        for unit in state.units
    ]
    orders = regroup_orders(_state(*changed), 2, abilities=book, front=front)
    moved = next(order for order in orders if order.unit == 3)
    assert moved.x == -70.0


def _four() -> tuple[BattleState, AbilityBook]:
    ours = [
        _unit(2, 3, -105, 0, men=120),
        _unit(2, 5, 105, 0, men=110),
        _unit(2, 6, -35, 0, men=100),
        _unit(2, 7, 35, 0, men=90),
    ]
    enemy = _unit(1, 3, 0, 400)
    book = _book({3: _LINE, 5: _LINE, 6: _LINE, 7: _LINE})
    return _state(*ours, enemy), book


def test_a_dead_unit_leaves_a_gap_for_two_decisions_then_survivors_respace() -> None:
    state, book = _four()
    front = _front(state, book)
    dead = [
        unit.model_copy(update={"men": 0, "gone": True}) if unit.index == 7 else unit
        for unit in state.units
    ]
    drifted = [unit.model_copy(update={"x": 0.0}) if unit.index == 5 else unit for unit in dead]
    first = regroup_orders(_state(*drifted, tick=5), 2, abilities=book, front=front)
    second = regroup_orders(_state(*drifted, tick=6), 2, abilities=book, front=front)
    third = regroup_orders(_state(*drifted, tick=7), 2, abilities=book, front=front)
    assert next(order.x for order in first if order.unit == 5) == 105.0
    assert next(order.x for order in second if order.unit == 5) == 105.0
    assert next(order.x for order in third if order.unit == 5) == 70.0
    assert front.slots == [3, 6, 5]


def test_replay_tick_188_spreads_the_piled_units_to_template_slots() -> None:
    ours = [
        _unit(1, 1, 0.1, 454.8, kind=UnitType.cav, men=22, bearing=198.8),
        _unit(1, 2, 0.0, 325.3, kind=UnitType.art, men=32, bearing=178.7),
        _unit(1, 3, -26.1, 264.7, men=106, bearing=350.1),
        _unit(1, 4, -7.2, 316.4, men=116, bearing=120.8),
        _unit(1, 5, -58.2, 286.2, men=156, bearing=172.1),
        _unit(1, 6, 103.0, 254.7, men=81, bearing=156.9),
        _unit(1, 7, -59.9, 278.2, men=154, bearing=163.0),
    ]
    enemy = [
        _unit(2, 4, 0.0, 800.0, men=160, bearing=180.0),
    ]
    types = {
        3: _LINE,
        4: _LIGHT,
        5: _LINE,
        6: "Inf_Gren_Austrian_German_Grenadiers",
        7: "Inf_Militia_Austrian_Landwehr",
    }
    table = {
        _LINE: ["square_formation"],
        _LIGHT: ["light_infantry_behaviour"],
        "Inf_Gren_Austrian_German_Grenadiers": ["square_formation"],
        "Inf_Militia_Austrian_Landwehr": [],
    }
    book = AbilityBook(table, types)
    formed = _state(
        _unit(1, 3, -120, 360, men=160, bearing=180),
        _unit(1, 4, -240, 360, men=120, bearing=180),
        _unit(1, 5, 0, 380, men=160, bearing=180),
        _unit(1, 6, 120, 360, men=160, bearing=180),
        _unit(1, 7, 240, 360, men=160, bearing=180),
        *enemy,
        tick=4,
    )
    front = _front(formed, book, z=288.0, alliance=1)
    assert front.slots == [3, 5, 6, 7]
    assert front.slot_of(5) == (-35.0, 288.0)
    assert front.slot_of(7) == (105.0, 288.0)
    state = BattleState(tick=188, units=[*ours, *enemy])
    piled = next(unit for unit in ours if unit.index == 5)
    other = next(unit for unit in ours if unit.index == 7)
    assert math.hypot(piled.x - other.x, piled.z - other.z) < 10.0
    orders = regroup_orders(state, 1, abilities=book, front=front)
    by_unit = {order.unit: order for order in orders}
    close = [order for order in orders if order.unit in {5, 7} and order.z == 288.0]
    assert close
    slots = [front.slot_of(order.unit) for order in close]
    assert all(slot is not None for slot in slots)
    for order, slot in zip(close, slots, strict=True):
        assert slot is not None
        assert order.x == slot[0]
        assert order.z == slot[1]
    xs = sorted(slot[0] for slot in slots if slot is not None)
    assert all(xs[i + 1] - xs[i] >= 70.0 for i in range(len(xs) - 1))
    assert abs(front.slot_of(5)[0] - front.slot_of(7)[0]) >= 70.0
    if 5 in by_unit and 7 in by_unit:
        assert abs(by_unit[5].x - by_unit[7].x) >= 70.0 or by_unit[5].z != by_unit[7].z
