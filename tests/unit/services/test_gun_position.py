import json
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import AbilityIntent, AttackIntent, MoveIntent, ToggleIntent
from tw_general.repositories.unit_abilities import UnitAbilitiesRepository, packaged_unit_abilities
from tw_general.services.cavalry_orders import cavalry_orders
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.flank_reserve import reserve_orders
from tw_general.services.gun_assault import gun_assault_orders
from tw_general.services.gun_position import (
    BEHIND_M,
    GUN_RANGE_M,
    GUN_WIDTH_M,
    RESEND_S,
    GunPositionTrack,
    gun_position_orders,
    gun_position_report,
    gun_range_m,
    guns_line,
)
from tw_general.services.line_order import LineFront
from tw_general.services.line_regroup import regroup_orders
from tw_general.services.order_validator import OrderValidator
from tw_general.services.report import build_report, distance
from tw_general.services.run_near_enemy import run_near_enemy
from tw_general.services.unit_abilities import AbilityBook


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


def _front(z: float = 200) -> LineFront:
    front = LineFront()
    front.form(z, 0, 70, [3])
    return front


def _battle(
    gun_at: tuple[float, float] = (0, 600),
    *,
    routing: bool = False,
    shattered: bool = False,
    gone: bool = False,
    extra: tuple[Unit, ...] = (),
    line_z: float = 200,
    enemy_at: tuple[float, float] = (0, 0),
) -> BattleState:
    gun = _unit(
        2,
        7,
        gun_at[0],
        gun_at[1],
        kind=UnitType.art,
        routing=routing,
        shattered=shattered,
        gone=gone,
    )
    infantry = _unit(2, 3, 0, line_z)
    enemy = _unit(1, 4, enemy_at[0], enemy_at[1])
    return _state(infantry, gun, enemy, *extra)


def _orders(
    *,
    gun_at: tuple[float, float] = (0, 600),
    memory: dict[int, GunPositionTrack] | None = None,
    now_s: float = 0.0,
    ordered: set[int] | None = None,
    displaced: set[int] | None = None,
    opened: set[int] | None = None,
    owned: set[int] | None = None,
    ranges: dict[str, float] | None = None,
    abilities: AbilityBook | None = None,
    extra: tuple[Unit, ...] = (),
    routing: bool = False,
    shattered: bool = False,
    gone: bool = False,
    front: LineFront | None = None,
    line_z: float = 200,
    enemy_at: tuple[float, float] = (0, 0),
) -> list:
    return gun_position_orders(
        _battle(
            gun_at,
            routing=routing,
            shattered=shattered,
            gone=gone,
            extra=extra,
            line_z=line_z,
            enemy_at=enemy_at,
        ),
        2,
        _front(line_z) if front is None else front,
        ordered=set() if ordered is None else ordered,
        displaced=set() if displaced is None else displaced,
        opened=set() if opened is None else opened,
        owned=owned,
        memory=memory,
        abilities=abilities,
        ranges=ranges,
        now_s=now_s,
    )


def test_a_gun_600_m_out_is_moved_to_range_minus_50_behind_the_line() -> None:
    orders = _orders()
    assert len(orders) == 1
    move = orders[0]
    assert isinstance(move, MoveIntent)
    assert move.unit == 7
    assert move.run is True
    assert move.x == pytest.approx(0)
    assert move.z == pytest.approx(GUN_RANGE_M - 50)
    assert distance(move.x, move.z, 0, 0) == pytest.approx(GUN_RANGE_M - 50)
    assert move.z >= 200 + BEHIND_M
    assert move.angle == pytest.approx(180)
    assert move.width == GUN_WIDTH_M


def test_a_gun_that_has_arrived_is_unlimbered_once() -> None:
    memory: dict[int, GunPositionTrack] = {}
    first = _orders(gun_at=(0, 300), memory=memory)
    assert [order.action for order in first] == ["ability", "fire_at_will"]
    assert isinstance(first[0], AbilityIntent)
    assert first[0].name == "unlimber"
    assert isinstance(first[1], ToggleIntent)
    assert first[1].on is True
    assert _orders(gun_at=(0, 300), memory=memory, now_s=10) == []
    state = _battle((0, 300))
    assert gun_position_report(state, 2, memory) == "a2.1.7 firing"


