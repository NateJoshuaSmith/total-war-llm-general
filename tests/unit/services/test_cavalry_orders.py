import json
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import AttackIntent, LineIntent, MoveIntent
from tw_general.services.cavalry_orders import (
    PULL_BACK_M,
    REAR_M,
    WAIT_BEHIND_M,
    CavalryTrack,
    cavalry_orders,
    cavalry_report,
    waiting_spot,
)
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.line_order import LineFront
from tw_general.services.report import build_report, facing_side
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
    initial_men: int = 100,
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
        initial_men=initial_men,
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


def _front(state: BattleState, book: AbilityBook, z: float = 200.0) -> LineFront:
    front = LineFront()
    front.remember_line(state, 2, LineIntent(z=z), book)
    return front


def _four_line() -> tuple[BattleState, AbilityBook]:
    ours = [
        _unit(2, 3, -105, 200, men=120),
        _unit(2, 5, 105, 200, men=110),
        _unit(2, 6, -35, 200, men=100),
        _unit(2, 7, 35, 200, men=90),
    ]
    enemy = _unit(1, 1, 0, 500)
    book = _book({3: _LINE, 5: _LINE, 6: _LINE, 7: _LINE})
    return _state(*ours, enemy), book


def _drop(tmp_path: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    folder = tmp_path / "commander"
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": request_id, "plan": "Hold", "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def _request(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))


def test_recovering_at_39_percent_walks_back_and_does_not_charge() -> None:
    line, book = _four_line()
    front = _front(line, book)
    cav = _unit(2, 8, 0, 0, kind=UnitType.cav, men=39, initial_men=100)
    enemy_cav = _unit(1, 8, 0, 200, kind=UnitType.cav)
    state = _state(*[unit for unit in line.units if unit.alliance == 2], cav, enemy_cav)
    memory: dict[int, CavalryTrack] = {}
    orders = cavalry_orders(state, 2, front, memory=memory, now_s=12.0)
    assert len(orders) == 1
    move = orders[0]
    assert isinstance(move, MoveIntent)
    assert move.unit == 8
    assert move.run is False
    assert cavalry_report(state, 2, memory) == "a2.1.8 recovering"


def test_pull_back_after_20_s_in_melee_and_recharge_after_15_s() -> None:
    infantry = _unit(2, 3, 0, 80)
    enemy = _unit(1, 3, 0, 0, bearing=0.0)
    cav = _unit(2, 8, 80, 0, kind=UnitType.cav)
    memory: dict[int, CavalryTrack] = {}
    first = cavalry_orders(
        _state(cav, infantry, enemy),
        2,
        LineFront(),
        memory=memory,
        now_s=0.0,
    )
    assert len(first) == 1
    assert isinstance(first[0], AttackIntent)
    close = _unit(2, 8, 25, 0, kind=UnitType.cav)
    started = cavalry_orders(
        _state(close, infantry, enemy),
        2,
        LineFront(),
        memory=memory,
        now_s=3.0,
    )
    assert started == []
    still = cavalry_orders(
        _state(close, infantry, enemy),
        2,
        LineFront(),
        memory=memory,
        now_s=21.0,
    )
    assert still == []
    pulled = cavalry_orders(
        _state(close, infantry, enemy),
        2,
        LineFront(),
        memory=memory,
        now_s=24.0,
    )
    assert len(pulled) == 1
    move = pulled[0]
    assert isinstance(move, MoveIntent)
    assert move.run is True
    assert move.unit == 8
    assert abs(((move.x - enemy.x) ** 2 + (move.z - enemy.z) ** 2) ** 0.5 - PULL_BACK_M) < 0.01
    assert cavalry_report(_state(close, infantry, enemy), 2, memory) == "a2.1.8 pulling back"
    cooling = cavalry_orders(
        _state(_unit(2, 8, 80, 0, kind=UnitType.cav), infantry, enemy),
        2,
        LineFront(),
        memory=memory,
        now_s=36.0,
    )
    assert cooling == []
    again = cavalry_orders(
        _state(_unit(2, 8, 80, 0, kind=UnitType.cav), infantry, enemy),
        2,
        LineFront(),
        memory=memory,
        now_s=39.0,
    )
    assert len(again) == 1
    assert isinstance(again[0], AttackIntent)
    assert again[0].target == 3


