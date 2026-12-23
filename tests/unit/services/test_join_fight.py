import json
import math
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.models.decision import LineIntent, MoveIntent
from tw_general.services.auto_engage import STAND_OFF_M, STAND_OFF_WIDTH_M
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.join_fight import (
    JOIN_CAP,
    JOIN_CROWD_M,
    JOIN_RESEND_S,
    JOIN_SPACING_M,
    JoinTrack,
    join_fight_orders,
    join_report,
)
from tw_general.services.line_order import LineFront, line_moves
from tw_general.services.line_regroup import regroup_orders
from tw_general.services.report import IDLE_AFTER_TICKS, distance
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
    shattered: bool = False,
    gone: bool = False,
    bearing: float = 0.0,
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


def _book(*indexes: int, light: tuple[int, ...] = ()) -> AbilityBook:
    names = {index: _LINE for index in indexes}
    names.update({index: _LIGHT for index in light})
    return AbilityBook(_TABLE, names)


def _fight() -> tuple[Unit, Unit, Unit, Unit]:
    general = _unit(2, 1, -40, -80, kind=UnitType.cav)
    engaged = _unit(2, 2, 0, 0)
    joiner = _unit(2, 3, 160, 100)
    enemy = _unit(1, 1, 0, 100)
    return general, engaged, joiner, enemy


def _orders(
    *units: Unit,
    front: LineFront | None = None,
    abilities: AbilityBook | None = None,
    ordered: tuple[int, ...] = (),
    owned: tuple[int, ...] | None = None,
    squared: tuple[int, ...] = (),
    memory: dict[int, JoinTrack] | None = None,
    now_s: float = 0.0,
    tick: int = 4,
) -> tuple[list[MoveIntent], set[int]]:
    return join_fight_orders(
        _state(*units, tick=tick),
        2,
        LineFront() if front is None else front,
        abilities=abilities,
        ordered=ordered,
        owned=owned,
        squared=squared,
        memory=memory,
        now_s=now_s,
    )


def test_a_line_unit_140m_from_every_enemy_joins_the_fight(
    tmp_path: Path,
) -> None:
    general = _unit(2, 1, -40, -80, kind=UnitType.cav)
    engaged = _unit(2, 2, 0, 0)
    joiner = _unit(2, 3, 140, 100)
    enemy = _unit(1, 1, 0, 100)
    decider = _decider(tmp_path)
    for tick in range(1, IDLE_AFTER_TICKS + 1):
        decider.decide(_state(general, engaged, joiner, enemy, tick=tick), "ignored")
    _drop(tmp_path, IDLE_AFTER_TICKS, [])
    sent = decider.decide(
        _state(general, engaged, joiner, enemy, tick=IDLE_AFTER_TICKS + 1),
        "ignored",
    )
    moved = [order for order in sent.orders if isinstance(order, MoveIntent) and order.unit == 3]
    assert len(moved) == 1
    assert moved[0].run is True
    assert distance(moved[0].x, moved[0].z, enemy.x, enemy.z) == pytest.approx(STAND_OFF_M)


def test_a_far_line_unit_runs_to_the_engaged_enemy() -> None:
    general, engaged, joiner, enemy = _fight()
    orders, holding = _orders(general, engaged, joiner, enemy)
    assert holding == {3}
    assert len(orders) == 1
    order = orders[0]
    assert order.unit == 3
    assert order.run is True
    assert order.width == STAND_OFF_WIDTH_M
    assert distance(order.x, order.z, enemy.x, enemy.z) == pytest.approx(STAND_OFF_M)
    degrees = math.degrees(math.atan2(enemy.x - order.x, enemy.z - order.z))
    if degrees < 0.0:
        degrees += 360.0
    assert order.angle == pytest.approx(degrees)


def test_nothing_happens_when_no_fight_is_on() -> None:
    general, engaged, joiner, enemy = _fight()
    far = enemy.model_copy(update={"z": 400})
    orders, holding = _orders(general, engaged, joiner, far)
    assert orders == []
    assert holding == set()


