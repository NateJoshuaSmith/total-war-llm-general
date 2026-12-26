import json
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.models.decision import GroupMoveIntent, MoveIntent, ReleaseIntent
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.line_march import row_march_width
from tw_general.services.line_order import line_facing, line_width
from tw_general.services.report import IDLE_AFTER_TICKS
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
        _unit(2, 3, -80, 0),
        _unit(2, 5, 0, 0),
        _unit(2, 6, 80, 0),
    ]
    return _state(*ours, _unit(1, 1, 0, enemy_z), tick=tick), _book(3, 5, 6)


def _drop(tmp_path: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    folder = tmp_path / "commander"
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": request_id, "plan": "Form", "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def _decider(tmp_path: Path, book: AbilityBook) -> CommanderDecider:
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.prepare()
    return decider


def _groups(orders: list[object]) -> list[GroupMoveIntent]:
    return [order for order in orders if isinstance(order, GroupMoveIntent)]


def _moves(orders: list[object]) -> list[MoveIntent]:
    return [order for order in orders if isinstance(order, MoveIntent)]


def _share_x(index: int, count: int = 3, spacing: float = 82.0) -> float:
    front = line_width(spacing)
    return (index - (count - 1) / 2) * front


def test_every_non_light_infantry_unit_joins_the_grouped_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours, _unused = _four_row()
    light = _unit(2, 4, -200, 10)
    light_type = "Inf_Light_Austrian_Grenzers"
    book = AbilityBook(
        {_LINE: ["square_formation"], light_type: ["light_infantry_behaviour"]},
        {3: _LINE, 4: light_type, 5: _LINE, 6: _LINE, 7: _LINE},
    )
    start = _state(*ours, light, _unit(1, 1, 0, 500))
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    sent = decider.decide(start, "ignored")
    groups = _groups(sent.orders)
    assert len(groups) == 1
    assert groups[0].units == [3, 5, 6, 7]
    assert groups[0].width == row_march_width(82.0, 4)
    assert 4 not in groups[0].units
    assert [order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6, 7}] == []
    report = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    assert "reserve:" not in str(report["report"])


def test_a_far_line_sends_one_group_march_and_no_row_walks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    sent = decider.decide(state, "ignored")
    groups = _groups(sent.orders)
    assert len(groups) == 1
    group = groups[0]
    assert group.units == [3, 5, 6]
    assert group.x == 0.0
    assert group.z == 200.0
    assert group.run is False
    assert group.angle == pytest.approx(line_facing(0.0, 200.0, (0.0, 500.0)))
    assert group.width == row_march_width(82.0, 3)
    assert group.width == 3 * line_width(82.0)
    assert [order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6}] == []
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert any(isinstance(item, dict) and item.get("mark") == "line-march" for item in accepted)
    assert not any(isinstance(item, dict) and item.get("mark") == "line-place" for item in accepted)
    assert not any(isinstance(order, ReleaseIntent) for order in sent.orders)
    report = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    assert "line: marching" in str(report["report"])


def test_one_far_unit_gets_a_single_move(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours = [
        _unit(2, 3, _share_x(0), 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 0),
    ]
    state = _state(*ours, _unit(1, 1, 0, 500))
    book = _book(3, 5, 6)
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    sent = decider.decide(state, "ignored")
    assert _groups(sent.orders) == []
    walks = [order for order in _moves(sent.orders) if order.unit == 6]
    assert len(walks) == 1
    assert walks[0].z == 200.0
    assert walks[0].x == _share_x(2)


def test_arrival_keeps_the_group_and_sends_no_single_row_walks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(state, "ignored")
    arrived = _state(
        _unit(2, 3, _share_x(0), 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
        _unit(1, 1, 0, 500),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    sent = decider.decide(arrived, "ignored")
    assert [order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6}] == []
    assert _groups(sent.orders) == []
    assert not any(isinstance(order, ReleaseIntent) for order in sent.orders)
    report = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    assert "line: formed" in str(report["report"])


def test_the_group_stays_held_after_ninety_seconds_and_when_an_enemy_is_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(state, "ignored")
    later = _state(*state.units, tick=34)
    _drop(tmp_path, 34, [])
    held = decider.decide(later, "ignored")
    assert [order.unit for order in _moves(held.orders) if order.unit in {3, 5, 6}] == []
    close = _state(
        _unit(2, 3, -80, 0),
        _unit(2, 5, 0, 0),
        _unit(2, 6, 80, 0),
        _unit(1, 1, 0, 180),
        tick=35,
    )
    _drop(tmp_path, 35, [])
    sent = decider.decide(close, "ignored")
    assert [order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6}] == []
    report = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    assert "line: marching" in str(report["report"])


def test_a_squared_unit_is_left_out_of_the_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    squared = state.model_copy(update={"reflexes": [Reflex(unit=3, action=ReflexKind.square)]})
    decider = _decider(tmp_path, book)
    decider.decide(squared, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    sent = decider.decide(squared, "ignored")
    groups = _groups(sent.orders)
    assert len(groups) == 1
    assert groups[0].units == [5, 6]
    assert 3 not in groups[0].units
    assert 3 not in [order.unit for order in _moves(sent.orders)]


def test_a_squared_unit_leaves_and_the_rest_stay_grouped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(state, "ignored")
    squared = _state(*state.units, tick=5, reflexes=[Reflex(unit=3, action=ReflexKind.square)])
    _drop(tmp_path, 5, [])
    sent = decider.decide(squared, "ignored")
    groups = _groups(sent.orders)
    assert len(groups) == 1
    assert groups[0].units == [5, 6]
    assert [order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6}] == []


def test_a_unit_out_of_square_rejoins_on_the_next_regroup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(state, "ignored")
    squared = _state(*state.units, tick=5, reflexes=[Reflex(unit=3, action=ReflexKind.square)])
    _drop(tmp_path, 5, [])
    decider.decide(squared, "ignored")
    unsquared = _state(
        *state.units,
        tick=30,
        reflexes=[Reflex(unit=3, action=ReflexKind.unsquare)],
    )
    _drop(tmp_path, 30, [])
    sent = decider.decide(unsquared, "ignored")
    groups = _groups(sent.orders)
    assert len(groups) == 1
    assert groups[0].units == [3, 5, 6]
    assert groups[0].width == row_march_width(82.0, 3)
    assert [order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6}] == []