def test_counter_cavalry_when_enemy_cavalry_is_200_m_from_our_infantry() -> None:
    infantry = _unit(2, 3, 0, 0)
    cav = _unit(2, 8, 40, 0, kind=UnitType.cav)
    enemy_cav = _unit(1, 8, 0, 200, kind=UnitType.cav)
    memory: dict[int, CavalryTrack] = {}
    orders = cavalry_orders(
        _state(infantry, cav, enemy_cav),
        2,
        LineFront(),
        memory=memory,
        now_s=0.0,
    )
    assert len(orders) == 1
    attack = orders[0]
    assert isinstance(attack, AttackIntent)
    assert attack.unit == 8
    assert attack.target == 8
    assert attack.run is True
    assert cavalry_report(_state(infantry, cav, enemy_cav), 2, memory) == (
        "a2.1.8 countering a1.1.8"
    )


def test_flank_attack_when_our_cavalry_is_on_the_enemy_side() -> None:
    infantry = _unit(2, 3, 0, 80)
    enemy = _unit(1, 3, 0, 0, bearing=0.0)
    cav = _unit(2, 8, 80, 0, kind=UnitType.cav)
    assert facing_side(enemy.bearing or 0.0, cav.x - enemy.x, cav.z - enemy.z) == "right"
    memory: dict[int, CavalryTrack] = {}
    orders = cavalry_orders(
        _state(infantry, enemy, cav),
        2,
        LineFront(),
        memory=memory,
        now_s=0.0,
    )
    assert len(orders) == 1
    attack = orders[0]
    assert isinstance(attack, AttackIntent)
    assert attack.target == 3
    assert attack.run is True
    assert cavalry_report(_state(infantry, enemy, cav), 2, memory) == (
        "a2.1.8 charging a1.1.3 (flank)"
    )


def test_a_move_to_the_rear_point_when_our_cavalry_is_in_front() -> None:
    infantry = _unit(2, 3, 40, 40)
    enemy = _unit(1, 3, 0, 0, bearing=0.0)
    cav = _unit(2, 8, 0, 80, kind=UnitType.cav)
    assert facing_side(enemy.bearing or 0.0, cav.x - enemy.x, cav.z - enemy.z) == "front"
    orders = cavalry_orders(_state(infantry, enemy, cav), 2, LineFront(), now_s=0.0)
    assert len(orders) == 1
    move = orders[0]
    assert isinstance(move, MoveIntent)
    assert move.run is True
    assert move.x == pytest.approx(0.0)
    assert move.z == pytest.approx(-REAR_M)


def test_a_routing_enemy_is_attacked_and_a_lone_gun_is_left_waiting() -> None:
    cav = _unit(2, 8, 0, 0, kind=UnitType.cav)
    routing = _unit(1, 4, 0, 200, routing=True)
    gun = _unit(1, 6, 300, 0, kind=UnitType.art)
    routing_orders = cavalry_orders(_state(cav, routing), 2, LineFront(), now_s=0.0)
    assert isinstance(routing_orders[0], AttackIntent)
    assert routing_orders[0].target == 4
    memory: dict[int, CavalryTrack] = {}
    gun_orders = cavalry_orders(_state(cav, gun), 2, LineFront(), memory=memory, now_s=0.0)
    assert gun_orders == []
    assert cavalry_report(_state(cav, gun), 2, memory) == "a2.1.8 waiting"


