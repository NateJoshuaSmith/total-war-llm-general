import json
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.models.decision import GroupMoveIntent, MoveIntent, ReleaseIntent
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.line_march import row_march_width
from tw_general.services.line_order import line_facing, line_width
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
    assert [order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6}] == []
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert any(isinstance(item, dict) and item.get("mark") == "line-march" for item in accepted)
    assert not any(isinstance(order, ReleaseIntent) for order in sent.orders)
    report = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    assert "line: marching" in str(report["report"])


def test_one_far_unit_gets_a_single_move(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours = [
        _unit(2, 3, -82, 200),
        _unit(2, 5, 0, 200),
        _unit(2, 6, 82, 0),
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
    assert walks[0].x == 82.0


def test_hand_off_on_arrival_gives_each_unit_its_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(state, "ignored")
    arrived = _state(
        _unit(2, 3, -82, 200),
        _unit(2, 5, 0, 200),
        _unit(2, 6, 82, 200),
        _unit(1, 1, 0, 500),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    sent = decider.decide(arrived, "ignored")
    placed = {order.unit: order for order in _moves(sent.orders) if order.unit in {3, 5, 6}}
    assert set(placed) == {3, 5, 6}
    assert placed[3].x == -82.0
    assert placed[5].x == 0.0
    assert placed[6].x == 82.0
    assert all(order.z == 200.0 and order.run is False for order in placed.values())
    shared = line_facing(0.0, 200.0, (0.0, 500.0))
    assert all(order.angle == pytest.approx(shared) for order in placed.values())
    assert all(order.width == line_width(82.0) for order in placed.values())
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    marked = [
        item for item in accepted if isinstance(item, dict) and item.get("mark") == "line-place"
    ]
    assert {item.get("unit") for item in marked} == {3, 5, 6}
    assert _groups(sent.orders) == []
    assert not any(isinstance(order, ReleaseIntent) for order in sent.orders)


def test_hand_off_after_ninety_seconds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(state, "ignored")
    later = _state(*state.units, tick=34)
    _drop(tmp_path, 34, [])
    sent = decider.decide(later, "ignored")
    placed = {order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6}}
    assert placed == {3, 5, 6}
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert all(
        item.get("mark") == "line-place"
        for item in accepted
        if isinstance(item, dict) and item.get("unit") in {3, 5, 6}
    )


def test_hand_off_when_an_enemy_is_within_180_m_but_not_at_181(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(state, "ignored")
    far = _state(
        _unit(2, 3, -80, 0),
        _unit(2, 5, 0, 0),
        _unit(2, 6, 80, 0),
        _unit(1, 1, 0, 181),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    held = decider.decide(far, "ignored")
    assert [order.unit for order in _moves(held.orders) if order.unit in {3, 5, 6}] == []
    close = _state(
        _unit(2, 3, -80, 0),
        _unit(2, 5, 0, 0),
        _unit(2, 6, 80, 0),
        _unit(1, 1, 0, 180),
        tick=6,
    )
    _drop(tmp_path, 6, [])
    sent = decider.decide(close, "ignored")
    placed = {order.unit for order in _moves(sent.orders) if order.unit in {3, 5, 6}}
    assert placed == {3, 5, 6}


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
    _drop(tmp_path, 5, [{"action": "move", "unit": 6, "x": 40, "z": 10, "run": False}])
    sent = decider.decide(later, "ignored")
    groups = _groups(sent.orders)
    assert len(groups) == 1
    assert groups[0].units == [3, 5]
    kept = next(order for order in _moves(sent.orders) if order.unit == 6)
    assert kept.x == 40
    assert kept.z == 10
    assert not any(isinstance(order, ReleaseIntent) for order in sent.orders)


def test_regroup_group_marches_only_past_sixty_metres(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    formed = [
        _unit(2, 3, -82, 0),
        _unit(2, 5, 0, 0),
        _unit(2, 6, 82, 0),
        _unit(1, 1, 0, 500),
    ]
    book = _book(3, 5, 6)
    decider = _decider(tmp_path, book)
    start = _state(*formed)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 0}])
    decider.decide(start, "ignored")
    short = _state(
        _unit(2, 3, -82, 40),
        _unit(2, 5, 0, 40),
        _unit(2, 6, 82, 0),
        _unit(1, 1, 0, 500),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    close = decider.decide(short, "ignored")
    assert _groups(close.orders) == []
    long = _state(
        _unit(2, 3, -82, -80),
        _unit(2, 5, 0, -80),
        _unit(2, 6, 82, 0),
        _unit(1, 1, 0, 500),
        tick=30,
    )
    _drop(tmp_path, 30, [])
    sent = decider.decide(long, "ignored")
    groups = _groups(sent.orders)
    assert len(groups) == 1
    assert set(groups[0].units) == {3, 5}


def test_advance_group_marches_only_past_sixty_metres(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    formed = [
        _unit(2, 3, -82, 0),
        _unit(2, 5, 0, 0),
        _unit(2, 6, 82, 0),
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
    decider.decide(start, "ignored")
    later = _state(*formed, tick=5)
    _drop(tmp_path, 5, [])
    sent = decider.decide(later, "ignored")
    assert _groups(sent.orders) == []
    stepped = [order for order in _moves(sent.orders) if order.unit in {3, 5, 6}]
    assert stepped
    assert all(order.z == 60.0 for order in stepped)


def test_the_march_and_hand_off_never_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _row()
    decider = _decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    first = decider.decide(state, "ignored")
    arrived = _state(
        _unit(2, 3, -82, 200),
        _unit(2, 5, 0, 200),
        _unit(2, 6, 82, 200),
        _unit(1, 1, 0, 500),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    second = decider.decide(arrived, "ignored")
    assert not any(isinstance(order, ReleaseIntent) for order in [*first.orders, *second.orders])
