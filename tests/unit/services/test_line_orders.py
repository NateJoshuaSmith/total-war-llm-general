import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.models.decision import (
    GroupMoveIntent,
    HaltIntent,
    LineAdvanceIntent,
    LineAttackIntent,
    LineShiftIntent,
    LineWheelIntent,
    MoveIntent,
)
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.line_march import row_march_width
from tw_general.services.line_order import LineFront, group_slot_at, line_facing, line_width
from tw_general.services.line_orders import advance_pose, shift_pose, wheel_pose
from tw_general.services.overlay_display import describe_staff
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
    routing: bool = False,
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
        shattered=False,
        gone=gone,
        ammo=10,
        bearing=0.0,
    )


def _state(*units: Unit, tick: int = 4, reflexes: list[Reflex] | None = None) -> BattleState:
    return BattleState(tick=tick, units=list(units), reflexes=reflexes or [])


def _book(*indexes: int) -> AbilityBook:
    return AbilityBook(_TABLE, {index: _LINE for index in indexes})


def _row(*, enemy_z: float = 500.0, tick: int = 4) -> tuple[BattleState, AbilityBook]:
    ours = [
        _unit(2, 3, -70, 200),
        _unit(2, 5, 0, 200),
        _unit(2, 6, 70, 200),
    ]
    return _state(*ours, _unit(1, 4, 0, enemy_z), tick=tick), _book(3, 5, 6)


