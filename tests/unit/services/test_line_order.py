import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.models.decision import (
    AbilityIntent,
    GroupMoveIntent,
    LineIntent,
    MoveIntent,
    ToggleIntent,
)
from tw_general.repositories.commander_files import CommanderFiles
from tw_general.repositories.playbook import PlaybookRepository
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.commander_menu import menu_text
from tw_general.services.commander_tool import EXIT_BAD_DECISION, EXIT_OK, CommanderTool
from tw_general.services.line_order import (
    LineFront,
    light_mode_orders,
    line_facing,
    line_moves,
    line_width,
    skirmish_on_orders,
    slot_units,
)
from tw_general.services.skirmish_withdraw import withdraw_gap_x, withdraw_orders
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


def _state(*units: Unit) -> BattleState:
    return BattleState(tick=4, units=list(units))


def _book(types: dict[int, str], table: dict[str, list[str]]) -> AbilityBook:
    return AbilityBook(table, types)


_LINE = "Inf_Line_Austrian_German_Fusiliers"
_LIGHT = "Inf_Light_Austrian_Grenzers"
_MILITIA = "Inf_Militia_Austrian_Landwehr"
_TABLE = {
    _LINE: ["square_formation"],
    _LIGHT: ["light_infantry_behaviour"],
    _MILITIA: [],
}


def _five() -> tuple[BattleState, AbilityBook]:
    ours = [
        _unit(2, 3, -40, 0, men=120),
        _unit(2, 4, -20, 10, men=80),
        _unit(2, 5, 0, 0, men=100),
        _unit(2, 6, 20, 5, men=90),
        _unit(2, 7, 40, 0, men=70),
    ]
    enemy = _unit(1, 1, 0, 400)
    types = {3: _LINE, 4: _LIGHT, 5: _LINE, 6: _LINE, 7: _MILITIA}
    return _state(*ours, enemy), _book(types, _TABLE)


def test_five_units_take_even_slots_on_the_row() -> None:
    state, book = _five()
    moves = line_moves(state, 2, LineIntent(z=200), book)
    row = [move for move in moves if move.unit != 4]
    assert [move.unit for move in row] == [3, 5, 6, 7]
    assert [move.x for move in row] == [-105.0, -35.0, 35.0, 105.0]
    assert all(move.z == 200 for move in row)
    assert all(move.run is False for move in moves)
    assert all(move.width == 70 for move in row)
    shared = line_facing(0.0, 200.0, (0.0, 400.0))
    assert all(move.angle == pytest.approx(shared) for move in row)


def test_three_slots_164_m_wide_share_one_facing() -> None:
    ours = [
        _unit(2, 3, -82, 0, men=120),
        _unit(2, 5, 0, 0, men=100),
        _unit(2, 6, 82, 0, men=90),
    ]
    enemy = (40.0, 400.0)
    state = _state(*ours, _unit(1, 1, enemy[0], enemy[1]))
    book = _book({3: _LINE, 5: _LINE, 6: _LINE}, _TABLE)
    moves = [move for move in line_moves(state, 2, LineIntent(z=200), book) if move.z == 200]
    assert [move.x for move in moves] == [-70.0, 0.0, 70.0]
    assert moves[-1].x - moves[0].x == 140.0
    shared = line_facing(0.0, 200.0, enemy)
    assert {move.angle for move in moves} == {shared}
    left_own = math.degrees(math.atan2(enemy[0] - (-70.0), enemy[1] - 200.0))
    if left_own < 0:
        left_own += 360
    assert moves[0].angle != pytest.approx(left_own)


def test_row_facing_is_straight_ahead_when_no_enemy_is_known() -> None:
    ours = [
        _unit(2, 3, -82, 360, men=120),
        _unit(2, 5, 0, 360, men=100),
        _unit(2, 6, 82, 360, men=90),
    ]
    book = _book({3: _LINE, 5: _LINE, 6: _LINE}, _TABLE)
    north = [move for move in line_moves(_state(*ours), 2, LineIntent(z=200), book)]
    south_units = [
        _unit(2, 3, -82, -360, men=120),
        _unit(2, 5, 0, -360, men=100),
        _unit(2, 6, 82, -360, men=90),
    ]
    south = [move for move in line_moves(_state(*south_units), 2, LineIntent(z=-200), book)]
    assert north
    assert south
    assert all(move.angle == 180.0 for move in north)
    assert all(move.angle == 0.0 for move in south)