def test_the_reserve_squared_skirmishers_and_the_general_are_never_picked() -> None:
    general, engaged, joiner, enemy = _fight()
    reserve = _unit(2, 6, 200, 100)
    light = _unit(2, 4, 220, 100)
    front = LineFront()
    front.reserve = 6
    book = _book(2, 3, 6, light=(4,))
    orders, holding = _orders(
        general,
        engaged,
        joiner,
        light,
        reserve,
        enemy,
        front=front,
        abilities=book,
        squared={3},
    )
    assert orders == []
    assert holding == set()
    picked, held = _orders(
        general,
        engaged,
        joiner,
        light,
        reserve,
        enemy,
        front=front,
        abilities=book,
    )
    assert {order.unit for order in picked} == {3}
    assert held == {3}


def test_at_most_two_join_orders_per_decision() -> None:
    general = _unit(2, 1, -40, -80, kind=UnitType.cav)
    engaged = _unit(2, 2, 0, 0)
    enemy = _unit(1, 1, 0, 100)
    joiners = [_unit(2, index, 160 + index * 10, 100) for index in (3, 4, 5)]
    orders, holding = _orders(general, engaged, enemy, *joiners)
    assert len(orders) == JOIN_CAP
    assert [order.unit for order in orders] == [3, 4]
    assert holding == {3, 4}


def test_no_resend_within_30s() -> None:
    general, engaged, joiner, enemy = _fight()
    memory: dict[int, JoinTrack] = {}
    first, holding = _orders(general, engaged, joiner, enemy, memory=memory, now_s=0.0)
    assert len(first) == 1
    assert holding == {3}
    second, still = _orders(
        general,
        engaged,
        joiner,
        enemy,
        memory=memory,
        now_s=JOIN_RESEND_S,
    )
    assert second == []
    assert still == {3}
    third, _held = _orders(
        general,
        engaged,
        joiner,
        enemy,
        memory=memory,
        now_s=JOIN_RESEND_S + 1,
    )
    assert len(third) == 1
    assert third[0].unit == 3


def test_regroup_does_not_move_a_joined_unit() -> None:
    book = _book(2, 3, 4, 5)
    front = LineFront()
    front.form(0.0, 0.0, 70.0, [2, 3, 4, 5])
    ours = [
        _unit(2, 2, -105, 0),
        _unit(2, 3, -35, 0),
        _unit(2, 4, 35, 10, bearing=180.0),
        _unit(2, 5, 105, 0),
    ]
    enemy = _unit(1, 1, -105, 100)
    general = _unit(2, 1, 0, -80, kind=UnitType.cav)
    state = _state(general, *ours, enemy)
    memory: dict[int, JoinTrack] = {}
    join_fight_orders(state, 2, front, abilities=book, memory=memory)
    held = {4}
    regrouped = regroup_orders(
        state,
        2,
        abilities=book,
        ordered=held,
        front=front,
    )
    assert all(order.unit != 4 for order in regrouped)
    free = regroup_orders(state, 2, abilities=book, front=front)
    assert any(order.unit == 4 for order in free)


def test_a_crowded_stand_off_slides_along_the_line_toward_the_joiner() -> None:
    general, engaged, joiner, enemy = _fight()
    blocker = _unit(2, 5, 85, 100)
    orders, _holding = _orders(general, engaged, joiner, blocker, enemy)
    assert len(orders) == 1
    order = orders[0]
    assert order.z == pytest.approx(100.0)
    assert order.x > 85.0
    assert order.x <= joiner.x
    assert distance(order.x, order.z, blocker.x, blocker.z) > 40.0


def test_two_joiners_same_decision_get_points_60m_apart() -> None:
    general = _unit(2, 1, -40, -80, kind=UnitType.cav)
    engaged = _unit(2, 2, 0, 0)
    enemy = _unit(1, 1, 0, 100)
    first = _unit(2, 3, 160, 100)
    second = _unit(2, 4, 180, 100)
    orders, holding = _orders(general, engaged, first, second, enemy)
    assert holding == {3, 4}
    assert len(orders) == 2
    left, right = orders[0], orders[1]
    assert left.z == pytest.approx(right.z)
    assert abs(left.x - right.x) == pytest.approx(JOIN_SPACING_M)
    assert distance(left.x, left.z, right.x, right.z) == pytest.approx(JOIN_SPACING_M)