def test_waiting_spot_when_nothing_applies() -> None:
    state, book = _four_line()
    front = _front(state, book)
    cav = _unit(2, 8, 200, 200, kind=UnitType.cav)
    far = _unit(1, 1, 0, 800)
    battle = _state(*[unit for unit in state.units if unit.alliance == 2], cav, far)
    spot = waiting_spot(cav, battle, 2, front, (200.0, 200.0))
    assert spot is not None
    assert spot[1] == pytest.approx(200.0 - WAIT_BEHIND_M)
    memory: dict[int, CavalryTrack] = {}
    orders = cavalry_orders(battle, 2, front, memory=memory, now_s=0.0)
    assert len(orders) == 1
    move = orders[0]
    assert isinstance(move, MoveIntent)
    assert move.run is False
    assert move.x == pytest.approx(spot[0])
    assert move.z == pytest.approx(spot[1])
    assert cavalry_report(battle, 2, memory) == "a2.1.8 waiting"
    no_line = cavalry_orders(battle, 2, LineFront(), now_s=0.0)
    assert no_line == []


def test_the_generals_own_order_wins_and_unit_1_never_gets_cavalry_orders() -> None:
    general = _unit(2, 1, 0, -40, kind=UnitType.cav)
    cav = _unit(2, 8, 40, 0, kind=UnitType.cav)
    infantry = _unit(2, 3, 0, 0)
    enemy_cav = _unit(1, 8, 0, 200, kind=UnitType.cav)
    state = _state(general, cav, infantry, enemy_cav)
    skipped = cavalry_orders(state, 2, LineFront(), ordered={8}, now_s=0.0)
    assert skipped == []
    orders = cavalry_orders(state, 2, LineFront(), now_s=0.0)
    assert {order.unit for order in orders} == {8}
    only_general = cavalry_orders(_state(general, infantry, enemy_cav), 2, LineFront(), now_s=0.0)
    assert only_general == []
    assert cavalry_report(_state(general, infantry, enemy_cav), 2) == "none"


def test_recover_beats_counter_and_counter_beats_flank() -> None:
    line, book = _four_line()
    front = _front(line, book)
    infantry = [unit for unit in line.units if unit.alliance == 2]
    hurt = _unit(2, 8, 80, 0, kind=UnitType.cav, men=39, initial_men=100)
    enemy_cav = _unit(1, 8, 0, 200, kind=UnitType.cav)
    enemy_inf = _unit(1, 3, 0, 0)
    recovered = cavalry_orders(
        _state(*infantry, hurt, enemy_cav, enemy_inf),
        2,
        front,
        now_s=0.0,
    )
    assert isinstance(recovered[0], MoveIntent)
    cav = _unit(2, 8, 80, 0, kind=UnitType.cav)
    countered = cavalry_orders(
        _state(*infantry, cav, enemy_cav, enemy_inf),
        2,
        front,
        now_s=0.0,
    )
    assert isinstance(countered[0], AttackIntent)
    assert countered[0].target == 8


def test_the_report_line_shows_none_waiting_charging_and_countering() -> None:
    general = _unit(2, 1, 0, -40, kind=UnitType.cav)
    infantry = _unit(2, 3, 0, 0)
    enemy = _unit(1, 1, 0, 500)
    assert "cavalry: none" in build_report(_state(general, infantry, enemy))
    cav = _unit(2, 8, 200, 0, kind=UnitType.cav)
    waiting = _state(general, infantry, cav, enemy)
    assert cavalry_report(waiting, 2) == "a2.1.8 waiting"
    assert "cavalry: a2.1.8 waiting" in build_report(waiting, cavalry=cavalry_report(waiting, 2))


