import json
import math
from pathlib import Path

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import MoveIntent
from tw_general.services.commander_decider import CommanderDecider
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
        _unit(2, 3, -110, 0),
        _unit(2, 4, -200, 8),
        _unit(2, 5, 110, 0),
        _unit(2, 6, 0, 0),
    ]
    enemy = [
        _unit(1, 1, 0, 400, kind=UnitType.cav),
        _unit(1, 3, 0, 360),
    ]
    types = {3: _LINE, 4: _LIGHT, 5: _LINE, 6: _LINE}
    return _state(*ours, *enemy), _book(types)


def test_a_unit_facing_away_gets_a_facing_only_order() -> None:
    state, book = _healthy()
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    orders = regroup_orders(_state(*turned), 2, abilities=book)
    assert len(orders) == 1
    order = orders[0]
    unit = next(item for item in turned if item.index == 6)
    assert order.unit == 6
    assert order.x == unit.x
    assert order.z == unit.z
    assert order.run is False
    assert order.width == 90
    assert order.angle == 0.0


def test_a_drifted_unit_gets_a_slot_move() -> None:
    state, book = _healthy()
    drifted = [
        unit.model_copy(update={"x": 50.0, "z": 0.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    orders = regroup_orders(_state(*drifted), 2, abilities=book)
    moved = [order for order in orders if order.unit == 6]
    assert len(moved) == 1
    assert moved[0].run is False
    assert moved[0].x != 50.0 or moved[0].z != 0.0
    assert math.hypot(moved[0].x - 50.0, moved[0].z - 0.0) > 30.0


def test_a_healthy_line_gets_no_regroup_order() -> None:
    state, book = _healthy()
    assert regroup_orders(state, 2, abilities=book) == []


def test_no_order_for_a_unit_in_square() -> None:
    state, book = _healthy()
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    assert regroup_orders(_state(*turned), 2, abilities=book, squared={6}) == []


def test_no_order_for_an_engaged_unit() -> None:
    state, book = _healthy()
    close = [
        *state.units,
        _unit(1, 4, 0, 80),
    ]
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit for unit in close
    ]
    orders = regroup_orders(_state(*turned), 2, abilities=book)
    assert all(order.unit != 6 for order in orders)


def test_no_order_when_the_unit_lost_men() -> None:
    state, book = _healthy()
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    assert regroup_orders(_state(*turned), 2, abilities=book, lost_men={6}) == []


def test_no_order_when_the_general_already_ordered_the_unit() -> None:
    state, book = _healthy()
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in state.units
    ]
    assert regroup_orders(_state(*turned), 2, abilities=book, ordered={6}) == []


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
    assert regroup_orders(_state(*turned), 2, abilities=book) == []


def test_skirmisher_gun_cavalry_and_general_are_left_alone() -> None:
    state, book = _healthy()
    turned = [unit.model_copy(update={"bearing": 180.0}) for unit in state.units]
    orders = regroup_orders(_state(*turned), 2, abilities=book)
    assert {order.unit for order in orders} <= {3, 5, 6}


def test_no_order_when_the_target_is_within_85_m_of_enemy_infantry() -> None:
    ours = [
        _unit(2, 3, -110, 0, men=120),
        _unit(2, 5, 0, -80, men=80),
        _unit(2, 6, 110, 0, men=100),
    ]
    enemy = _unit(1, 3, 0, 50)
    book = _book({3: _LINE, 5: _LINE, 6: _LINE})
    orders = regroup_orders(_state(*ours, enemy), 2, abilities=book)
    assert all(order.unit != 5 for order in orders)


def test_no_order_for_a_backward_move_over_15_m() -> None:
    ours = [
        _unit(2, 3, -110, 0),
        _unit(2, 5, 0, 40),
        _unit(2, 6, 110, 0),
    ]
    enemy = _unit(1, 3, 0, 400)
    book = _book({3: _LINE, 5: _LINE, 6: _LINE})
    orders = regroup_orders(_state(*ours, enemy), 2, abilities=book)
    assert all(order.unit != 5 for order in orders)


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
    start = BattleState(tick=4, units=turned_units)
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.prepare()
    decider.decide(start, "ignored")
    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps({"request_id": 4, "plan": "Hold", "orders": []}),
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
    later = BattleState(tick=5, units=turned_units)
    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps({"request_id": 5, "plan": "Hold", "orders": []}),
        encoding="utf-8",
    )
    again = decider.decide(later, "ignored")
    assert all(not (isinstance(order, MoveIntent) and order.unit == 6) for order in again.orders)
