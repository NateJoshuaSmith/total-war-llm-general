import json
from pathlib import Path

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import LineIntent, MoveIntent
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.line_order import LineFront
from tw_general.services.skirmish_spot import skirmish_spot_orders
from tw_general.services.skirmish_withdraw import withdraw_gap_x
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
    return BattleState(tick=tick, units=list(units))


def _book(types: dict[int, str]) -> AbilityBook:
    return AbilityBook(_TABLE, types)


def _formed() -> tuple[BattleState, AbilityBook, LineFront]:
    ours = [
        _unit(2, 3, -70, 200),
        _unit(2, 4, 0, 43),
        _unit(2, 5, 70, 200),
        _unit(2, 6, 0, 200),
    ]
    enemy = [_unit(1, 3, 0, 500)]
    book = _book({3: _LINE, 4: _LIGHT, 5: _LINE, 6: _LINE})
    state = _state(*ours, *enemy)
    front = LineFront()
    front.remember_line(state, 2, LineIntent(z=200), book)
    return state, book, front


def test_a_skirmisher_165_m_behind_gets_the_walk() -> None:
    state, book, front = _formed()
    orders = skirmish_spot_orders(state, 2, front, abilities=book)
    assert len(orders) == 1
    order = orders[0]
    assert order.unit == 4
    assert order.x == withdraw_gap_x(front, 0.0)
    assert order.x == -35.0
    assert order.z == 208.0
    assert order.run is False
    assert order.width == 80
    assert order.angle != 0.0
    for slot_unit in front.slots:
        slot = front.slot_of(slot_unit)
        assert slot is not None
        assert abs(order.x - slot[0]) >= 30.0


def test_no_order_when_the_skirmisher_is_within_30_m() -> None:
    state, book, front = _formed()
    close = [
        unit.model_copy(update={"x": -35.0, "z": 208.0}) if unit.index == 4 else unit
        for unit in state.units
    ]
    assert skirmish_spot_orders(_state(*close), 2, front, abilities=book) == []


def test_no_order_when_the_skirmisher_has_withdrawn() -> None:
    state, book, front = _formed()
    front.withdrawn.add(4)
    assert skirmish_spot_orders(state, 2, front, abilities=book) == []


def test_no_order_when_the_skirmisher_is_in_square() -> None:
    state, book, front = _formed()
    assert skirmish_spot_orders(state, 2, front, abilities=book, squared={4}) == []


def test_no_order_when_the_skirmisher_already_has_a_move() -> None:
    state, book, front = _formed()
    assert skirmish_spot_orders(state, 2, front, abilities=book, moved={4}) == []


def test_no_order_while_the_cooldown_has_not_expired() -> None:
    state, book, front = _formed()
    assert (
        skirmish_spot_orders(
            state,
            2,
            front,
            abilities=book,
            cooldown_until={4: 80.0},
            now_s=20.0,
        )
        == []
    )


def test_no_order_when_enemy_infantry_is_within_120_m() -> None:
    state, book, front = _formed()
    close = [*state.units, _unit(1, 4, 0, 150)]
    assert skirmish_spot_orders(_state(*close), 2, front, abilities=book) == []


def test_no_orders_before_any_line_exists() -> None:
    state, book, _front_unused = _formed()
    assert skirmish_spot_orders(state, 2, LineFront(), abilities=book) == []


def test_two_skirmishers_stand_in_the_gaps() -> None:
    ours = [
        _unit(2, 3, -70, 200),
        _unit(2, 4, 40, 43),
        _unit(2, 5, 70, 200),
        _unit(2, 6, 0, 200),
        _unit(2, 8, -40, 43),
    ]
    enemy = _unit(1, 3, 0, 500)
    book = _book({3: _LINE, 4: _LIGHT, 5: _LINE, 6: _LINE, 8: _LIGHT})
    formed = _state(*ours, enemy)
    front = LineFront()
    front.remember_line(formed, 2, LineIntent(z=200), book)
    first = skirmish_spot_orders(formed, 2, front, abilities=book)
    first_spots = {order.unit: (order.x, order.z) for order in first}
    assert first_spots == {4: (35.0, 208.0), 8: (-35.0, 208.0)}
    for order in first:
        for slot_unit in front.slots:
            slot = front.slot_of(slot_unit)
            assert slot is not None
            assert abs(order.x - slot[0]) >= 30.0


def test_a_commander_hold_marks_skirmish_spot(tmp_path: Path) -> None:
    state, book, _front = _formed()
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.prepare()
    decider.decide(state, "ignored")
    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps({"request_id": 4, "plan": "Form", "orders": [{"action": "line", "z": 200}]}),
        encoding="utf-8",
    )
    decider.decide(state, "ignored")
    later = BattleState(tick=5, units=list(state.units))
    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps({"request_id": 5, "plan": "Hold", "orders": []}),
        encoding="utf-8",
    )
    sent = decider.decide(later, "ignored")
    walked = [order for order in sent.orders if isinstance(order, MoveIntent) and order.unit == 4]
    assert len(walked) == 1
    assert walked[0].x == -35.0
    assert walked[0].z == 208.0
    assert walked[0].run is False
    accepted = json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))
    assert any(
        item.get("mark") == "skirmish-spot" and item.get("unit") == 4
        for item in accepted["accepted"]
    )