def test_a_gun_is_not_reordered_every_decision() -> None:
    memory: dict[int, GunPositionTrack] = {}
    first = _orders(memory=memory, now_s=0)
    assert len(first) == 1
    assert _orders(memory=memory, now_s=RESEND_S) == []
    again = _orders(memory=memory, now_s=RESEND_S + 1)
    assert len(again) == 1
    assert isinstance(again[0], MoveIntent)
    assert again[0].z == pytest.approx(GUN_RANGE_M - 50)


def test_a_gun_already_in_range_is_not_moved() -> None:
    orders = _orders(gun_at=(0, 200))
    assert not any(isinstance(order, MoveIntent) for order in orders)
    assert [order.action for order in orders] == ["ability", "fire_at_will"]


def test_the_generals_order_wins() -> None:
    assert _orders(ordered={7}) == []
    memory: dict[int, GunPositionTrack] = {}
    assert _orders(gun_at=(0, 200), memory=memory, opened={7}) == []
    assert _orders(gun_at=(0, 200), memory=memory) == []


def test_a_general_move_lets_the_gun_unlimber_again() -> None:
    memory: dict[int, GunPositionTrack] = {}
    _orders(gun_at=(0, 200), memory=memory)
    assert _orders(gun_at=(0, 200), memory=memory, ordered={7}, displaced={7}) == []
    again = _orders(gun_at=(0, 200), memory=memory)
    assert [order.action for order in again] == ["ability", "fire_at_will"]


def test_a_gun_is_not_moved_when_enemy_infantry_or_cavalry_is_within_100_m() -> None:
    # Routing, so this cavalry is not the range target. The formed enemy is 600 m off.
    close = _unit(1, 8, 0, 640, kind=UnitType.cav, routing=True)
    assert _orders(extra=(close,)) == []
    assert any(isinstance(order, MoveIntent) for order in _orders())


def test_a_gun_that_cannot_reach_range_unlimbers_80_m_behind_the_line() -> None:
    front = _front(0)
    enemy_at = (0, -500)
    moved = _orders(gun_at=(0, 400), front=front, line_z=0, enemy_at=enemy_at)
    assert len(moved) == 1
    assert isinstance(moved[0], MoveIntent)
    assert moved[0].x == pytest.approx(0)
    assert moved[0].z == pytest.approx(BEHIND_M)
    memory: dict[int, GunPositionTrack] = {}
    opened = _orders(
        gun_at=(0, BEHIND_M),
        front=front,
        line_z=0,
        enemy_at=enemy_at,
        memory=memory,
    )
    assert [order.action for order in opened] == ["ability", "fire_at_will"]
    assert (
        _orders(
            gun_at=(0, BEHIND_M),
            front=front,
            line_z=0,
            enemy_at=enemy_at,
            memory=memory,
        )
        == []
    )


def test_a_gun_uses_its_catalogue_range_when_the_type_has_one() -> None:
    book = AbilityBook({}, {7: "Art_Foot_Austrian_12_lber"})
    orders = _orders(
        gun_at=(0, 800),
        abilities=book,
        ranges={"Art_Foot_Austrian_12_lber": 500},
    )
    assert isinstance(orders[0], MoveIntent)
    assert orders[0].z == pytest.approx(450)
    assert gun_range_m("Art_Foot_Austrian_12_lber") == GUN_RANGE_M
    assert gun_range_m("Art_Foot_French_12_lber") == GUN_RANGE_M
    assert gun_range_m("Art_Horse_French_6_lber") == GUN_RANGE_M
    assert gun_range_m("Art_Foot_Austrian_12_lber", {"nope": 400}) == GUN_RANGE_M


def test_the_validator_accepts_unlimber_for_these_gun_types() -> None:
    table = UnitAbilitiesRepository(packaged_unit_abilities()).read()
    for name in (
        "Art_Foot_Austrian_12_lber",
        "Art_Foot_French_12_lber",
        "Art_Horse_French_6_lber",
    ):
        assert "unlimber" in table[name]
    book = AbilityBook(table, {7: "Art_Foot_Austrian_12_lber"})
    state = _battle((0, 200))
    orders = _orders(gun_at=(0, 200), abilities=book)
    checked = OrderValidator(abilities=book).validate(state, 2, orders)
    assert checked.rejected == ()
    assert [order.action for order in checked.accepted] == ["ability", "fire_at_will"]


def test_a_routing_shattered_gone_or_wing_gun_is_left_alone() -> None:
    assert _orders(routing=True) == []
    assert _orders(shattered=True) == []
    assert _orders(gone=True) == []
    assert _orders(owned=set()) == []