def test_slots_follow_current_left_to_right_order() -> None:
    state, _unused = _five()
    ordered = slot_units([unit for unit in state.units if unit.alliance == 2 and unit.index != 4])
    assert [unit.index for unit in ordered] == [3, 5, 6, 7]


def test_ties_keep_the_lower_unit_index() -> None:
    units = [
        _unit(2, 5, 0, 0, men=100),
        _unit(2, 3, 0, 0, men=100),
        _unit(2, 4, 0, 0, men=80),
    ]
    ordered = slot_units(units)
    assert [unit.index for unit in ordered] == [3, 4, 5]


def test_a_line_keeps_units_on_the_side_where_they_stand() -> None:
    units = [
        _unit(2, 1, -30, 0, men=120),
        _unit(2, 2, -10, 0, men=80),
        _unit(2, 3, 10, 0, men=90),
        _unit(2, 4, 30, 0, men=110),
    ]
    ordered = slot_units(units)
    assert [unit.index for unit in ordered] == [1, 2, 3, 4]


def test_swapped_ends_take_the_side_where_they_stand() -> None:
    units = [
        _unit(2, 4, -30, 0, men=110),
        _unit(2, 2, -10, 0, men=80),
        _unit(2, 3, 10, 0, men=90),
        _unit(2, 1, 30, 0, men=120),
    ]
    ordered = slot_units(units)
    assert [unit.index for unit in ordered] == [4, 2, 3, 1]


def test_a_militia_on_the_far_right_takes_the_right_end() -> None:
    units = [
        _unit(2, 3, -120, 0, men=100),
        _unit(2, 5, 0, 0, men=90),
        _unit(2, 6, 120, 0, men=110),
        _unit(2, 7, 240, 0, men=80),
    ]
    ordered = slot_units(units)
    assert [unit.index for unit in ordered] == [3, 5, 6, 7]


def test_a_stronger_middle_unit_does_not_take_an_end() -> None:
    units = [
        _unit(2, 3, -120, 0, men=80),
        _unit(2, 5, 0, 0, men=140),
        _unit(2, 7, 240, 0, men=90),
    ]
    ordered = slot_units(units)
    assert [unit.index for unit in ordered] == [3, 5, 7]


def test_the_review_start_keeps_three_left_seven_right_and_the_middle_in_order() -> None:
    ours = [
        _unit(2, 3, -120, 0, men=100),
        _unit(2, 4, -240, 10, men=80),
        _unit(2, 5, 0, 0, men=110),
        _unit(2, 6, 120, 0, men=90),
        _unit(2, 7, 240, 0, men=80),
    ]
    book = _book({3: _LINE, 4: _LIGHT, 5: _LINE, 6: _LINE, 7: _MILITIA}, _TABLE)
    state = _state(*ours, _unit(1, 1, 0, 400))
    front = LineFront()
    front.remember_line(state, 2, LineIntent(z=200), book)
    assert front.slots == [3, 5, 6, 7]
    moves = [move for move in line_moves(state, 2, LineIntent(z=200), book) if move.z == 200]
    by_unit = {move.unit: move.x for move in moves}
    assert by_unit[3] == -105.0
    assert by_unit[5] == -35.0
    assert by_unit[6] == 35.0
    assert by_unit[7] == 105.0
    assert 4 not in by_unit


def test_middle_units_keep_their_current_order_not_men() -> None:
    units = [
        _unit(2, 1, -30, 0, men=120),
        _unit(2, 3, -10, 0, men=80),
        _unit(2, 2, 10, 0, men=110),
        _unit(2, 4, 30, 0, men=100),
    ]
    ordered = slot_units(units)
    assert [unit.index for unit in ordered] == [1, 3, 2, 4]