def test_commander_marks_cavalry_orders_and_the_general_order_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    general = _unit(2, 1, 0, -40, kind=UnitType.cav)
    cav = _unit(2, 8, 40, 0, kind=UnitType.cav)
    infantry = _unit(2, 3, 0, 0)
    enemy_cav = _unit(1, 8, 0, 200, kind=UnitType.cav)
    state = _state(general, cav, infantry, enemy_cav)
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run")
    decider.prepare()
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [])
    sent = decider.decide(state, "ignored")
    attacks = [order for order in sent.orders if isinstance(order, AttackIntent)]
    assert len(attacks) == 1
    assert attacks[0].unit == 8
    assert attacks[0].target == 8
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert any(item.get("mark") == "cavalry" and item.get("unit") == 8 for item in accepted)
    report = str(_request(tmp_path)["report"])
    assert "cavalry: a2.1.8 countering a1.1.8" in report

    held = CommanderDecider(tmp_path / "held", tmp_path / "held-run")
    held.prepare()
    held.decide(state, "ignored")
    folder = tmp_path / "held"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "decision.json").write_text(
        json.dumps(
            {
                "request_id": 4,
                "plan": "Hold",
                "orders": [{"action": "halt", "unit": 8}],
            }
        ),
        encoding="utf-8",
    )
    overridden = held.decide(state, "ignored")
    assert not any(
        isinstance(order, AttackIntent) and order.unit == 8 for order in overridden.orders
    )
    assert any(order.unit == 8 and order.action == "halt" for order in overridden.orders)


def test_same_target_two_decisions_in_a_row_gives_one_order() -> None:
    infantry = _unit(2, 3, 0, 0)
    cav = _unit(2, 8, 40, 0, kind=UnitType.cav)
    enemy_cav = _unit(1, 8, 0, 200, kind=UnitType.cav)
    memory: dict[int, CavalryTrack] = {}
    first = cavalry_orders(
        _state(infantry, cav, enemy_cav),
        2,
        LineFront(),
        memory=memory,
        now_s=0.0,
    )
    assert len(first) == 1
    assert isinstance(first[0], AttackIntent)
    second = cavalry_orders(
        _state(infantry, cav, enemy_cav),
        2,
        LineFront(),
        memory=memory,
        now_s=6.0,
    )
    assert second == []
    assert cavalry_report(_state(infantry, cav, enemy_cav), 2, memory) == (
        "a2.1.8 countering a1.1.8"
    )


def test_a_new_target_sends_a_new_order() -> None:
    infantry = _unit(2, 3, 0, 0)
    cav = _unit(2, 8, 40, 0, kind=UnitType.cav)
    first_foe = _unit(1, 8, 0, 200, kind=UnitType.cav)
    memory: dict[int, CavalryTrack] = {}
    first = cavalry_orders(
        _state(infantry, cav, first_foe),
        2,
        LineFront(),
        memory=memory,
        now_s=0.0,
    )
    assert isinstance(first[0], AttackIntent)
    assert first[0].target == 8
    next_foe = _unit(1, 9, 0, 180, kind=UnitType.cav)
    second = cavalry_orders(
        _state(infantry, cav, next_foe),
        2,
        LineFront(),
        memory=memory,
        now_s=6.0,
    )
    assert len(second) == 1
    assert isinstance(second[0], AttackIntent)
    assert second[0].target == 9


def test_no_counter_when_enemy_cavalry_is_50_m_from_their_infantry() -> None:
    infantry = _unit(2, 3, 0, 0)
    cav = _unit(2, 8, 40, 0, kind=UnitType.cav)
    enemy_cav = _unit(1, 8, 0, 200, kind=UnitType.cav)
    enemy_inf = _unit(1, 3, 0, 250)
    memory: dict[int, CavalryTrack] = {}
    orders = cavalry_orders(
        _state(infantry, cav, enemy_cav, enemy_inf),
        2,
        LineFront(),
        memory=memory,
        now_s=0.0,
    )
    assert not any(isinstance(order, AttackIntent) for order in orders)
    assert cavalry_report(_state(infantry, cav, enemy_cav, enemy_inf), 2, memory) == (
        "a2.1.8 waiting"
    )