def _drop(tmp_path: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    folder = tmp_path / "commander"
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": request_id, "plan": "Line", "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def _report(tmp_path: Path) -> str:
    payload = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    return str(payload["report"])


def _decider(tmp_path: Path, book: AbilityBook) -> CommanderDecider:
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.prepare()
    return decider


def _groups(orders: list[object]) -> list[GroupMoveIntent]:
    return [order for order in orders if isinstance(order, GroupMoveIntent)]


def _form(tmp_path: Path, decider: CommanderDecider, state: BattleState) -> None:
    decider.decide(state, "ignored")
    _drop(tmp_path, state.tick, [{"action": "line", "z": 200}])
    decider.decide(state, "ignored")


def test_bad_line_order_values_are_refused() -> None:
    with pytest.raises(ValidationError, match="distance"):
        LineAdvanceIntent(distance=10)
    with pytest.raises(ValidationError, match="distance"):
        LineAdvanceIntent(distance=-10)
    with pytest.raises(ValidationError, match="dx"):
        LineShiftIntent(dx=0)
    with pytest.raises(ValidationError, match="dx"):
        LineShiftIntent(dx=240)
    with pytest.raises(ValidationError, match="angle"):
        LineWheelIntent(end="left", angle=90)
    with pytest.raises(ValidationError, match="target"):
        LineAttackIntent(target="centre")


def test_line_attack_accepts_a_report_id() -> None:
    assert LineAttackIntent(target="a1.1.4").target == 4


def test_advance_shift_and_wheel_keep_spacing_and_slot_order() -> None:
    front = LineFront()
    front.form(200, 0, 82, [3, 5, 6])
    front.angle = 0.0
    front.axis = 90.0
    advanced = advance_pose(front, 60)
    assert advanced[0] == pytest.approx(0.0)
    assert advanced[1] == pytest.approx(260.0)
    assert advanced[2] == pytest.approx(0.0)
    shifted = shift_pose(front, 80)
    assert shifted[0] == pytest.approx(80.0)
    assert shifted[1] == pytest.approx(200.0)
    wheeled = wheel_pose(front, "left", 30)
    assert wheeled[2] == pytest.approx(30.0)
    assert wheeled[3] == pytest.approx(120.0)
    front.set_pose(*wheeled)
    slots = [front.slot_of(unit) for unit in (3, 5, 6)]
    assert slots[0] is not None and slots[2] is not None
    assert slots[0][1] > slots[2][1]


def test_line_orders_need_a_formed_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line_advance", "distance": 60}])
    sent = decider.decide(state, "ignored")
    assert _groups(sent.orders) == []
    rejected = _result(tmp_path)["rejected"]
    assert isinstance(rejected, list)
    assert rejected[0]["reason"] == "form a line first"


def test_line_advance_sends_one_group_move(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    _form(tmp_path, decider, state)
    later = _state(*state.units, tick=5)
    _drop(tmp_path, 5, [{"action": "line_advance", "distance": 60}])
    sent = decider.decide(later, "ignored")
    groups = _groups(sent.orders)
    assert len(groups) == 1
    assert groups[0].units == [3, 5, 6]
    assert groups[0].z == pytest.approx(260.0)
    assert groups[0].width == row_march_width(82.0, 3)
    assert [order.unit for order in sent.orders if isinstance(order, MoveIntent)] == []
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    marked = next(item for item in accepted if isinstance(item, dict) and item.get("mark"))
    assert marked["mark"] == "line-advance"
    assert marked["distance"] == 60
    assert describe_staff(marked) == "The line advances 60 m"


def test_line_shift_and_wheel_move_the_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    _form(tmp_path, decider, state)
    _drop(tmp_path, 5, [{"action": "line_shift", "dx": 80}])
    shifted = decider.decide(_state(*state.units, tick=5), "ignored")
    group = _groups(shifted.orders)[0]
    assert group.x == pytest.approx(80.0)
    assert group.z == pytest.approx(200.0)
    _drop(tmp_path, 6, [{"action": "line_wheel", "end": "left", "angle": 30}])
    wheeled = decider.decide(_state(*state.units, tick=6), "ignored")
    turned = _groups(wheeled.orders)[0]
    assert turned.angle == pytest.approx(30.0)
    assert turned.units == [3, 5, 6]


def test_line_attack_stands_off_and_follows_a_moving_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    _form(tmp_path, decider, state)
    _drop(tmp_path, 5, [{"action": "line_attack", "target": "a1.1.4"}])
    sent = decider.decide(_state(*state.units, tick=5), "ignored")
    group = _groups(sent.orders)[0]
    assert group.z == pytest.approx(415.0)
    assert group.angle == pytest.approx(0.0)
    assert "attacking a1.1.4" in _report(tmp_path)
    moved = _state(
        _unit(2, 3, -70, 200),
        _unit(2, 5, 0, 200),
        _unit(2, 6, 70, 200),
        _unit(1, 4, 50, 500),
        tick=6,
    )
    _drop(tmp_path, 6, [])
    followed = decider.decide(moved, "ignored")
    chase = _groups(followed.orders)[0]
    assert chase.units == [3, 5, 6]
    gap = ((chase.x - 50.0) ** 2 + (chase.z - 500.0) ** 2) ** 0.5
    assert gap == pytest.approx(85.0, abs=0.5)


def test_squared_units_are_left_out_of_a_line_advance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    _form(tmp_path, decider, state)
    squared = _state(*state.units, tick=5, reflexes=[Reflex(unit=3, action=ReflexKind.square)])
    _drop(tmp_path, 5, [{"action": "line_advance", "distance": 60}])
    sent = decider.decide(squared, "ignored")
    group = _groups(sent.orders)[0]
    assert group.units == [5, 6]
    assert 3 not in group.units


def test_single_unit_orders_need_a_detach(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    _form(tmp_path, decider, state)
    _drop(tmp_path, 5, [{"action": "move", "unit": 5, "x": 10, "z": 20, "run": False}])
    sent = decider.decide(_state(*state.units, tick=5), "ignored")
    assert not any(isinstance(order, MoveIntent) and order.unit == 5 for order in sent.orders)
    rejected = _result(tmp_path)["rejected"]
    assert isinstance(rejected, list)
    assert rejected[0]["reason"] == "unit 5 is in the line: detach it first"
    _drop(
        tmp_path,
        6,
        [
            {"action": "detach", "unit": 5},
            {"action": "move", "unit": 5, "x": 10, "z": 20, "run": False},
        ],
    )
    freed = decider.decide(_state(*state.units, tick=6), "ignored")
    moved = next(
        order for order in freed.orders if isinstance(order, MoveIntent) and order.unit == 5
    )
    assert moved.x == 10
    assert _groups(freed.orders) == []
    assert "detached: 5" in _report(tmp_path)


def test_line_attack_accepts_guns_and_refuses_cavalry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours = [
        _unit(2, 3, -70, 200),
        _unit(2, 5, 0, 200),
        _unit(2, 6, 70, 200),
    ]
    guns = _state(*ours, _unit(1, 4, 0, 500, kind=UnitType.art))
    book = _book(3, 5, 6)
    decider = _decider(tmp_path, book)
    _form(tmp_path, decider, guns)
    _drop(tmp_path, 5, [{"action": "line_attack", "target": "a1.1.4"}])
    sent = decider.decide(_state(*guns.units, tick=5), "ignored")
    group = _groups(sent.orders)[0]
    assert group.z == pytest.approx(415.0)
    cavalry_dir = tmp_path / "cavalry"
    cavalry_dir.mkdir()
    cavalry = _state(*ours, _unit(1, 4, 0, 500, kind=UnitType.cav))
    horse = _decider(cavalry_dir, book)
    _form(cavalry_dir, horse, cavalry)
    _drop(cavalry_dir, 5, [{"action": "line_attack", "target": 4}])
    refused = horse.decide(_state(*cavalry.units, tick=5), "ignored")
    assert _groups(refused.orders) == []
    rejected = json.loads((cavalry_dir / "commander" / "result.json").read_text(encoding="utf-8"))[
        "rejected"
    ]
    assert isinstance(rejected, list)
    assert rejected[0]["reason"] == "target 4 is cavalry"


def test_line_attack_refuses_a_target_past_their_infantry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours = [
        _unit(2, 3, -70, 200),
        _unit(2, 5, 0, 200),
        _unit(2, 6, 70, 200),
    ]
    state = _state(
        *ours,
        _unit(1, 7, 0, 0),
        _unit(1, 6, -300, 0, kind=UnitType.art),
    )
    book = _book(3, 5, 6)
    decider = _decider(tmp_path, book)
    _form(tmp_path, decider, state)
    _drop(tmp_path, 5, [{"action": "line_attack", "target": "a1.1.6"}])
    sent = decider.decide(_state(*state.units, tick=5), "ignored")
    assert _groups(sent.orders) == []
    rejected = _result(tmp_path)["rejected"]
    assert isinstance(rejected, list)
    assert (
        rejected[0]["reason"]
        == "a1.1.6 is past their infantry: line_attack the nearest infantry (a1.1.7) first"
    )


def test_active_attack_and_regroup_share_the_attack_facing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours = [
        _unit(2, 3, -70, 200),
        _unit(2, 5, 0, 200),
        _unit(2, 6, 70, 200),
    ]
    infantry = _unit(1, 7, 0, 500)
    gun = _unit(1, 6, 250, 350, kind=UnitType.art)
    state = _state(*ours, infantry, gun)
    book = _book(3, 5, 6)
    decider = _decider(tmp_path, book)
    _form(tmp_path, decider, state)
    _drop(tmp_path, 5, [{"action": "line_attack", "target": "a1.1.6"}])
    attacked = decider.decide(_state(*state.units, tick=5), "ignored")
    attack = _groups(attacked.orders)[0]
    drifted = _state(
        _unit(2, 3, -70, 120),
        _unit(2, 5, 0, 120),
        _unit(2, 6, 70, 200),
        infantry,
        gun,
        tick=30,
    )
    _drop(tmp_path, 30, [])
    sent = decider.decide(drifted, "ignored")
    groups = _groups(sent.orders)
    assert len(groups) == 1
    assert groups[0].angle == pytest.approx(attack.angle)
    centroid = line_facing(0.0, 200.0, (125.0, 425.0))
    assert groups[0].angle != pytest.approx(centroid)


def test_line_attack_allows_a_gun_at_the_same_range_as_their_infantry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours = [
        _unit(2, 3, -70, 200),
        _unit(2, 5, 0, 200),
        _unit(2, 6, 70, 200),
    ]
    state = _state(
        *ours,
        _unit(1, 7, 0, 0),
        _unit(1, 6, 40, 20, kind=UnitType.art),
    )
    book = _book(3, 5, 6)
    decider = _decider(tmp_path, book)
    _form(tmp_path, decider, state)
    _drop(tmp_path, 5, [{"action": "line_attack", "target": "a1.1.6"}])
    sent = decider.decide(_state(*state.units, tick=5), "ignored")
    group = _groups(sent.orders)[0]
    assert group.units == [3, 5, 6]
    rejected = _result(tmp_path)["rejected"]
    assert rejected == []


def test_detach_alone_halts_the_unit_and_leaves_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    _form(tmp_path, decider, state)
    _drop(tmp_path, 5, [{"action": "detach", "unit": 5}])
    sent = decider.decide(_state(*state.units, tick=5), "ignored")
    halted = [order for order in sent.orders if isinstance(order, HaltIntent) and order.unit == 5]
    assert len(halted) == 1
    assert _groups(sent.orders) == []
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    marked = next(item for item in accepted if isinstance(item, dict) and item.get("mark"))
    assert marked["mark"] == "detach"
    assert marked["unit"] == 5


def test_rejoin_puts_the_unit_back_in_the_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    _form(tmp_path, decider, state)
    _drop(tmp_path, 5, [{"action": "detach", "unit": 5}])
    decider.decide(_state(*state.units, tick=5), "ignored")
    _drop(tmp_path, 6, [{"action": "rejoin", "unit": 5}])
    sent = decider.decide(_state(*state.units, tick=6), "ignored")
    assert _groups(sent.orders)[0].units == [3, 5, 6]
    assert "detached:" not in _report(tmp_path)


def test_line_report_says_formed_after_the_row_arrives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _row()
    start = _state(
        _unit(2, 3, -70, 0),
        _unit(2, 5, 0, 0),
        _unit(2, 6, 70, 0),
        _unit(1, 4, 0, 500),
    )
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    assert "line: marching" in _report(tmp_path)
    arrived = _state(
        _unit(2, 3, -line_width(82.0), 200),
        _unit(2, 5, 0, 200),
        _unit(2, 6, line_width(82.0), 200),
        _unit(1, 4, 0, 500),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    decider.decide(arrived, "ignored")
    assert "line: formed" in _report(tmp_path)


def _turned_row(
    facing: float,
    *,
    z: float = 200.0,
    enemy_ahead: float = 400.0,
) -> tuple[list[Unit], Unit]:
    radians = math.radians(facing)
    enemy = _unit(
        1,
        4,
        math.sin(radians) * enemy_ahead,
        z + math.cos(radians) * enemy_ahead,
    )
    width = row_march_width(82.0, 4)
    ours = []
    for slot, index in enumerate((3, 5, 6, 7)):
        x, slot_z = group_slot_at(0.0, z, facing, width, 4, slot)
        ours.append(_unit(2, index, x, slot_z))
    return ours, enemy


def test_a_north_facing_line_reports_formed_on_its_slots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start = _state(
        _unit(2, 3, -80, 0),
        _unit(2, 5, -20, 0),
        _unit(2, 6, 20, 0),
        _unit(2, 7, 80, 0),
        _unit(1, 4, 0, 500),
    )
    book = _book(3, 5, 6, 7)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    ours, enemy = _turned_row(0.0)
    arrived = _state(*ours, enemy, tick=5)
    _drop(tmp_path, 5, [])
    decider.decide(arrived, "ignored")
    assert "line: formed" in _report(tmp_path)


def test_an_angled_line_reports_formed_on_turned_slots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours, enemy = _turned_row(28.0)
    start = _state(
        _unit(2, 3, -80, 0),
        _unit(2, 5, -20, 0),
        _unit(2, 6, 20, 0),
        _unit(2, 7, 80, 0),
        enemy,
    )
    book = _book(3, 5, 6, 7)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    arrived = _state(*ours, enemy, tick=5)
    _drop(tmp_path, 5, [])
    decider.decide(arrived, "ignored")
    assert "line: formed" in _report(tmp_path)


def test_an_angled_line_is_not_formed_on_the_straight_slots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _ours, enemy = _turned_row(28.0)
    start = _state(
        _unit(2, 3, -80, 0),
        _unit(2, 5, -20, 0),
        _unit(2, 6, 20, 0),
        _unit(2, 7, 80, 0),
        enemy,
    )
    book = _book(3, 5, 6, 7)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    width = row_march_width(82.0, 4)
    straight = _state(
        _unit(2, 3, group_slot_at(0.0, 200.0, 0.0, width, 4, 0)[0], 200.0),
        _unit(2, 5, group_slot_at(0.0, 200.0, 0.0, width, 4, 1)[0], 200.0),
        _unit(2, 6, group_slot_at(0.0, 200.0, 0.0, width, 4, 2)[0], 200.0),
        _unit(2, 7, group_slot_at(0.0, 200.0, 0.0, width, 4, 3)[0], 200.0),
        enemy,
        tick=5,
    )
    _drop(tmp_path, 5, [])
    decider.decide(straight, "ignored")
    assert "line: marching" in _report(tmp_path)
    assert "line: formed" not in _report(tmp_path)
