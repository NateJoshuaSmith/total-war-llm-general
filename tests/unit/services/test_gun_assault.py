import json
from collections.abc import Collection
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import AttackIntent, HaltIntent
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.gun_assault import (
    RESEND_S,
    GunAssaultTrack,
    gun_assault_orders,
    guns_report,
)
from tw_general.services.report import build_change_report, build_report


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
        bearing=0.0,
    )


def _state(*units: Unit, tick: int = 4) -> BattleState:
    return BattleState(tick=tick, units=list(units))


def _gun(index: int = 7, x: float = 0, z: float = 80, *, gone: bool = False) -> Unit:
    return _unit(1, index, x, z, kind=UnitType.art, gone=gone)


def _field(*enemies: Unit, cavalry_at: tuple[float, float] = (40, 0)) -> BattleState:
    general = _unit(2, 1, 0, -100, kind=UnitType.cav)
    our_gun = _unit(2, 2, 0, -40, kind=UnitType.art)
    infantry = _unit(2, 3, 0, 0)
    reserve = _unit(2, 5, 20, 0)
    cavalry = _unit(2, 8, cavalry_at[0], cavalry_at[1], kind=UnitType.cav)
    routing_ours = _unit(2, 9, -40, 0, routing=True)
    return _state(general, our_gun, infantry, reserve, cavalry, routing_ours, *enemies)


def _orders(
    *enemies: Unit,
    ordered: Collection[int] = (),
    owned: Collection[int] | None = None,
    squared: Collection[int] = (),
) -> list[AttackIntent]:
    orders, _holding = gun_assault_orders(
        _field(*enemies),
        2,
        ordered=ordered,
        owned=owned,
        squared=squared,
    )
    return orders


def _targets(orders: list[AttackIntent]) -> dict[int, int]:
    return {order.unit: order.target for order in orders}


def test_one_enemy_line_infantry_still_fighting_sends_no_gun_orders() -> None:
    fighting = _unit(1, 4, 0, 200)
    orders, holding = gun_assault_orders(_field(fighting, _gun()), 2)
    assert orders == []
    assert holding == set()
    assert guns_report(_field(fighting, _gun()), 2) is None


def test_routing_enemy_infantry_sends_infantry_and_cavalry_at_the_nearest_gun() -> None:
    routing = _unit(1, 4, 0, 200, routing=True)
    near = _gun()
    far = _gun(6, 400, 0)
    orders = _orders(routing, near, far)
    assert _targets(orders) == {3: 7, 5: 7, 8: 7}
    assert all(order.run is True for order in orders)
    assert 1 not in _targets(orders)
    assert 2 not in _targets(orders)
    assert 9 not in _targets(orders)

    shattered = _unit(1, 4, 0, 200, shattered=True)
    assert _targets(_orders(shattered, near, far)) == {3: 7, 5: 7, 8: 7}

    split = _field(routing, near, far, cavalry_at=(400, 40))
    split_orders, _holding = gun_assault_orders(split, 2)
    assert _targets(split_orders)[3] == 7
    assert _targets(split_orders)[8] == 6


def test_the_general_never_joins_and_his_order_wins() -> None:
    routing = _unit(1, 4, 0, 200, routing=True)
    orders = _orders(routing, _gun(), ordered={3})
    assert _targets(orders) == {5: 7, 8: 7}
    wing = _orders(routing, _gun(), owned={8})
    assert _targets(wing) == {8: 7}


def test_a_squared_unit_is_skipped() -> None:
    routing = _unit(1, 4, 0, 200, routing=True)
    orders = _orders(routing, _gun(), squared={5})
    assert _targets(orders) == {3: 7, 8: 7}