def test_counter_when_enemy_cavalry_is_200_m_from_their_infantry() -> None:
    infantry = _unit(2, 3, 0, 0)
    cav = _unit(2, 8, 40, 0, kind=UnitType.cav)
    enemy_cav = _unit(1, 8, 0, 200, kind=UnitType.cav)
    enemy_inf = _unit(1, 3, 0, 400)
    memory: dict[int, CavalryTrack] = {}
    orders = cavalry_orders(
        _state(infantry, cav, enemy_cav, enemy_inf),
        2,
        LineFront(),
        memory=memory,
        now_s=0.0,
    )
    assert len(orders) == 1
    attack = orders[0]
    assert isinstance(attack, AttackIntent)
    assert attack.unit == 8
    assert attack.target == 8
    assert attack.run is True
    assert cavalry_report(_state(infantry, cav, enemy_cav, enemy_inf), 2, memory) == (
        "a2.1.8 countering a1.1.8"
    )


def test_ongoing_counter_runs_back_when_the_target_joins_their_infantry() -> None:
    infantry = _unit(2, 3, 0, 0)
    cav = _unit(2, 8, 40, 0, kind=UnitType.cav)
    enemy_cav = _unit(1, 8, 0, 200, kind=UnitType.cav)
    enemy_inf = _unit(1, 3, 0, 400)
    memory: dict[int, CavalryTrack] = {}
    first = cavalry_orders(
        _state(infantry, cav, enemy_cav, enemy_inf),
        2,
        LineFront(),
        memory=memory,
        now_s=0.0,
    )
    assert isinstance(first[0], AttackIntent)
    moved_cav = _unit(2, 8, 20, 80, kind=UnitType.cav)
    covered = _unit(1, 8, 0, 350, kind=UnitType.cav)
    later = cavalry_orders(
        _state(infantry, moved_cav, covered, enemy_inf),
        2,
        LineFront(),
        memory=memory,
        now_s=6.0,
    )
    assert len(later) == 1
    move = later[0]
    assert isinstance(move, MoveIntent)
    assert move.unit == 8
    assert move.run is True
    assert move.x == pytest.approx(40.0)
    assert move.z == pytest.approx(0.0)
    assert cavalry_report(_state(infantry, moved_cav, covered, enemy_inf), 2, memory) == (
        "a2.1.8 waiting"
    )


def test_no_flank_charge_when_another_enemy_infantry_is_60_m_away() -> None:
    infantry = _unit(2, 3, 0, 80)
    enemy = _unit(1, 3, 0, 0, bearing=0.0)
    cover = _unit(1, 4, 60, 0, bearing=0.0)
    cav = _unit(2, 8, 80, 0, kind=UnitType.cav)
    memory: dict[int, CavalryTrack] = {}
    orders = cavalry_orders(
        _state(infantry, enemy, cover, cav),
        2,
        LineFront(),
        memory=memory,
        now_s=0.0,
    )
    assert not any(isinstance(order, AttackIntent) for order in orders)
    assert cavalry_report(_state(infantry, enemy, cover, cav), 2, memory) == "a2.1.8 waiting"


def test_the_same_order_is_resent_after_31_s() -> None:
    infantry = _unit(2, 3, 0, 0)
    cav = _unit(2, 8, 40, 0, kind=UnitType.cav)
    enemy_cav = _unit(1, 8, 0, 200, kind=UnitType.cav)
    memory: dict[int, CavalryTrack] = {}
    first = cavalry_orders(
        _state(infantry, cav, enemy_cav),
        2,
        LineFront(),
        memory=memory,
        now_s=0.0,
    )
    assert len(first) == 1
    later = cavalry_orders(
        _state(infantry, cav, enemy_cav),
        2,
        LineFront(),
        memory=memory,
        now_s=31.0,
    )
    assert len(later) == 1
    assert isinstance(later[0], AttackIntent)
    assert later[0].target == 8
