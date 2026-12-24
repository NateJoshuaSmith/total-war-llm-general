import json
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import (
    AttackIntent,
    GroupMoveIntent,
    HaltIntent,
    LineIntent,
    MoveIntent,
)
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.line_order import LineFront
from tw_general.services.line_regroup import regroup_orders
from tw_general.services.run_near_enemy import RUN_NEAR_ENEMY_M, run_near_enemy
from tw_general.services.unit_abilities import AbilityBook

_LINE = "Inf_Line_Austrian_German_Fusiliers"
_TABLE = {_LINE: ["square_formation"]}


def _unit(
    alliance: int,
    index: int,
    x: float,
    z: float,
    *,
    kind: UnitType = UnitType.inf,
    men: int = 100,
    shattered: bool = False,
    gone: bool = False,
    routing: bool = False,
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


def _move(unit: int, *, run: bool = False) -> MoveIntent:
    return MoveIntent(unit=unit, x=10, z=20, run=run)


def _attack(unit: int, *, run: bool = False) -> AttackIntent:
    return AttackIntent(unit=unit, target=1, run=run)


def _group(*, run: bool = False) -> GroupMoveIntent:
    return GroupMoveIntent(units=[3, 5], x=0, z=20, angle=0, width=80, run=run)


def test_run_near_enemy_distance_is_150_m() -> None:
    assert RUN_NEAR_ENEMY_M == 150.0


def test_a_move_and_an_attack_run_when_enemy_infantry_is_100_m_away() -> None:
    ours = _unit(2, 3, 0, 0)
    enemy = _unit(1, 1, 0, 100)
    orders = run_near_enemy(_state(ours, enemy), 2, [_move(3), _attack(3)])
    assert orders == [_move(3, run=True), _attack(3, run=True)]


def test_run_stays_as_given_when_the_nearest_enemy_is_200_m_away() -> None:
    ours = _unit(2, 3, 0, 0)
    enemy = _unit(1, 1, 0, 200)
    walking = _move(3, run=False)
    running = _attack(3, run=True)
    assert run_near_enemy(_state(ours, enemy), 2, [walking, running]) == [walking, running]


def test_artillery_and_the_general_keep_the_run_they_were_given() -> None:
    gun = _unit(2, 2, 0, 0, kind=UnitType.art)
    general = _unit(2, 1, 10, 0, kind=UnitType.cav)
    enemy = _unit(1, 1, 0, 100)
    gun_move = _move(2, run=False)
    general_move = _move(1, run=False)
    orders = run_near_enemy(_state(gun, general, enemy), 2, [gun_move, general_move])
    assert orders == [gun_move, general_move]


def test_shattered_or_gone_enemies_do_not_count() -> None:
    ours = _unit(2, 3, 0, 0)
    shattered = _unit(1, 1, 0, 100, shattered=True)
    gone = _unit(1, 2, 0, 80, gone=True)
    walking = _move(3, run=False)
    assert run_near_enemy(_state(ours, shattered, gone), 2, [walking]) == [walking]


def test_a_group_move_runs_when_one_unit_is_140_m_from_an_enemy() -> None:
    left = _unit(2, 3, 0, 0)
    right = _unit(2, 5, 80, 0)
    enemy = _unit(1, 1, 0, 140)
    walking = _group()
    orders = run_near_enemy(_state(left, right, enemy), 2, [walking])
    assert orders == [_group(run=True)]


def test_a_group_move_walks_when_the_nearest_enemy_is_160_m_away() -> None:
    left = _unit(2, 3, 0, 0)
    right = _unit(2, 5, 80, 0)
    enemy = _unit(1, 1, 0, 160)
    walking = _group()
    assert run_near_enemy(_state(left, right, enemy), 2, [walking]) == [walking]


def test_a_group_move_ignores_a_shattered_or_routing_only_enemy() -> None:
    left = _unit(2, 3, 0, 0)
    right = _unit(2, 5, 80, 0)
    shattered = _unit(1, 1, 0, 100, shattered=True)
    routing = _unit(1, 2, 0, 80, routing=True)
    walking = _group()
    assert run_near_enemy(_state(left, right, shattered, routing), 2, [walking]) == [walking]


def test_halt_and_already_running_orders_are_left_alone() -> None:
    ours = _unit(2, 3, 0, 0)
    enemy = _unit(1, 1, 0, 100)
    halt = HaltIntent(unit=3)
    running = _move(3, run=True)
    assert run_near_enemy(_state(ours, enemy), 2, [halt, running]) == [halt, running]


def _drop(tmp_path: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    payload = {"request_id": request_id, "plan": "Hold", "orders": orders}
    (tmp_path / "commander" / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def test_commander_sets_run_on_a_near_move_and_attack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours = _unit(2, 3, 0, 0)
    other = _unit(2, 4, 20, 0)
    enemy = _unit(1, 1, 0, 100)
    state = _state(ours, other, enemy)
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run")
    decider.prepare()
    decider.decide(state, "ignored")
    _drop(
        tmp_path,
        4,
        [
            {"action": "move", "unit": 3, "x": 10, "z": 20, "run": False},
            {"action": "attack", "unit": 4, "target": 1, "run": False},
        ],
    )
    sent = decider.decide(state, "ignored")
    moved = next(order for order in sent.orders if isinstance(order, MoveIntent))
    attacked = next(order for order in sent.orders if isinstance(order, AttackIntent))
    assert moved.run is True
    assert attacked.run is True


def test_commander_keeps_run_when_the_nearest_enemy_is_200_m_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours = _unit(2, 3, 0, 0)
    enemy = _unit(1, 1, 0, 200)
    state = _state(ours, enemy)
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run")
    decider.prepare()
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "move", "unit": 3, "x": 10, "z": 20, "run": False}])
    sent = decider.decide(state, "ignored")
    moved = next(order for order in sent.orders if isinstance(order, MoveIntent))
    assert moved.run is False


