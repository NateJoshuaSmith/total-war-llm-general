import json
import math
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.models.decision import LineIntent, MoveIntent
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.flank_reserve import (
    RESERVE_BEHIND_M,
    RESERVE_HOLD_M,
    reserve_orders,
    reserve_report,
    waiting_spot,
)
from tw_general.services.line_order import LineFront, line_moves, pick_reserve
from tw_general.services.line_regroup import regroup_orders
from tw_general.services.report import IDLE_AFTER_TICKS, build_report, flank_threat
from tw_general.services.unit_abilities import AbilityBook

_LINE = "Inf_Line_Austrian_German_Fusiliers"
_LIGHT = "Inf_Light_Austrian_Grenzers"
_MILITIA = "Inf_Militia_Austrian_Landwehr"
_TABLE = {
    _LINE: ["square_formation"],
    _LIGHT: ["light_infantry_behaviour"],
    _MILITIA: [],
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


def _state(*units: Unit, tick: int = 4, reflexes: list[Reflex] | None = None) -> BattleState:
    return BattleState(tick=tick, units=list(units), reflexes=reflexes or [])


def _book(types: dict[int, str]) -> AbilityBook:
    return AbilityBook(_TABLE, types)


def _four() -> tuple[BattleState, AbilityBook]:
    ours = [
        _unit(2, 3, -105, 200, men=120),
        _unit(2, 5, 105, 200, men=110),
        _unit(2, 6, -35, 200, men=100),
        _unit(2, 7, 35, 200, men=90),
    ]
    enemy = _unit(1, 1, 0, 500)
    book = _book({3: _LINE, 5: _LINE, 6: _LINE, 7: _LINE})
    return _state(*ours, enemy), book


def _three() -> tuple[BattleState, AbilityBook]:
    ours = [
        _unit(2, 3, -70, 200, men=120),
        _unit(2, 5, 70, 200, men=110),
        _unit(2, 6, 0, 200, men=100),
    ]
    enemy = _unit(1, 1, 0, 500)
    book = _book({3: _LINE, 5: _LINE, 6: _LINE})
    return _state(*ours, enemy), book


def _front(state: BattleState, book: AbilityBook, z: float = 200.0) -> LineFront:
    front = LineFront()
    front.remember_line(state, 2, LineIntent(z=z), book)
    return front


def _drop(tmp_path: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    folder = tmp_path / "commander"
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": request_id, "plan": "Hold", "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def _request(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))


def test_the_reserve_is_the_strongest_middle_unit_and_leaves_the_row() -> None:
    state, book = _four()
    row = [unit for unit in state.units if unit.alliance == 2]
    picked = pick_reserve(row, book)
    assert picked is not None
    assert picked.index == 6
    front = _front(state, book)
    assert front.reserve == 6
    assert front.slots == [3, 7, 5]
    assert 6 not in front.slots
    moves = line_moves(state, 2, LineIntent(z=200), book)
    assert 6 not in {move.unit for move in moves}


def test_a_tie_for_reserve_keeps_the_lower_unit_index() -> None:
    ours = [
        _unit(2, 3, -105, 0, men=120),
        _unit(2, 5, 105, 0, men=110),
        _unit(2, 8, -35, 0, men=100),
        _unit(2, 6, 35, 0, men=100),
    ]
    book = _book({3: _LINE, 5: _LINE, 6: _LINE, 8: _LINE})
    picked = pick_reserve(ours, book)
    assert picked is not None
    assert picked.index == 6


def test_three_row_units_have_no_reserve() -> None:
    state, book = _three()
    assert pick_reserve([unit for unit in state.units if unit.alliance == 2], book) is None
    front = _front(state, book)
    assert front.reserve is None
    assert front.slots == [3, 6, 5]


def test_the_line_places_the_reserve_forty_metres_behind_the_centre(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _four()
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    sent = decider.decide(state, "ignored")
    reserve = next(
        order for order in sent.orders if isinstance(order, MoveIntent) and order.unit == 6
    )
    assert reserve.x == 0.0
    assert reserve.z == 200.0 - RESERVE_BEHIND_M
    assert reserve.run is False
    assert reserve.width == 70
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert any(item.get("mark") == "reserve" and item.get("unit") == 6 for item in accepted)
    report = str(_request(tmp_path)["report"])
    assert "reserve: a2.1.6 waiting" in report


def test_a_flank_threat_sends_the_reserve_running_to_the_plug_point() -> None:
    state, book = _four()
    front = _front(state, book)
    threatened = _state(
        _unit(2, 3, -70, 200, men=120, bearing=0.0),
        _unit(2, 5, 70, 200, men=110, bearing=0.0),
        _unit(2, 6, 0, 160, men=100, bearing=0.0),
        _unit(2, 7, 0, 200, men=90, bearing=0.0),
        _unit(1, 1, -160, 200),
        tick=5,
    )
    threat = flank_threat(
        next(unit for unit in threatened.units if unit.index == 3),
        [unit for unit in threatened.units if unit.alliance == 1],
    )
    assert threat is not None
    orders = reserve_orders(threatened, 2, front)
    assert len(orders) == 1
    order = orders[0]
    assert order.unit == 6
    assert order.run is True
    assert order.width == 70
    target = next(unit for unit in threatened.units if unit.index == 3)
    enemy = next(unit for unit in threatened.units if unit.alliance == 1)
    gap = math.hypot(enemy.x - target.x, enemy.z - target.z)
    assert order.x == pytest.approx(target.x + 30.0 * (enemy.x - target.x) / gap)
    assert order.z == pytest.approx(target.z + 30.0 * (enemy.z - target.z) / gap)
    wanted = math.degrees(math.atan2(enemy.x - order.x, enemy.z - order.z))
    if wanted < 0:
        wanted += 360
    assert order.angle == pytest.approx(wanted)
    assert reserve_report(front, threatened, 2) == "a2.1.6 covering a2.1.3 (left) vs a1.1.1"


def test_the_same_threat_does_not_send_a_second_plug() -> None:
    state, book = _four()
    front = _front(state, book)
    threatened = _state(
        _unit(2, 3, -70, 200, men=120),
        _unit(2, 5, 70, 200, men=110),
        _unit(2, 6, 0, 160, men=100),
        _unit(2, 7, 0, 200, men=90),
        _unit(1, 1, -160, 200),
        tick=5,
    )
    assert reserve_orders(threatened, 2, front)
    again = reserve_orders(
        _state(*threatened.units, tick=6),
        2,
        front,
    )
    assert again == []


def test_two_clear_decisions_walk_the_reserve_back() -> None:
    state, book = _four()
    front = _front(state, book)
    threatened = _state(
        _unit(2, 3, -70, 200, men=120),
        _unit(2, 5, 70, 200, men=110),
        _unit(2, 6, -100, 200, men=100),
        _unit(2, 7, 0, 200, men=90),
        _unit(1, 1, -160, 200),
        tick=5,
    )
    assert reserve_orders(threatened, 2, front)
    clear = _state(
        _unit(2, 3, -70, 200, men=120),
        _unit(2, 5, 70, 200, men=110),
        _unit(2, 6, -100, 200, men=100),
        _unit(2, 7, 0, 200, men=90),
        _unit(1, 1, 0, 500),
        tick=6,
    )
    assert reserve_orders(clear, 2, front) == []
    back = reserve_orders(_state(*clear.units, tick=7), 2, front)
    assert len(back) == 1
    assert back[0].unit == 6
    assert back[0].run is False
    assert back[0].x == 0.0
    assert back[0].z == 160.0
    assert reserve_report(front, clear, 2) == "a2.1.6 waiting"


def test_the_reserve_stays_while_an_enemy_is_within_eighty_metres() -> None:
    state, book = _four()
    front = _front(state, book)
    threatened = _state(
        _unit(2, 3, -70, 200, men=120),
        _unit(2, 5, 70, 200, men=110),
        _unit(2, 6, -100, 200, men=100),
        _unit(2, 7, 0, 200, men=90),
        _unit(1, 1, -160, 200),
        tick=5,
    )
    assert reserve_orders(threatened, 2, front)
    near = _state(
        _unit(2, 3, -70, 200, men=120),
        _unit(2, 5, 70, 200, men=110),
        _unit(2, 6, -100, 50, men=100),
        _unit(2, 7, 0, 200, men=90),
        _unit(1, 1, -100, 0),
        tick=6,
    )
    reserve = next(unit for unit in near.units if unit.index == 6)
    enemy = next(unit for unit in near.units if unit.alliance == 1)
    assert math.hypot(enemy.x - reserve.x, enemy.z - reserve.z) == 50.0
    assert 50.0 < RESERVE_HOLD_M
    assert reserve_orders(near, 2, front) == []
    assert reserve_orders(_state(*near.units, tick=7), 2, front) == []
    assert front.reserve_clear == 0
    assert reserve_report(front, near, 2) == "a2.1.6 covering a2.1.3 (left) vs a1.1.1"
    gone = _state(
        _unit(2, 3, -70, 200, men=120),
        _unit(2, 5, 70, 200, men=110),
        _unit(2, 6, -100, 50, men=100),
        _unit(2, 7, 0, 200, men=90),
        _unit(1, 1, -100, 0, gone=True),
        tick=8,
    )
    assert reserve_orders(gone, 2, front) == []
    back = reserve_orders(_state(*gone.units, tick=9), 2, front)
    assert len(back) == 1
    assert back[0].unit == 6
    assert back[0].run is False
    assert back[0].x == 0.0
    assert back[0].z == 160.0
    assert reserve_report(front, gone, 2) == "a2.1.6 waiting"


def test_a_routing_enemy_does_not_pull_the_reserve() -> None:
    state, book = _four()
    front = _front(state, book)
    routing_flank = _state(
        _unit(2, 3, -70, 200, men=120, bearing=0.0),
        _unit(2, 5, 70, 200, men=110, bearing=0.0),
        _unit(2, 6, 0, 160, men=100, bearing=0.0),
        _unit(2, 7, 0, 200, men=90, bearing=0.0),
        _unit(1, 1, -160, 200, routing=True),
        tick=5,
    )
    assert reserve_orders(routing_flank, 2, front) == []
    assert reserve_report(front, routing_flank, 2) == "a2.1.6 waiting"


def test_regroup_and_auto_engage_skip_the_reserve() -> None:
    state, book = _four()
    front = _front(state, book)
    drifted = _state(
        _unit(2, 3, -70, 200),
        _unit(2, 5, 70, 200),
        _unit(2, 6, 80, 80, men=100, bearing=180.0),
        _unit(2, 7, 0, 200),
        _unit(1, 1, 0, 500),
    )
    regrouped = regroup_orders(drifted, 2, abilities=book, front=front)
    assert all(order.unit != 6 for order in regrouped)


def test_a_commander_hold_does_not_auto_engage_or_regroup_the_reserve(
    tmp_path: Path,
) -> None:
    book = _book({3: _LINE, 5: _LINE, 6: _LINE, 7: _LINE})
    formed = [
        _unit(2, 3, -70, 200),
        _unit(2, 5, 70, 200),
        _unit(2, 6, 0, 160),
        _unit(2, 7, 0, 200),
        _unit(1, 1, 0, 280),
    ]
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.prepare()
    start = _state(*formed, tick=4)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    for tick in range(5, 5 + IDLE_AFTER_TICKS):
        decider.decide(_state(*formed, tick=tick), "ignored")
    hold_tick = 5 + IDLE_AFTER_TICKS
    _drop(tmp_path, hold_tick - 1, [])
    sent = decider.decide(_state(*formed, tick=hold_tick), "ignored")
    assert all(not (isinstance(order, MoveIntent) and order.unit == 6) for order in sent.orders)
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert not any(
        isinstance(item, dict) and item.get("unit") == 6 and item.get("mark") == "auto-engage"
        for item in accepted
    )
    assert not any(
        isinstance(item, dict) and item.get("unit") == 6 and item.get("mark") == "regroup"
        for item in accepted
    )


def test_the_generals_order_for_the_reserve_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _four()
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.decide(state, "ignored")
    _drop(
        tmp_path,
        4,
        [
            {"action": "line", "z": 200},
            {"action": "move", "unit": 6, "x": 40, "z": 40, "run": False},
        ],
    )
    sent = decider.decide(state, "ignored")
    moves = [order for order in sent.orders if isinstance(order, MoveIntent) and order.unit == 6]
    assert len(moves) == 1
    assert moves[0].x == 40
    assert moves[0].z == 40


def test_a_routing_or_squared_reserve_gets_nothing() -> None:
    state, book = _four()
    front = _front(state, book)
    routing = _state(
        _unit(2, 3, -70, 200),
        _unit(2, 5, 70, 200),
        _unit(2, 6, 0, 0, routing=True),
        _unit(2, 7, 0, 200),
        _unit(1, 1, 0, 500),
    )
    assert reserve_orders(routing, 2, front) == []
    squared = _state(
        _unit(2, 3, -70, 200),
        _unit(2, 5, 70, 200),
        _unit(2, 6, 0, 0),
        _unit(2, 7, 0, 200),
        _unit(1, 1, 0, 500),
        reflexes=[Reflex(unit=6, action=ReflexKind.square)],
    )
    assert reserve_orders(squared, 2, front, squared={6}) == []


def test_the_report_line_shows_none_waiting_and_covering() -> None:
    state, book = _three()
    assert "reserve: none" in build_report(state)
    four, book4 = _four()
    front = _front(four, book4)
    waiting = reserve_report(front, four, 2)
    assert waiting == "a2.1.6 waiting"
    threatened = _state(
        _unit(2, 3, -70, 200, men=120),
        _unit(2, 5, 70, 200, men=110),
        _unit(2, 6, 0, 160, men=100),
        _unit(2, 7, 0, 200, men=90),
        _unit(1, 1, -160, 200),
    )
    reserve_orders(threatened, 2, front)
    assert reserve_report(front, threatened, 2) == "a2.1.6 covering a2.1.3 (left) vs a1.1.1"
    report = build_report(threatened, reserve=reserve_report(front, threatened, 2))
    assert "reserve: a2.1.6 covering a2.1.3 (left) vs a1.1.1" in report


def test_waiting_spot_is_behind_the_line_when_the_enemy_is_south() -> None:
    state, book = _four()
    flipped = _state(
        *[unit for unit in state.units if unit.alliance == 2],
        _unit(1, 1, 0, -400),
    )
    front = _front(flipped, book, z=-200)
    spot = waiting_spot(front, flipped, 2)
    assert spot == (0.0, -160.0)