def test_the_line_template_uses_the_same_slot_rules() -> None:
    ours = [
        _unit(2, 1, -30, 0, men=120),
        _unit(2, 2, -10, 0, men=80),
        _unit(2, 3, 10, 0, men=90),
        _unit(2, 4, 30, 0, men=110),
        _unit(2, 5, 0, -20, men=200),
    ]
    book = _book(
        {1: _LINE, 2: _MILITIA, 3: _MILITIA, 4: _LINE, 5: _MILITIA},
        _TABLE,
    )
    front = LineFront()
    front.remember_line(_state(*ours, _unit(1, 1, 0, 400)), 2, LineIntent(z=200), book)
    assert front.slots == [1, 2, 5, 3, 4]


def test_line_skips_a_squared_unit() -> None:
    state, book = _five()
    moves = line_moves(state, 2, LineIntent(z=200), book, squared={3})
    assert [move.unit for move in moves] == [5, 6, 7, 4]


def test_line_skips_a_unit_already_in_its_slot() -> None:
    state, book = _five()
    placed = []
    for unit in state.units:
        if unit.alliance == 2 and unit.index == 3:
            placed.append(unit.model_copy(update={"x": -105.0, "z": 200.0}))
        else:
            placed.append(unit)
    moves = line_moves(_state(*placed), 2, LineIntent(z=200), book)
    assert 3 not in [move.unit for move in moves]
    assert {4, 5, 6, 7} <= {move.unit for move in moves}


def test_line_still_moves_a_unit_just_outside_its_slot() -> None:
    state, book = _five()
    placed = []
    for unit in state.units:
        if unit.alliance == 2 and unit.index == 3:
            placed.append(unit.model_copy(update={"x": -105.0, "z": 184.0}))
        else:
            placed.append(unit)
    moves = line_moves(_state(*placed), 2, LineIntent(z=200), book)
    assert 3 in [move.unit for move in moves]


def test_routing_and_gone_units_are_skipped() -> None:
    state = _state(
        _unit(2, 3, 0, 0, men=100),
        _unit(2, 4, 10, 0, men=90, routing=True),
        _unit(2, 5, 20, 0, gone=True),
        _unit(2, 6, 30, 0, kind=UnitType.cav),
        _unit(2, 7, 40, 0, kind=UnitType.art),
        _unit(1, 1, 0, 300),
    )
    moves = line_moves(state, 2, LineIntent(z=150))
    assert [move.unit for move in moves] == [3]


def test_the_menu_lists_line_for_the_general() -> None:
    general = menu_text()
    wing = menu_text(for_general=False)
    assert "\nline\n" in general
    assert '{"action": "line", "z": 200}' in general
    assert "50 to 140 m" in general
    assert "\nline\n" not in wing


@pytest.mark.parametrize("spacing", [49, 141, 200])
def test_a_bad_spacing_is_rejected_with_a_plain_reason(spacing: float) -> None:
    with pytest.raises(ValidationError, match="spacing .* is outside 50 to 140 m"):
        LineIntent(z=200, spacing=spacing)


@pytest.mark.parametrize("spacing", [50, 82, 140])
def test_a_spacing_in_range_is_accepted(spacing: float) -> None:
    assert LineIntent(z=200, spacing=spacing).spacing == spacing


def test_line_width_leaves_a_gap_and_stays_between_30_and_90() -> None:
    assert line_width(82) == 70
    assert line_width(40) == 30
    assert line_width(200) == 90


def test_row_width_follows_spacing_minus_the_gap() -> None:
    state, book = _five()
    tight = [
        move for move in line_moves(state, 2, LineIntent(z=200, spacing=50), book) if move.z == 200
    ]
    wide = [
        move for move in line_moves(state, 2, LineIntent(z=200, spacing=140), book) if move.z == 200
    ]
    assert tight
    assert wide
    assert all(move.width == 38 for move in tight)
    assert all(move.width == 90 for move in wide)