def test_the_guns_line_names_our_guns_and_keeps_the_assault() -> None:
    memory: dict[int, GunPositionTrack] = {}
    state = _battle()
    gun_position_orders(state, 2, _front(), memory=memory)
    position = gun_position_report(state, 2, memory)
    assert position == "a2.1.7 moving up"
    text = guns_line(position, "assault on a1.1.4")
    assert text == "a2.1.7 moving up; assault on a1.1.4"
    assert (
        "guns: a2.1.7 moving up; assault on a1.1.4" in build_report(state, guns=text).splitlines()
    )
    assert guns_line(None, None) is None
    assert guns_line(None, "assault on a1.1.4") == "assault on a1.1.4"


def test_other_automatic_steps_leave_our_guns_alone() -> None:
    gun = _unit(2, 7, 0, -40, kind=UnitType.art)
    infantry = [_unit(2, 3, -70, 0), _unit(2, 5, 0, 0), _unit(2, 6, 70, 0)]
    enemy = _unit(1, 3, 0, 200)
    state = _state(*infantry, gun, enemy)
    front = LineFront()
    front.form(0, 0, 70, [3, 5, 6])
    assert all(order.unit != 7 for order in regroup_orders(state, 2, front=front))
    front.reserve = 6
    assert all(order.unit != 7 for order in reserve_orders(state, 2, front))
    cav = _unit(2, 8, 40, -80, kind=UnitType.cav)
    with_cav = _state(*infantry, gun, cav, enemy)
    assert all(order.unit != 7 for order in cavalry_orders(with_cav, 2, front))
    routing = _unit(1, 4, 0, 200, routing=True)
    enemy_gun = _unit(1, 9, 0, 80, kind=UnitType.art)
    assault = _state(*infantry, gun, cav, routing, enemy_gun)
    attacks, holding = gun_assault_orders(assault, 2)
    assert all(order.unit != 7 for order in attacks)
    assert 7 not in holding
    walking = MoveIntent(unit=7, x=1, z=2, run=False, angle=0, width=GUN_WIDTH_M)
    near = _unit(1, 1, 0, 40)
    assert run_near_enemy(_state(gun, near), 2, [walking]) == [walking]


def _decider(tmp_path: Path) -> CommanderDecider:
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run")
    decider.prepare()
    decider._line_front.form(200, 0, 70, [3])
    return decider


def _drop(folder: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": request_id, "plan": "Bring up the guns", "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def test_commander_marks_gun_orders_and_reports_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state = _battle()
    decider = _decider(tmp_path)
    decider.decide(state, "ignored")
    _drop(tmp_path / "commander", 4, [])
    sent = decider.decide(state, "ignored")
    moves = [order for order in sent.orders if isinstance(order, MoveIntent)]
    assert len(moves) == 1
    assert moves[0].unit == 7
    assert moves[0].z == pytest.approx(GUN_RANGE_M - 50)
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    marked = [item for item in accepted if item.get("mark") == "guns"]
    assert [item["unit"] for item in marked] == [7]
    assert marked[0]["action"] == "move"
    assert _result(tmp_path)["rejected"] == []
    report = str(json.loads((tmp_path / "commander" / "request.json").read_text())["report"])
    assert "guns: a2.1.7 moving up" in report

    arrived = _battle((0, GUN_RANGE_M - 50))
    arrived = BattleState(tick=8, units=arrived.units)
    _drop(tmp_path / "commander", 8, [])
    opened = decider.decide(arrived, "ignored")
    assert not any(isinstance(order, MoveIntent) for order in opened.orders)
    assert any(
        isinstance(order, AbilityIntent) and order.name == "unlimber" for order in opened.orders
    )
    assert any(
        isinstance(order, ToggleIntent) and order.action == "fire_at_will" and order.on
        for order in opened.orders
    )
    opened_result = _result(tmp_path)["accepted"]
    assert isinstance(opened_result, list)
    assert {item["action"] for item in opened_result if item.get("mark") == "guns"} == {
        "ability",
        "fire_at_will",
    }
    firing = str(json.loads((tmp_path / "commander" / "request.json").read_text())["report"])
    assert "guns: a2.1.7 unlimbering" in firing

    _drop(tmp_path / "commander", 9, [])
    later = decider.decide(BattleState(tick=9, units=arrived.units), "ignored")
    assert later.orders == []
    assert not any(isinstance(order, AttackIntent) for order in later.orders)
    quiet = str(json.loads((tmp_path / "commander" / "request.json").read_text())["report"])
    assert "guns: a2.1.7 firing" in quiet