def test_a_general_move_drops_a_grouped_unit_and_the_group_is_resent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(state, "ignored")
    later = _state(*state.units, tick=5)
    _drop(
        tmp_path,
        5,
        [
            {"action": "detach", "unit": 6},
            {"action": "move", "unit": 6, "x": 40, "z": 10, "run": False},
        ],
    )
    sent = decider.decide(later, "ignored")
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "flanking is off for now: the line fights as a group" in reasons
    assert not any(isinstance(order, MoveIntent) and order.unit == 6 for order in sent.orders)
    assert not any(isinstance(order, ReleaseIntent) for order in sent.orders)


def test_regroup_re_sends_the_group(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    formed = [
        _unit(2, 3, _share_x(0), 0),
        _unit(2, 5, _share_x(1), 0),
        _unit(2, 6, _share_x(2), 0),
        _unit(1, 1, 0, 500),
    ]
    book = _book(3, 5, 6)
    decider = _decider(tmp_path, book)
    start = _state(*formed)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 0}])
    decider.decide(start, "ignored")
    drifted = _state(
        _unit(2, 3, _share_x(0), -80),
        _unit(2, 5, _share_x(1), -80),
        _unit(2, 6, _share_x(2), 0),
        _unit(1, 1, 0, 500),
        tick=30,
    )
    _drop(tmp_path, 30, [])
    sent = decider.decide(drifted, "ignored")
    groups = _groups(sent.orders)
    assert len(groups) == 1
    assert groups[0].units == [3, 5, 6]
    assert groups[0].width == row_march_width(82.0, 3)
    assert [order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6}] == []


def test_advance_re_sends_the_group(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    formed = [
        _unit(2, 3, _share_x(0), 0),
        _unit(2, 5, _share_x(1), 0),
        _unit(2, 6, _share_x(2), 0),
        _unit(1, 1, 0, 600),
    ]
    book = _book(3, 5, 6)
    decider = CommanderDecider(
        tmp_path / "commander",
        tmp_path / "run",
        abilities=book,
        must_attack=True,
    )
    decider.prepare()
    start = _state(*formed)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 0}])
    first = decider.decide(start, "ignored")
    later = _state(*formed, tick=5)
    _drop(tmp_path, 5, [])
    sent = decider.decide(later, "ignored")
    groups = _groups(sent.orders)
    assert len(groups) == 1
    assert groups[0].units == [3, 5, 6]
    assert groups[0].z == 60.0
    assert [order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6}] == []
    assert not any(isinstance(order, ReleaseIntent) for order in [*first.orders, *sent.orders])