def test_a_regroup_move_near_the_enemy_is_set_to_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours = [
        _unit(2, 1, 0, -80, kind=UnitType.cav),
        _unit(2, 2, 0, -40, kind=UnitType.art),
        _unit(2, 3, -70, 0),
        _unit(2, 5, 70, 0),
        _unit(2, 6, 0, 0),
    ]
    enemy = _unit(1, 3, 0, 140)
    book = AbilityBook(_TABLE, {3: _LINE, 5: _LINE, 6: _LINE})
    formed = _state(*ours, enemy)
    turned = [
        unit.model_copy(update={"bearing": 180.0}) if unit.index == 6 else unit
        for unit in formed.units
    ]
    front = LineFront()
    front.remember_line(formed, 2, LineIntent(z=0), book)
    proposed = regroup_orders(_state(*turned), 2, abilities=book, front=front)
    assert any(order.unit == 6 and order.run is False for order in proposed)

    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.prepare()
    decider.decide(formed, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 0}])
    decider.decide(formed, "ignored")
    later = BattleState(tick=5, units=turned)
    _drop(tmp_path, 5, [])
    sent = decider.decide(later, "ignored")
    regrouped = [
        order for order in sent.orders if isinstance(order, MoveIntent) and order.unit == 6
    ]
    assert len(regrouped) == 1
    assert regrouped[0].run is True
    accepted = json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))
    assert any(
        item.get("mark") == "regroup" and item.get("unit") == 6 and item.get("run") is True
        for item in accepted["accepted"]
    )


def _line_book() -> AbilityBook:
    return AbilityBook(_TABLE, {3: _LINE, 5: _LINE, 6: _LINE})


def _line_row(*, enemy_z: float, tick: int = 4) -> BattleState:
    return _state(
        _unit(2, 3, -70, 200),
        _unit(2, 5, 0, 200),
        _unit(2, 6, 70, 200),
        _unit(1, 4, 0, enemy_z),
        tick=tick,
    )


def test_a_line_attack_runs_when_the_enemy_is_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    book = _line_book()
    formed = _line_row(enemy_z=340)
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.prepare()
    decider.decide(formed, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(formed, "ignored")
    later = _line_row(enemy_z=340, tick=5)
    _drop(tmp_path, 5, [{"action": "line_attack", "target": "a1.1.4"}])
    sent = decider.decide(later, "ignored")
    group = next(order for order in sent.orders if isinstance(order, GroupMoveIntent))
    assert group.run is True


def test_claude_run_on_a_line_order_is_kept_when_the_enemy_is_far(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    book = _line_book()
    formed = _line_row(enemy_z=500)
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.prepare()
    decider.decide(formed, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(formed, "ignored")
    later = _line_row(enemy_z=500, tick=5)
    _drop(tmp_path, 5, [{"action": "line_advance", "distance": 60, "run": True}])
    sent = decider.decide(later, "ignored")
    group = next(order for order in sent.orders if isinstance(order, GroupMoveIntent))
    assert group.run is True