def test_a_third_joiner_later_gets_a_point_60m_from_both() -> None:
    general = _unit(2, 1, -40, -80, kind=UnitType.cav)
    engaged = _unit(2, 2, 0, 0)
    enemy = _unit(1, 1, 0, 100)
    first = _unit(2, 3, 160, 100)
    second = _unit(2, 4, 180, 100)
    third = _unit(2, 5, 200, 100)
    memory: dict[int, JoinTrack] = {}
    opening, holding = _orders(
        general, engaged, first, second, third, enemy, memory=memory, now_s=0.0
    )
    assert holding == {3, 4}
    assert len(opening) == 2
    later, still = _orders(
        general,
        engaged,
        first,
        second,
        third,
        enemy,
        memory=memory,
        now_s=1.0,
    )
    assert 5 in still
    joined = [order for order in later if order.unit == 5]
    assert len(joined) == 1
    point = joined[0]
    earlier = [(order.x, order.z) for order in opening]
    assert point.z == pytest.approx(opening[0].z)
    gaps = [distance(point.x, point.z, x, z) for x, z in earlier]
    assert all(gap >= JOIN_SPACING_M - 1e-6 for gap in gaps)
    assert min(gaps) == pytest.approx(JOIN_SPACING_M)


def test_join_points_stay_clear_of_each_other_and_standing_units() -> None:
    general = _unit(2, 1, -40, -80, kind=UnitType.cav)
    engaged = _unit(2, 2, 0, 0)
    enemy = _unit(1, 1, 0, 100)
    first = _unit(2, 3, 160, 100)
    second = _unit(2, 4, 180, 100)
    standing = _unit(2, 6, 85, 100)
    orders, _holding = _orders(general, engaged, first, second, standing, enemy)
    assert len(orders) == 2
    points = [(order.x, order.z) for order in orders]
    assert distance(points[0][0], points[0][1], points[1][0], points[1][1]) > JOIN_CROWD_M
    for x, z in points:
        assert distance(x, z, standing.x, standing.z) > JOIN_CROWD_M
        assert distance(x, z, engaged.x, engaged.z) > JOIN_CROWD_M
        assert distance(x, z, general.x, general.z) > JOIN_CROWD_M


def test_a_unit_already_joining_keeps_its_own_slot() -> None:
    general = _unit(2, 1, -40, -80, kind=UnitType.cav)
    engaged = _unit(2, 2, 0, 0)
    enemy = _unit(1, 1, 0, 100)
    first = _unit(2, 3, 160, 100)
    second = _unit(2, 4, 180, 100)
    memory: dict[int, JoinTrack] = {}
    opening, holding = _orders(general, engaged, first, second, enemy, memory=memory, now_s=0.0)
    assert holding == {3, 4}
    slots = {order.unit: (order.x, order.z) for order in opening}
    later, still = _orders(
        general,
        engaged,
        first,
        second,
        enemy,
        memory=memory,
        now_s=JOIN_RESEND_S + 1,
    )
    assert still == {3, 4}
    assert len(later) == 2
    for order in later:
        assert order.x == pytest.approx(slots[order.unit][0])
        assert order.z == pytest.approx(slots[order.unit][1])
    assert memory[3].slot != memory[4].slot


def test_joiners_go_to_the_enemy_mass_on_our_side_of_the_line() -> None:
    general = _unit(2, 1, 0, -80, kind=UnitType.cav)
    ours = [
        _unit(2, 2, -100, 0),
        _unit(2, 4, -77, 0),
        _unit(2, 5, -53, 0),
        _unit(2, 7, -30, 0),
    ]
    joiner = _unit(2, 3, 105, 0)
    enemies = [
        _unit(1, 1, -100, 140),
        _unit(1, 2, -77, 140),
        _unit(1, 3, -53, 140),
        _unit(1, 4, -30, 140),
    ]
    front = LineFront()
    front.form(0.0, -65.0, 70.0, [2, 4, 5, 7])
    orders, holding = _orders(general, *ours, joiner, *enemies, front=front)
    assert holding == {3}
    assert len(orders) == 1
    order = orders[0]
    assert order.unit == 3
    mass_z = 140.0
    assert 0.0 < order.z < mass_z
    assert -100.0 <= order.x <= -30.0