def test_the_march_never_releases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    first = decider.decide(state, "ignored")
    arrived = _state(
        _unit(2, 3, _share_x(0), 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
        _unit(1, 1, 0, 500),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    second = decider.decide(arrived, "ignored")
    assert not any(isinstance(order, ReleaseIntent) for order in [*first.orders, *second.orders])


def _four_row() -> tuple[list[Unit], AbilityBook]:
    ours = [
        _unit(2, 3, -105, 0, men=100),
        _unit(2, 5, -35, 0, men=120),
        _unit(2, 6, 35, 0, men=100),
        _unit(2, 7, 105, 0, men=90),
    ]
    return ours, _book(3, 5, 6, 7)


def _marks(tmp_path: Path) -> list[dict[str, object]]:
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    return [item for item in accepted if isinstance(item, dict)]


def test_grouped_units_do_not_join_a_fight_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours, book = _four_row()
    start = _state(*ours, _unit(1, 1, 0, 500))
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    formed = decider.decide(start, "ignored")
    assert _groups(formed.orders)[0].units == [3, 5, 6, 7]
    fight = _state(
        _unit(2, 3, -105, 0),
        _unit(2, 5, -35, 160, men=120),
        _unit(2, 6, 35, 0),
        _unit(2, 7, 105, 0),
        _unit(1, 1, 0, 200),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    sent = decider.decide(fight, "ignored")
    grouped = {3, 5, 6, 7}
    moved = [order for order in _moves(sent.orders) if order.unit in grouped]
    assert 5 not in {order.unit for order in moved}
    assert not any(
        item.get("mark") == "join" and item.get("unit") in grouped for item in _marks(tmp_path)
    )
    starts = {unit.index: unit for unit in fight.units if unit.alliance == 2}
    for order in moved:
        start = starts[order.unit]
        assert abs(order.x - start.x) <= 50.0


def test_a_line_unit_does_not_join_even_when_far_from_the_fight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours, book = _four_row()
    start = _state(*ours, _unit(1, 1, 0, 500))
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    fight = _state(
        _unit(2, 3, -105, 0),
        _unit(2, 5, -35, 160, men=120),
        _unit(2, 6, 35, 0),
        _unit(2, 7, 220, 0),
        _unit(1, 1, 0, 200),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    sent = decider.decide(fight, "ignored")
    assert not any(item.get("mark") == "join" for item in _marks(tmp_path))
    moved = [order for order in _moves(sent.orders) if order.unit in {3, 5, 6}]
    assert 5 not in {order.unit for order in moved}
    starts = {unit.index: unit for unit in fight.units if unit.alliance == 2}
    for order in moved:
        start = starts[order.unit]
        assert abs(order.x - start.x) <= 50.0


def test_grouped_units_are_not_auto_engaged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TWLLM_AUTO_ENGAGE", raising=False)
    ours, book = _four_row()
    far = _state(*ours, _unit(1, 1, 0, 500))
    decider = _decider(tmp_path, book)
    for tick in range(1, 5):
        decider.decide(_state(*far.units, tick=tick), "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(far, "ignored")
    close_units = [
        _unit(2, 3, -105, 0),
        _unit(2, 5, -35, 160, men=120),
        _unit(2, 6, 35, 0),
        _unit(2, 7, 105, 0),
        _unit(1, 1, 0, 140),
    ]
    for tick in range(5, IDLE_AFTER_TICKS + 6):
        decider.decide(_state(*close_units, tick=tick), "ignored")
    hold_tick = IDLE_AFTER_TICKS + 6
    _drop(tmp_path, hold_tick - 1, [])
    sent = decider.decide(_state(*close_units, tick=hold_tick), "ignored")
    grouped = {3, 5, 6, 7}
    moved = [order for order in _moves(sent.orders) if order.unit in grouped]
    assert 5 not in {order.unit for order in moved}
    assert not any(
        item.get("mark") == "auto-engage" and item.get("unit") in grouped
        for item in _marks(tmp_path)
    )
    starts = {unit.index: unit for unit in close_units if unit.alliance == 2}
    for order in moved:
        start = starts[order.unit]
        assert abs(order.x - start.x) <= 50.0


def test_light_infantry_outside_the_line_can_still_auto_engage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TWLLM_AUTO_ENGAGE", raising=False)
    ours, _unused = _four_row()
    light_type = "Inf_Light_Austrian_Grenzers"
    book = AbilityBook(
        {_LINE: ["square_formation"], light_type: ["light_infantry_behaviour"]},
        {3: _LINE, 4: light_type, 5: _LINE, 6: _LINE, 7: _LINE},
    )
    light = _unit(2, 4, 220, 0)
    far = _state(*ours, light, _unit(1, 1, 0, 500))
    decider = _decider(tmp_path, book)
    for tick in range(1, 5):
        decider.decide(_state(*far.units, tick=tick), "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(far, "ignored")
    close_units = [
        _unit(2, 3, -105, 200),
        _unit(2, 4, 70, 208),
        _unit(2, 5, -35, 200, men=120),
        _unit(2, 6, 35, 200),
        _unit(2, 7, 105, 200),
        _unit(1, 1, 70, 348),
    ]
    for tick in range(5, IDLE_AFTER_TICKS + 6):
        decider.decide(_state(*close_units, tick=tick), "ignored")
    hold_tick = IDLE_AFTER_TICKS + 6
    _drop(tmp_path, hold_tick - 1, [])
    sent = decider.decide(_state(*close_units, tick=hold_tick), "ignored")
    engaged = [order for order in _moves(sent.orders) if order.unit == 4]
    assert len(engaged) == 1
    assert any(
        item.get("mark") == "auto-engage" and item.get("unit") == 4 for item in _marks(tmp_path)
    )
    assert [order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6, 7}] == []