def test_the_same_attack_is_not_resent_within_30s() -> None:
    routing = _unit(1, 4, 0, 200, routing=True)
    state = _field(routing, _gun())
    memory: dict[int, GunAssaultTrack] = {}
    first, holding = gun_assault_orders(state, 2, memory=memory, now_s=0.0)
    assert _targets(first) == {3: 7, 5: 7, 8: 7}
    assert holding == {3, 5, 8}
    second, still = gun_assault_orders(state, 2, memory=memory, now_s=RESEND_S)
    assert second == []
    assert still == {3, 5, 8}
    third, _held = gun_assault_orders(state, 2, memory=memory, now_s=RESEND_S + 1)
    assert _targets(third) == {3: 7, 5: 7, 8: 7}


def test_a_changed_gun_is_sent_again_within_30s() -> None:
    routing = _unit(1, 4, 0, 200, routing=True)
    memory: dict[int, GunAssaultTrack] = {}
    first, _holding = gun_assault_orders(_field(routing, _gun(), _gun(6, 400, 0)), 2, memory=memory)
    assert _targets(first)[3] == 7
    moved, _held = gun_assault_orders(
        _field(routing, _gun(gone=True), _gun(6, 400, 0)),
        2,
        memory=memory,
        now_s=10.0,
    )
    assert _targets(moved) == {3: 6, 5: 6, 8: 6}
    assert all(order.run is True for order in moved)


def test_the_guns_line_is_present_only_while_the_assault_is_on() -> None:
    fighting = _field(_unit(1, 4, 0, 200), _gun())
    assault = _field(_unit(1, 4, 0, 200, routing=True), _gun())
    assert guns_report(assault, 2) == "assault on a1.1.7"
    assert not any(line.startswith("guns:") for line in build_report(fighting).splitlines())
    full = build_report(assault, guns=guns_report(assault, 2))
    assert "guns: assault on a1.1.7" in full.splitlines()
    change = build_change_report(assault, fighting, guns=guns_report(assault, 2))
    assert "guns: assault on a1.1.7" in change.splitlines()
    two = _field(_unit(1, 4, 0, 200, routing=True), _gun(6, 400, 0), _gun())
    assert guns_report(two, 2) == "assault on a1.1.6, a1.1.7"


def _decider(tmp_path: Path) -> CommanderDecider:
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run")
    decider.prepare()
    return decider


def _drop(tmp_path: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    folder = tmp_path / "commander"
    payload = {"request_id": request_id, "plan": "Take the guns", "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def _request(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))


def test_commander_marks_gun_assault_and_leaves_those_units_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    routing = _unit(1, 4, 0, 200, routing=True)
    state = _field(routing, _gun())
    decider = _decider(tmp_path)
    decider.decide(state, "ignored")
    assert "guns: assault on a1.1.7" in str(_request(tmp_path)["report"])
    _drop(tmp_path, 4, [])
    sent = decider.decide(state, "ignored")
    attacks = [order for order in sent.orders if isinstance(order, AttackIntent)]
    assert _targets(attacks) == {3: 7, 5: 7, 8: 7}
    assert all(order.run is True for order in attacks)
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert {item["unit"] for item in accepted if item.get("mark") == "gun-assault"} == {3, 5, 8}
    assert _request(tmp_path)["last_result"]["accepted"] == accepted

    _drop(tmp_path, 4, [])
    later = decider.decide(_state(*state.units, tick=6), "ignored")
    assert later.orders == []

    held = _decider(tmp_path / "held")
    held.decide(state, "ignored")
    folder = tmp_path / "held" / "commander"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "decision.json").write_text(
        json.dumps(
            {
                "request_id": 4,
                "plan": "Hold the centre",
                "orders": [{"action": "halt", "unit": 3}],
            }
        ),
        encoding="utf-8",
    )
    overridden = held.decide(state, "ignored")
    assert any(isinstance(order, HaltIntent) and order.unit == 3 for order in overridden.orders)
    halted = [order for order in overridden.orders if isinstance(order, AttackIntent)]
    assert all(order.unit != 3 for order in halted)
    assert _targets(halted) == {5: 7, 8: 7}