def test_a_bad_z_is_rejected_with_a_plain_reason() -> None:
    with pytest.raises(ValidationError, match="finite"):
        LineIntent(z=float("nan"))


def _drop(tmp_path: Path, orders: list[dict[str, object]]) -> None:
    folder = tmp_path / "commander"
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": 4, "plan": "Form the line", "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def test_the_model_order_for_a_unit_overrides_its_line_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _five()
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.decide(state, "ignored")
    _drop(
        tmp_path,
        [
            {"action": "line", "z": 200},
            {"action": "move", "unit": 4, "x": 10, "z": 20, "run": False},
        ],
    )
    sent = decider.decide(state, "ignored")
    moved = [order for order in sent.orders if isinstance(order, MoveIntent)]
    by_unit = {order.unit: order for order in moved}
    assert by_unit[4].x == 10
    assert by_unit[4].z == 20
    assert [order.unit for order in moved].count(4) == 1
    groups = [order for order in sent.orders if isinstance(order, GroupMoveIntent)]
    assert len(groups) == 1
    assert 4 not in groups[0].units
    assert {3, 5, 6, 7} <= set(groups[0].units) | set(by_unit)
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    marked = [
        item for item in accepted if isinstance(item, dict) and item.get("mark") == "line-march"
    ]
    assert marked


def _square_battle(cavalry_x: float | None) -> BattleState:
    ours = _unit(2, 5, 0, 0)
    units = [ours]
    if cavalry_x is not None:
        units.append(_unit(1, 2, cavalry_x, 0, kind=UnitType.cav))
    else:
        units.append(_unit(1, 1, 0, 400))
    return BattleState(
        tick=4,
        units=units,
        reflexes=[Reflex(unit=5, action=ReflexKind.square)],
    )


def test_a_model_move_on_a_squared_unit_is_rejected_when_cavalry_is_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state = _square_battle(300)
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run")
    decider.decide(state, "ignored")
    _drop(tmp_path, [{"action": "move", "unit": 5, "x": 10, "z": 20, "run": False}])
    sent = decider.decide(state, "ignored")
    assert sent.orders == []
    rejected = _result(tmp_path)["rejected"]
    assert isinstance(rejected, list)
    assert rejected[0]["reason"] == "unit 5 is in square with enemy cavalry 300 m away"