def test_a_joining_unit_within_90m_of_enemy_infantry_gets_no_move() -> None:
    general, engaged, joiner, enemy = _fight()
    memory: dict[int, JoinTrack] = {}
    first, holding = _orders(general, engaged, joiner, enemy, memory=memory, now_s=0.0)
    assert len(first) == 1
    assert holding == {3}
    close = joiner.model_copy(update={"x": 0.0, "z": 190.0})
    assert distance(close.x, close.z, enemy.x, enemy.z) == pytest.approx(90.0)
    second, still = _orders(
        general,
        engaged,
        close,
        enemy,
        memory=memory,
        now_s=JOIN_RESEND_S + 1,
    )
    assert second == []
    assert still == {3}


def test_a_target_that_shifts_10m_gets_no_resend() -> None:
    general, engaged, joiner, enemy = _fight()
    memory: dict[int, JoinTrack] = {}
    first, holding = _orders(general, engaged, joiner, enemy, memory=memory, now_s=0.0)
    assert len(first) == 1
    assert holding == {3}
    shifted = enemy.model_copy(update={"x": 10.0})
    second, still = _orders(
        general,
        engaged,
        joiner,
        shifted,
        memory=memory,
        now_s=10.0,
    )
    assert second == []
    assert still == {3}


def test_a_line_order_leaves_a_joined_unit_out_of_its_slot() -> None:
    general, engaged, joiner, enemy = _fight()
    line = LineIntent(z=0)
    moves = line_moves(_state(general, engaged, joiner, enemy), 2, line, skip={3})
    assert all(move.unit != 3 for move in moves)


def test_join_report_names_the_joining_unit() -> None:
    general, engaged, joiner, enemy = _fight()
    memory: dict[int, JoinTrack] = {}
    _orders(general, engaged, joiner, enemy, memory=memory)
    text = join_report(_state(general, engaged, joiner, enemy), 2, memory)
    assert text == "a2.1.3 to a1.1.1"


def _decider(tmp_path: Path) -> CommanderDecider:
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", full_report_every=100)
    decider.prepare()
    return decider


def _drop(tmp_path: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    payload = {"request_id": request_id, "plan": "Hold", "orders": orders}
    (tmp_path / "commander" / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def test_a_commander_hold_marks_join_and_skips_regroup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    general, engaged, joiner, enemy = _fight()
    extra = _unit(2, 4, 230, 100)
    book = _book(2, 3, 4)
    decider = CommanderDecider(
        tmp_path / "commander",
        tmp_path / "run",
        abilities=book,
        full_report_every=100,
    )
    decider.prepare()
    state = _state(general, engaged, joiner, extra, enemy, tick=4)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 0}])
    decider.decide(state, "ignored")
    later = _state(general, engaged, joiner, extra, enemy, tick=5)
    _drop(tmp_path, 5, [{"action": "move", "unit": 3, "x": 160, "z": 100, "run": False}])
    decider.decide(later, "ignored")
    hold = _state(general, engaged, joiner, extra, enemy, tick=6)
    _drop(tmp_path, 6, [])
    sent = decider.decide(hold, "ignored")
    joined = [order for order in sent.orders if isinstance(order, MoveIntent) and order.unit == 3]
    assert len(joined) == 1
    assert joined[0].run is True
    accepted = json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))
    assert any(
        item.get("mark") == "join" and item.get("unit") == 3 for item in accepted["accepted"]
    )
    joined_state = _state(general, engaged, joiner, extra, enemy, tick=7)
    _drop(tmp_path, 7, [])
    decider.decide(joined_state, "ignored")
    drifted = joiner.model_copy(update={"z": 80, "bearing": 180.0})
    hold_state = _state(general, engaged, drifted, extra, enemy, tick=8)
    _drop(tmp_path, 8, [])
    again = decider.decide(hold_state, "ignored")
    assert all(
        not (isinstance(order, MoveIntent) and order.unit == 3 and order.run is False)
        for order in again.orders
    )
    report = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    assert "join: a2.1.3 to a1.1.1" in str(report["report"])


def test_a_squared_unit_is_not_joined(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    general, engaged, joiner, enemy = _fight()
    square = [Reflex(unit=3, action=ReflexKind.square)]
    decider = _decider(tmp_path)
    state = BattleState(tick=4, units=[general, engaged, joiner, enemy], reflexes=square)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [])
    sent = decider.decide(state, "ignored")
    assert all(order.unit != 3 for order in sent.orders)