def test_a_model_move_on_a_squared_unit_passes_when_cavalry_is_far(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state = _square_battle(400)
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run")
    decider.decide(state, "ignored")
    _drop(tmp_path, [{"action": "move", "unit": 5, "x": 10, "z": 20, "run": False}])
    sent = decider.decide(state, "ignored")
    moved = [order for order in sent.orders if isinstance(order, MoveIntent)]
    assert [order.unit for order in moved] == [5]


def test_a_model_move_on_a_squared_unit_passes_when_no_cavalry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state = _square_battle(None)
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run")
    decider.decide(state, "ignored")
    _drop(tmp_path, [{"action": "move", "unit": 5, "x": 10, "z": 20, "run": False}])
    sent = decider.decide(state, "ignored")
    moved = [order for order in sent.orders if isinstance(order, MoveIntent)]
    assert [order.unit for order in moved] == [5]


def test_a_squared_unit_is_left_out_of_a_line_with_no_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _five()
    squared = BattleState(
        tick=4,
        units=state.units,
        reflexes=[Reflex(unit=3, action=ReflexKind.square)],
    )
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.decide(squared, "ignored")
    _drop(tmp_path, [{"action": "line", "z": 200}])
    sent = decider.decide(squared, "ignored")
    moved = [order.unit for order in sent.orders if isinstance(order, MoveIntent)]
    groups = [order for order in sent.orders if isinstance(order, GroupMoveIntent)]
    grouped = {unit for group in groups for unit in group.units}
    assert 3 not in moved
    assert 3 not in grouped
    assert 4 in moved
    assert {5, 6, 7} <= grouped | set(moved)
    rejected = _result(tmp_path)["rejected"]
    assert rejected == []


def test_send_accepts_a_line_order(tmp_path: Path) -> None:
    folder = tmp_path / "commander"
    folder.mkdir()
    book = tmp_path / "playbook.md"
    book.write_text("keep the line\n", encoding="utf-8")
    tool = CommanderTool(CommanderFiles(folder), PlaybookRepository(book))
    (folder / "last_seen").write_text("4\n", encoding="utf-8")
    code, text = tool.send(json.dumps({"plan": "form", "orders": [{"action": "line", "z": 200}]}))
    assert code == EXIT_OK
    assert "sent: 1 orders" in text
    saved = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
    assert saved["orders"] == [{"action": "line", "z": 200, "x_center": 0.0, "spacing": 82.0}]


def test_send_rejects_a_bad_spacing(tmp_path: Path) -> None:
    folder = tmp_path / "commander"
    folder.mkdir()
    book = tmp_path / "playbook.md"
    book.write_text("keep the line\n", encoding="utf-8")
    tool = CommanderTool(CommanderFiles(folder), PlaybookRepository(book))
    (folder / "last_seen").write_text("4\n", encoding="utf-8")
    code, text = tool.send(
        json.dumps({"plan": "form", "orders": [{"action": "line", "z": 200, "spacing": 49}]})
    )
    assert code == EXIT_BAD_DECISION
    assert "spacing 49 is outside 50 to 140 m" in text
    assert not (folder / "decision.json").exists()


def test_light_infantry_skirmish_ahead_of_the_line() -> None:
    state, book = _five()
    moves = line_moves(state, 2, LineIntent(z=200), book)
    light = next(move for move in moves if move.unit == 4)
    front = _formed_front(state, book)
    assert light.x == withdraw_gap_x(front, -20.0)
    assert light.x == 0.0
    assert light.z == 208.0
    assert light.run is False
    assert light.width == 80
    angle = math.degrees(math.atan2(0 - 0.0, 400 - 208.0))
    assert light.angle == pytest.approx(angle)
    assert 4 not in {move.unit for move in moves if move.z == 200}
    for slot_unit in front.slots:
        slot = front.slot_of(slot_unit)
        assert slot is not None
        assert abs(light.x - slot[0]) >= 30.0


def test_a_skirmish_spot_sits_in_a_gap_not_on_a_slot() -> None:
    ours = [
        _unit(2, 3, -120, 0, men=120),
        _unit(2, 4, -240, 10, men=80),
        _unit(2, 5, 0, 0, men=100),
        _unit(2, 6, 120, 5, men=90),
        _unit(2, 7, 240, 0, men=70),
    ]
    state = _state(*ours, _unit(1, 1, 0, 400))
    book = _book({3: _LINE, 4: _LIGHT, 5: _LINE, 6: _LINE, 7: _MILITIA}, _TABLE)
    moves = line_moves(state, 2, LineIntent(z=200), book)
    light = next(move for move in moves if move.unit == 4)
    front = _formed_front(state, book)
    assert [move.unit for move in moves if move.z == 200] == [3, 5, 6, 7]
    assert light.x == withdraw_gap_x(front, -240.0)
    assert light.x == -70.0
    assert light.x != 0.0
    for slot_unit in front.slots:
        slot = front.slot_of(slot_unit)
        assert slot is not None
        assert abs(light.x - slot[0]) >= 30.0


def test_two_skirmishers_stand_in_the_gaps() -> None:
    ours = [
        _unit(2, 3, -80, 0, men=120),
        _unit(2, 4, -20, 10, men=80),
        _unit(2, 5, 0, 0, men=100),
        _unit(2, 6, 80, 0, men=90),
        _unit(2, 8, 40, 0, men=70),
    ]
    state = _state(*ours, _unit(1, 1, 0, 400))
    book = _book({3: _LINE, 4: _LIGHT, 5: _LINE, 6: _LINE, 8: _LIGHT}, _TABLE)
    moves = [move for move in line_moves(state, 2, LineIntent(z=200), book) if move.unit in {4, 8}]
    assert [move.unit for move in moves] == [4, 8]
    assert [move.x for move in moves] == [-35.0, 35.0]
    assert all(move.z == 208 for move in moves)
    assert all(move.width == 80 for move in moves)
    left = math.degrees(math.atan2(0 - (-35.0), 400 - 208.0))
    right = math.degrees(math.atan2(0 - 35.0, 400 - 208.0))
    if right < 0:
        right += 360
    assert moves[0].angle == pytest.approx(left)
    assert moves[1].angle == pytest.approx(right)
    assert moves[0].angle != moves[1].angle
    front = _formed_front(state, book)
    for move in moves:
        for slot_unit in front.slots:
            slot = front.slot_of(slot_unit)
            assert slot is not None
            assert abs(move.x - slot[0]) >= 30.0


def test_one_row_unit_puts_the_skirmisher_beside_it() -> None:
    ours = [
        _unit(2, 3, 0, 0, men=100),
        _unit(2, 4, 10, 10, men=80),
    ]
    book = _book({3: _LINE, 4: _LIGHT}, _TABLE)
    state = _state(*ours, _unit(1, 1, 0, 400))
    light = next(move for move in line_moves(state, 2, LineIntent(z=200), book) if move.unit == 4)
    front = _formed_front(state, book)
    assert light.x == withdraw_gap_x(front, 10.0)
    assert light.x == 41.0
    slot = front.slot_of(3)
    assert slot is not None
    assert abs(light.x - slot[0]) >= 30.0


def test_skirmishers_stand_ahead_when_the_enemy_is_south() -> None:
    state, book = _five()
    flipped = _state(
        *[unit for unit in state.units if unit.alliance == 2],
        _unit(1, 1, 0, -400),
    )
    light = next(
        move for move in line_moves(flipped, 2, LineIntent(z=-200), book) if move.unit == 4
    )
    assert light.x == 0.0
    assert light.z == -208.0


def test_no_light_infantry_keeps_the_old_row() -> None:
    ours = [
        _unit(2, 3, -40, 0, men=120),
        _unit(2, 5, 0, 0, men=100),
        _unit(2, 6, 20, 5, men=90),
        _unit(2, 7, 40, 0, men=70),
    ]
    state = _state(*ours, _unit(1, 1, 0, 400))
    book = _book({3: _LINE, 5: _LINE, 6: _LINE, 7: _MILITIA}, _TABLE)
    moves = line_moves(state, 2, LineIntent(z=200), book)
    assert [move.unit for move in moves] == [3, 5, 6, 7]
    assert [move.x for move in moves] == [-105.0, -35.0, 35.0, 105.0]
    assert all(move.z == 200 for move in moves)
    assert skirmish_on_orders(state, 2, book) == []
    assert light_mode_orders(state, 2, book) == []


def test_militia_keeps_the_slot_on_the_side_where_it_stands() -> None:
    state, book = _five()
    moves = line_moves(state, 2, LineIntent(z=200), book)
    row = [move.unit for move in moves if move.z == 200]
    assert row == [3, 5, 6, 7]
    assert 4 not in row


def test_the_first_decision_turns_skirmish_on_for_light_infantry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _five()
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.decide(state, "ignored")
    _drop(tmp_path, [])
    sent = decider.decide(state, "ignored")
    skirmish = [
        order
        for order in sent.orders
        if isinstance(order, ToggleIntent) and order.action == "skirmish"
    ]
    assert [(order.unit, order.on) for order in skirmish] == [(4, True)]
    light = [
        order
        for order in sent.orders
        if isinstance(order, AbilityIntent) and order.name == "light_infantry_behaviour"
    ]
    assert [order.unit for order in light] == [4]
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    marked = [
        item for item in accepted if isinstance(item, dict) and item.get("mark") == "skirmish-start"
    ]
    assert [(item.get("unit"), item.get("on")) for item in marked] == [(4, True)]
    light_marked = [
        item for item in accepted if isinstance(item, dict) and item.get("mark") == "light-start"
    ]
    assert [(item.get("unit"), item.get("name")) for item in light_marked] == [
        (4, "light_infantry_behaviour")
    ]
    _drop(tmp_path, [])
    again = decider.decide(state, "ignored")
    assert [
        order
        for order in again.orders
        if isinstance(order, ToggleIntent) and order.action == "skirmish"
    ] == []
    assert [
        order
        for order in again.orders
        if isinstance(order, AbilityIntent) and order.name == "light_infantry_behaviour"
    ] == []


def test_the_first_decision_adds_nothing_without_light_infantry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours = [
        _unit(2, 3, -165, 0, men=120),
        _unit(2, 5, 165, 0, men=100),
        _unit(2, 6, 55, 0, men=90),
        _unit(2, 7, -55, 0, men=70),
    ]
    state = _state(*ours, _unit(1, 1, 0, 400))
    book = _book({3: _LINE, 5: _LINE, 6: _LINE, 7: _MILITIA}, _TABLE)
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.decide(state, "ignored")
    _drop(tmp_path, [])
    sent = decider.decide(state, "ignored")
    assert sent.orders == []
    assert _result(tmp_path)["accepted"] == []


def test_a_line_turns_skirmish_on_for_light_infantry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _five()
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.decide(state, "ignored")
    _drop(tmp_path, [{"action": "line", "z": 200}])
    sent = decider.decide(state, "ignored")
    skirmish = [
        order
        for order in sent.orders
        if isinstance(order, ToggleIntent) and order.action == "skirmish"
    ]
    assert [(order.unit, order.on) for order in skirmish] == [(4, True)]
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    marked = [item for item in accepted if isinstance(item, dict) and item.get("mark") == "line"]
    assert any(item.get("action") == "skirmish" and item.get("unit") == 4 for item in marked)
    assert not any(item.get("name") == "light_infantry_behaviour" for item in marked)
    light_marked = [
        item for item in accepted if isinstance(item, dict) and item.get("mark") == "light-start"
    ]
    assert [(item.get("unit"), item.get("name")) for item in light_marked] == [
        (4, "light_infantry_behaviour")
    ]
    _drop(tmp_path, [{"action": "line", "z": 200}])
    again = decider.decide(state, "ignored")
    assert [
        order
        for order in again.orders
        if isinstance(order, AbilityIntent) and order.name == "light_infantry_behaviour"
    ] == []


def _ahead(state: BattleState) -> BattleState:
    placed = []
    for unit in state.units:
        if unit.alliance == 2 and unit.index == 4:
            placed.append(unit.model_copy(update={"x": 0.0, "z": 300.0}))
        else:
            placed.append(unit)
    return _state(*placed)


def _formed_front(state: BattleState, book: AbilityBook) -> LineFront:
    front = LineFront()
    front.remember_line(state, 2, LineIntent(z=200), book)
    return front


def test_a_close_enemy_makes_the_skirmisher_withdraw() -> None:
    state, book = _five()
    front = _formed_front(state, book)
    orders = withdraw_orders(_ahead(state), 2, front, moved=set(), abilities=book)
    assert len(orders) == 1
    assert orders[0].unit == 4
    assert orders[0].x == 0.0
    assert orders[0].z == 185.0
    assert orders[0].run is True
    assert orders[0].width == 80


def test_the_withdraw_point_sits_in_a_gap_away_from_every_row_slot() -> None:
    state, book = _five()
    front = _formed_front(state, book)
    dest_x = withdraw_gap_x(front, 0.0)
    slots = [front.slot_of(unit) for unit in front.slots]
    assert dest_x == 0.0
    for slot in slots:
        assert slot is not None
        assert abs(dest_x - slot[0]) >= 30.0
    orders = withdraw_orders(_ahead(state), 2, front, moved=set(), abilities=book)
    assert orders[0].x == dest_x
    for slot in slots:
        assert slot is not None
        assert abs(orders[0].x - slot[0]) >= 30.0


def test_one_row_unit_withdraws_the_skirmisher_beside_it() -> None:
    ours = [
        _unit(2, 3, 0, 0, men=100),
        _unit(2, 4, 10, 10, men=80),
    ]
    book = _book({3: _LINE, 4: _LIGHT}, _TABLE)
    state = _state(*ours, _unit(1, 1, 0, 400))
    front = _formed_front(state, book)
    assert front.slots == [3]
    dest_x = withdraw_gap_x(front, 10.0)
    assert dest_x == 41.0
    threatened = _state(
        _unit(2, 3, 0, 0, men=100),
        _unit(2, 4, 10, 300, men=80),
        _unit(1, 1, 0, 400),
    )
    orders = withdraw_orders(threatened, 2, front, moved=set(), abilities=book)
    assert len(orders) == 1
    assert orders[0].x == 41.0
    assert orders[0].z == 185.0
    slot = front.slot_of(3)
    assert slot is not None
    assert abs(orders[0].x - slot[0]) >= 30.0


def test_cavalry_within_250_m_makes_the_skirmisher_withdraw() -> None:
    state, book = _five()
    front = _formed_front(state, book)
    close = _state(
        *[unit for unit in _ahead(state).units if unit.alliance == 2],
        _unit(1, 2, 0, 50, kind=UnitType.cav),
    )
    orders = withdraw_orders(close, 2, front, moved=set(), abilities=book)
    assert [order.unit for order in orders] == [4]


def test_a_far_enemy_does_not_withdraw_the_skirmisher() -> None:
    state, book = _five()
    front = _formed_front(state, book)
    orders = withdraw_orders(state, 2, front, moved=set(), abilities=book)
    assert orders == []


def test_withdraw_is_logged_and_the_next_line_sends_them_forward(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _five()
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.decide(state, "ignored")
    _drop(tmp_path, [{"action": "line", "z": 200}])
    decider.decide(state, "ignored")
    threatened = _state(
        *[unit for unit in _ahead(state).units if unit.alliance == 2],
        _unit(1, 1, 0, 400),
    )
    _drop(tmp_path, [])
    sent = decider.decide(threatened, "ignored")
    pulled = [order for order in sent.orders if isinstance(order, MoveIntent) and order.unit == 4]
    assert len(pulled) == 1
    assert pulled[0].x == 0.0
    assert pulled[0].z == 185.0
    assert pulled[0].run is True
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert any(
        isinstance(item, dict) and item.get("mark") == "withdraw" and item.get("unit") == 4
        for item in accepted
    )
    behind = _state(
        *[
            unit.model_copy(update={"x": 0.0, "z": 185.0})
            if unit.alliance == 2 and unit.index == 4
            else unit
            for unit in threatened.units
        ]
    )
    _drop(tmp_path, [])
    held = decider.decide(behind, "ignored")
    assert all(not (isinstance(order, MoveIntent) and order.unit == 4) for order in held.orders)
    _drop(tmp_path, [{"action": "line", "z": 200}])
    again = decider.decide(behind, "ignored")
    forward = [order for order in again.orders if isinstance(order, MoveIntent) and order.unit == 4]
    assert len(forward) == 1
    assert forward[0].x == 0.0
    assert forward[0].z == 208.0


def test_a_model_move_skips_withdraw(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _five()
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)
    decider.decide(state, "ignored")
    _drop(tmp_path, [{"action": "line", "z": 200}])
    decider.decide(state, "ignored")
    threatened = _state(
        *[unit for unit in _ahead(state).units if unit.alliance == 2],
        _unit(1, 1, 0, 400),
    )
    _drop(tmp_path, [{"action": "move", "unit": 4, "x": 10, "z": 20, "run": False}])
    sent = decider.decide(threatened, "ignored")
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "unit 4 is fighting: it stays where it is" in reasons
    moved = [order for order in sent.orders if isinstance(order, MoveIntent) and order.unit == 4]
    assert len(moved) == 1
    assert moved[0].x == 0.0
    assert moved[0].z == 185.0
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert any(isinstance(item, dict) and item.get("mark") == "withdraw" for item in accepted)
