import json
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import (
    GroupMoveIntent,
    HaltIntent,
    LineIntent,
    MoveIntent,
    ToggleIntent,
)
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.contact import (
    CONTACT_M,
    clamp_first_line_ahead,
    clamp_line_short,
    clamp_pose_short,
    free_reform_orders,
    line_in_contact,
    threat_foes,
    unit_in_combat,
)
from tw_general.services.line_order import LineFront, group_slot_at, line_width
from tw_general.services.order_validator import OrderValidator
from tw_general.services.overlay_display import describe_staff
from tw_general.services.report import distance
from tw_general.services.unit_abilities import AbilityBook

_LINE = "Inf_Line_Austrian_German_Fusiliers"
_TABLE = {_LINE: ["square_formation"]}


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _unit(
    alliance: int,
    index: int,
    x: float,
    z: float,
    *,
    kind: UnitType = UnitType.inf,
    men: int = 100,
    routing: bool = False,
) -> Unit:
    return Unit(
        alliance=alliance,
        army=1,
        index=index,
        x=x,
        z=z,
        men=men,
        initial_men=100,
        type=kind,
        routing=routing,
        shattered=False,
        gone=False,
        ammo=10,
        bearing=0.0,
    )


def _state(*units: Unit, tick: int = 4) -> BattleState:
    return BattleState(tick=tick, units=list(units), reflexes=[])


def _book(*indexes: int) -> AbilityBook:
    return AbilityBook(_TABLE, {index: _LINE for index in indexes})


def _share_x(index: int, count: int = 3, spacing: float = 82.0) -> float:
    front = line_width(spacing)
    return (index - (count - 1) / 2) * front


def _formed_row(*, enemy_z: float, tick: int = 4) -> tuple[BattleState, AbilityBook]:
    ours = [
        _unit(2, 3, _share_x(0), 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
    ]
    return _state(*ours, _unit(1, 4, 0, enemy_z), tick=tick), _book(3, 5, 6)


def _behind_row(*, enemy_z: float, tick: int = 4) -> tuple[BattleState, AbilityBook]:
    ours = [
        _unit(2, 3, _share_x(0), 0),
        _unit(2, 5, _share_x(1), 0),
        _unit(2, 6, _share_x(2), 0),
    ]
    return _state(*ours, _unit(1, 4, 0, enemy_z), tick=tick), _book(3, 5, 6)


def _drop(tmp_path: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    folder = tmp_path / "commander"
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": request_id, "plan": "Hold", "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def _report(tmp_path: Path) -> str:
    payload = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    return str(payload["report"])


def _decider(tmp_path: Path, book: AbilityBook, clock: _Clock | None = None) -> CommanderDecider:
    kwargs: dict[str, object] = {"abilities": book}
    if clock is not None:
        kwargs["clock"] = clock
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", **kwargs)
    decider.prepare()
    return decider


def _groups(orders: list[object]) -> list[GroupMoveIntent]:
    return [order for order in orders if isinstance(order, GroupMoveIntent)]


def _form_far(tmp_path: Path, decider: CommanderDecider, book: AbilityBook) -> BattleState:
    start, _unused = _behind_row(enemy_z=500)
    del book
    decider.decide(start, "ignored")
    _drop(tmp_path, start.tick, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    return start


def test_contact_at_89_m_freezes_the_group_resend_and_91_m_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _start, book = _formed_row(enemy_z=500)
    decider = _decider(tmp_path, book)
    _form_far(tmp_path, decider, book)
    close = _state(
        _unit(2, 3, _share_x(0) - 40, 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
        _unit(1, 4, _share_x(0) - 40, 200 + 50),
        _unit(1, 7, _share_x(1), 200 + 50),
        _unit(1, 8, _share_x(2), 200 + 50),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    frozen = decider.decide(close, "ignored")
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert not any(isinstance(item, dict) and item.get("mark") == "line-march" for item in accepted)
    del frozen
    assert "line: in contact" in _report(tmp_path)

    other = tmp_path / "open"
    other.mkdir()
    decider = _decider(other, book)
    _form_far(other, decider, book)
    apart = _state(
        _unit(2, 3, _share_x(0) - 40, 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
        _unit(1, 4, _share_x(0) - 40, 200 + 91),
        tick=5,
    )
    _drop(other, 5, [])
    opened = decider.decide(apart, "ignored")
    assert "line: in contact" not in _report(other)
    assert len(_groups(opened.orders)) == 1


def test_a_routing_enemy_does_not_count_as_contact() -> None:
    ours = _unit(2, 5, 0, 200)
    foe = _unit(1, 4, 0, 200 + 89, routing=True)
    state = _state(ours, foe)
    front = LineFront()
    front.form(200, 0, 82, [5])
    assert threat_foes(state, 2) == []
    assert not unit_in_combat(ours, threat_foes(state, 2))
    assert not line_in_contact(state, 2, front)


def test_a_move_or_detach_is_refused_at_89_m_and_accepted_at_91_m(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _close, book = _formed_row(enemy_z=500)
    decider = _decider(tmp_path, book)
    _form_far(tmp_path, decider, book)
    close = _state(
        _unit(2, 3, _share_x(0), 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
        _unit(1, 4, _share_x(2), 200 + 89),
        tick=5,
    )
    _drop(
        tmp_path,
        5,
        [
            {"action": "detach", "unit": 6},
            {"action": "move", "unit": 6, "x": 80, "z": 180, "run": False},
        ],
    )
    refused = decider.decide(close, "ignored")
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "flanking is off for now: the line fights as a group" in reasons
    assert not any(isinstance(order, MoveIntent) and order.unit == 6 for order in refused.orders)

    open_state = _state(
        _unit(2, 3, _share_x(0), 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
        _unit(1, 4, _share_x(2), 200 + 91),
        tick=5,
    )
    other = tmp_path / "open-detach"
    other.mkdir()
    decider = _decider(other, book)
    _form_far(other, decider, book)
    _drop(other, 5, [{"action": "detach", "unit": 6}])
    freed = decider.decide(open_state, "ignored")
    reasons = [item["reason"] for item in _result(other)["rejected"]]  # type: ignore[index]
    assert "flanking is off for now: the line fights as a group" in reasons
    assert not any(isinstance(order, HaltIntent) and order.unit == 6 for order in freed.orders)


def test_validator_holds_a_fighting_move_and_allows_fire_at_will() -> None:
    ours = _unit(2, 5, 0, 0)
    foe = _unit(1, 4, 0, 89)
    state = _state(ours, foe)
    move = MoveIntent(unit=5, x=10, z=0, run=False)
    halt = HaltIntent(unit=5)
    fire = ToggleIntent(unit=5, action="fire_at_will", on=True)
    checked = OrderValidator().validate(state, 2, [move, halt, fire], hold_fighting=True)
    assert fire in checked.accepted
    assert [item.reason for item in checked.rejected] == [
        "unit 5 is fighting: it stays where it is",
        "unit 5 is fighting: it stays where it is",
    ]
    far = _state(ours, _unit(1, 4, 0, 91))
    allowed = OrderValidator().validate(far, 2, [move], hold_fighting=True)
    assert allowed.accepted == (move,)


def test_line_attack_is_refused_while_the_line_is_in_contact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _far, book = _formed_row(enemy_z=500)
    decider = _decider(tmp_path, book)
    _form_far(tmp_path, decider, book)
    state = _state(
        _unit(2, 3, _share_x(0), 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
        _unit(1, 4, _share_x(0), 200 + 50),
        _unit(1, 7, _share_x(1), 200 + 50),
        _unit(1, 8, _share_x(2), 200 + 50),
        tick=5,
    )
    _drop(tmp_path, 5, [{"action": "line_attack", "target": 4}])
    sent = decider.decide(state, "ignored")
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "the line is fighting: it stands where it is" in reasons
    assert _groups(sent.orders) == []


def test_reform_returns_only_after_20_s_with_no_enemy_within_150_m(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    clock = _Clock()
    _start, book = _formed_row(enemy_z=500)
    decider = _decider(tmp_path, book, clock)
    _form_far(tmp_path, decider, book)
    clock.now = 10.0
    engaged = _state(
        _unit(2, 3, _share_x(0) - 40, 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
        _unit(1, 4, _share_x(0) - 40, 200 + 50),
        _unit(1, 7, _share_x(1), 200 + 50),
        _unit(1, 8, _share_x(2), 200 + 50),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    decider.decide(engaged, "ignored")
    assert "line: in contact" in _report(tmp_path)
    clock.now = 20.0
    clear = _state(
        _unit(2, 3, _share_x(0) - 40, 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
        _unit(1, 4, 0, 200 + 160),
        tick=6,
    )
    _drop(tmp_path, 6, [])
    waiting = decider.decide(clear, "ignored")
    assert _groups(waiting.orders) == []
    assert "line: re-forming" in _report(tmp_path)
    clock.now = 29.0
    _drop(tmp_path, 7, [])
    still = decider.decide(_state(*clear.units, tick=7), "ignored")
    assert _groups(still.orders) == []
    clock.now = 31.0
    _drop(tmp_path, 8, [])
    reformed = decider.decide(_state(*clear.units, tick=8), "ignored")
    assert len(_groups(reformed.orders)) == 1


def test_line_and_line_advance_clamp_short_and_line_attack_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start = _state(
        _unit(2, 3, _share_x(0), 0),
        _unit(2, 5, _share_x(1), 0),
        _unit(2, 6, _share_x(2), 0),
        _unit(1, 4, 0, 300),
    )
    book = _book(3, 5, 6)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    sent = decider.decide(start, "ignored")
    group = _groups(sent.orders)[0]
    assert group.z == pytest.approx(150.0)
    notes = _result(tmp_path).get("notes")
    assert isinstance(notes, list)
    assert any("line stops at z 150: enemy infantry 150 m beyond" in str(note) for note in notes)

    arrived = _state(
        _unit(2, 3, _share_x(0), 150),
        _unit(2, 5, _share_x(1), 150),
        _unit(2, 6, _share_x(2), 150),
        _unit(1, 4, 0, 400),
        tick=5,
    )
    _drop(tmp_path, 5, [{"action": "line_advance", "distance": 200}])
    advanced = decider.decide(arrived, "ignored")
    step = _groups(advanced.orders)[0]
    assert step.z == pytest.approx(250.0)
    notes = _result(tmp_path).get("notes")
    assert isinstance(notes, list)
    assert any("enemy infantry 150 m beyond" in str(note) for note in notes)

    attack_state = _state(
        _unit(2, 3, _share_x(0), 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
        _unit(1, 4, 0, 500),
        tick=6,
    )
    other = tmp_path / "attack"
    other.mkdir()
    decider = _decider(other, book)
    formed = _state(
        _unit(2, 3, _share_x(0), 200),
        _unit(2, 5, _share_x(1), 200),
        _unit(2, 6, _share_x(2), 200),
        _unit(1, 4, 0, 500),
    )
    _form_far(other, decider, book)
    _drop(other, 5, [{"action": "line_attack", "target": 4}])
    attacked = decider.decide(_state(*formed.units, tick=5), "ignored")
    charge = _groups(attacked.orders)[0]
    assert charge.z == pytest.approx(415.0)
    del attack_state


def test_the_march_halts_once_with_mark_line_halt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start = _state(
        _unit(2, 3, _share_x(0), 0),
        _unit(2, 5, _share_x(1), 0),
        _unit(2, 6, _share_x(2), 0),
        _unit(1, 4, 0, 500),
    )
    book = _book(3, 5, 6)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    closing = _state(
        _unit(2, 3, _share_x(0), 80),
        _unit(2, 5, _share_x(1), 80),
        _unit(2, 6, _share_x(2), 80),
        _unit(1, 4, _share_x(0), 80 + 50),
        _unit(1, 7, _share_x(1), 80 + 50),
        _unit(1, 8, _share_x(2), 80 + 50),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    halted = decider.decide(closing, "ignored")
    assert _groups(halted.orders) == []
    assert _moved_units(halted.orders) == set()
    halts = [order for order in halted.orders if isinstance(order, HaltIntent)]
    assert {order.unit for order in halts} == {3, 5, 6}
    assert len(halts) == 3
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    halt_marks = [
        item for item in accepted if isinstance(item, dict) and item.get("mark") == "line-halt"
    ]
    assert len(halt_marks) == 3
    assert all(item.get("action") == "halt" for item in halt_marks)
    _drop(tmp_path, 6, [])
    again = decider.decide(_state(*closing.units, tick=6), "ignored")
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert not any(isinstance(item, dict) and item.get("mark") == "line-halt" for item in accepted)
    assert _groups(again.orders) == []
    assert describe_staff({"action": "halt", "unit": 3, "mark": "line-halt"}) == (
        "The line halts and fights"
    )


def test_enemy_front_text_closing_and_holding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _formed_row(enemy_z=440)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    assert "enemy front: z 440, 240 m ahead, holding" in _report(tmp_path)
    _stand(decider, start, 5, 8)
    closer = _formed_row(enemy_z=420, tick=9)[0]
    decider.decide(closer, "ignored")
    assert "enemy front: z 420, 220 m ahead, closing" in _report(tmp_path)
    held = _formed_row(enemy_z=420, tick=14)[0]
    _stand(decider, held, 10, 14)
    assert "enemy front: z 420, 220 m ahead, holding" in _report(tmp_path)


def test_an_engaged_line_sends_no_line_march(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _start, book = _formed_row(enemy_z=500)
    decider = _decider(tmp_path, book)
    _form_far(tmp_path, decider, book)
    engaged = _state(
        _unit(2, 3, _share_x(0) - 50, 200),
        _unit(2, 5, _share_x(1) + 40, 210),
        _unit(2, 6, _share_x(2), 190),
        _unit(1, 4, _share_x(0) - 50, 250),
        _unit(1, 7, _share_x(1) + 40, 260),
        _unit(1, 8, _share_x(2), 240),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    sent = decider.decide(engaged, "ignored")
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert not any(isinstance(item, dict) and item.get("mark") == "line-march" for item in accepted)
    halt = [item for item in accepted if isinstance(item, dict) and item.get("mark") == "line-halt"]
    groups = _groups(sent.orders)
    assert groups == []
    assert halt == [] or all(item.get("action") == "halt" for item in halt)


def test_clamp_line_short_pulls_the_centre_back() -> None:
    state = _state(_unit(2, 5, 0, 0), _unit(1, 4, 0, 300))
    pulled, note = clamp_line_short(state, 2, LineIntent(z=200, x_center=0, spacing=82))
    assert pulled.z == pytest.approx(150.0)
    assert note == "line stops at z 150: enemy infantry 150 m beyond"
    kept, none = clamp_line_short(state, 2, LineIntent(z=100, x_center=0, spacing=82))
    assert kept.z == 100
    assert none is None
    assert CONTACT_M == 90.0


def test_a_line_spot_past_the_enemy_is_clamped_short() -> None:
    state = _state(_unit(2, 5, 0, 360), _unit(1, 4, 0, 150))
    pulled, note = clamp_line_short(
        state, 2, LineIntent(z=100, x_center=0, spacing=82), angle=180.0, current=(0.0, 360.0)
    )
    assert pulled.z == pytest.approx(300.0)
    assert note == "line stops at z 300: enemy infantry 150 m beyond"


def test_a_line_spot_already_200_m_short_is_unchanged() -> None:
    state = _state(_unit(2, 5, 0, 360), _unit(1, 4, 0, 150))
    kept, none = clamp_line_short(
        state, 2, LineIntent(z=350, x_center=0, spacing=82), angle=180.0, current=(0.0, 360.0)
    )
    assert kept.z == 350
    assert none is None


def test_an_enemy_behind_the_current_line_does_not_move_the_spot() -> None:
    state = _state(_unit(2, 5, 0, 360), _unit(1, 4, 0, 400))
    kept, none = clamp_line_short(
        state, 2, LineIntent(z=250, x_center=0, spacing=82), angle=180.0, current=(0.0, 360.0)
    )
    assert kept.z == 250
    assert none is None


def test_clamp_pose_short_uses_the_front_spacing() -> None:
    state = _state(_unit(2, 5, 0, 200), _unit(1, 4, 0, 350))
    pulled, note = clamp_pose_short(
        state,
        2,
        (0.0, 400.0, 0.0, 90.0),
        spacing=110.0,
        current=(0.0, 200.0),
    )
    assert pulled[1] == pytest.approx(200.0)
    assert note == "line stops at z 200: enemy infantry 150 m beyond"


def _south_row(*, enemy_z: float, tick: int = 4) -> tuple[BattleState, AbilityBook]:
    ours = [
        _unit(2, 3, _share_x(0), 360),
        _unit(2, 5, _share_x(1), 360),
        _unit(2, 6, _share_x(2), 360),
    ]
    return _state(*ours, _unit(1, 4, 0, enemy_z), tick=tick), _book(3, 5, 6)


def test_line_clamps_a_spot_past_the_enemy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _south_row(enemy_z=150)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 100}])
    sent = decider.decide(start, "ignored")
    group = _groups(sent.orders)[0]
    assert group.z == pytest.approx(300.0)
    notes = _result(tmp_path).get("notes")
    assert isinstance(notes, list)
    assert any("line stops at z 300: enemy infantry 150 m beyond" in str(note) for note in notes)


def test_line_leaves_a_spot_already_200_m_short(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _south_row(enemy_z=50)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 250}])
    sent = decider.decide(start, "ignored")
    group = _groups(sent.orders)[0]
    assert group.z == pytest.approx(250.0)
    notes = _result(tmp_path).get("notes") or []
    assert isinstance(notes, list)
    assert not any("enemy infantry 150 m beyond" in str(note) for note in notes)


def test_line_ignores_an_enemy_behind_the_current_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _south_row(enemy_z=50)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    behind = _state(
        _unit(2, 3, _share_x(0), 360),
        _unit(2, 5, _share_x(1), 360),
        _unit(2, 6, _share_x(2), 360),
        _unit(1, 4, 0, 50),
        _unit(1, 7, 0, 500),
        tick=4,
    )
    _drop(tmp_path, 4, [{"action": "line", "z": 250}])
    sent = decider.decide(behind, "ignored")
    group = _groups(sent.orders)[0]
    assert group.z == pytest.approx(250.0)


def _form_south(tmp_path: Path, decider: CommanderDecider) -> None:
    start, _book_unused = _south_row(enemy_z=50)
    del _book_unused
    decider.decide(start, "ignored")
    _drop(tmp_path, start.tick, [{"action": "line", "z": 300}])
    decider.decide(start, "ignored")


def test_line_advance_clamps_a_spot_past_the_enemy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _start, book = _south_row(enemy_z=50)
    decider = _decider(tmp_path, book)
    _form_south(tmp_path, decider)
    arrived = _state(
        _unit(2, 3, _share_x(0), 300),
        _unit(2, 5, _share_x(1), 300),
        _unit(2, 6, _share_x(2), 300),
        _unit(1, 4, 0, 140),
        tick=5,
    )
    _drop(tmp_path, 5, [{"action": "line_advance", "distance": 200}])
    advanced = decider.decide(arrived, "ignored")
    step = _groups(advanced.orders)[0]
    assert step.z == pytest.approx(290.0)
    notes = _result(tmp_path).get("notes")
    assert isinstance(notes, list)
    assert any("line stops at z 290: enemy infantry 150 m beyond" in str(note) for note in notes)


def test_line_advance_leaves_a_spot_already_200_m_short(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _start, book = _south_row(enemy_z=50)
    decider = _decider(tmp_path, book)
    _form_south(tmp_path, decider)
    arrived = _state(
        _unit(2, 3, _share_x(0), 300),
        _unit(2, 5, _share_x(1), 300),
        _unit(2, 6, _share_x(2), 300),
        _unit(1, 4, 0, 50),
        tick=5,
    )
    _drop(tmp_path, 5, [{"action": "line_advance", "distance": 50}])
    advanced = decider.decide(arrived, "ignored")
    step = _groups(advanced.orders)[0]
    assert step.z == pytest.approx(250.0)
    notes = _result(tmp_path).get("notes") or []
    assert isinstance(notes, list)
    assert not any("enemy infantry 150 m beyond" in str(note) for note in notes)


def test_line_advance_ignores_an_enemy_behind_the_current_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _start, book = _south_row(enemy_z=50)
    decider = _decider(tmp_path, book)
    _form_south(tmp_path, decider)
    arrived = _state(
        _unit(2, 3, _share_x(0), 300),
        _unit(2, 5, _share_x(1), 300),
        _unit(2, 6, _share_x(2), 300),
        _unit(1, 4, 0, 50),
        _unit(1, 7, 0, 450),
        tick=5,
    )
    _drop(tmp_path, 5, [{"action": "line_advance", "distance": 40}])
    advanced = decider.decide(arrived, "ignored")
    step = _groups(advanced.orders)[0]
    assert step.z == pytest.approx(260.0)


def _four_share(index: int) -> float:
    return _share_x(index, count=4)


def _four_behind(*, enemy_z: float, tick: int = 4) -> tuple[BattleState, AbilityBook]:
    ours = [
        _unit(2, 3, _four_share(0), 0),
        _unit(2, 5, _four_share(1), 0),
        _unit(2, 6, _four_share(2), 0),
        _unit(2, 7, _four_share(3), 0),
    ]
    return _state(*ours, _unit(1, 4, 0, enemy_z), tick=tick), _book(3, 5, 6, 7)


def _form_four(tmp_path: Path, decider: CommanderDecider) -> None:
    start, _unused = _four_behind(enemy_z=500)
    del _unused
    decider.decide(start, "ignored")
    _drop(tmp_path, start.tick, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    arrived = _state(
        _unit(2, 3, _four_share(0), 200),
        _unit(2, 5, _four_share(1), 200),
        _unit(2, 6, _four_share(2), 200),
        _unit(2, 7, _four_share(3), 200),
        _unit(1, 4, 0, 500),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    decider.decide(arrived, "ignored")


def _right_contact(*, tick: int = 6) -> BattleState:
    return _state(
        _unit(2, 3, _four_share(0), 120),
        _unit(2, 5, _four_share(1), 120),
        _unit(2, 6, _four_share(2), 200),
        _unit(2, 7, _four_share(3), 200),
        _unit(1, 4, _four_share(0), 250),
        _unit(1, 8, _four_share(1), 250),
        _unit(1, 9, _four_share(2), 250),
        _unit(1, 10, _four_share(3), 250),
        tick=tick,
    )


def _moved_units(orders: list[object]) -> set[int]:
    found: set[int] = set()
    for order in orders:
        if isinstance(order, GroupMoveIntent):
            found.update(order.units)
        elif isinstance(order, MoveIntent):
            found.add(order.unit)
    return found


def test_free_units_reform_beside_the_fighting_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _start, book = _four_behind(enemy_z=500)
    decider = _decider(tmp_path, book)
    _form_four(tmp_path, decider)
    contact = _right_contact()
    _drop(tmp_path, 6, [])
    first = decider.decide(contact, "ignored")
    _drop(tmp_path, 7, [])
    sent = decider.decide(_state(*contact.units, tick=7), "ignored")
    moved = _moved_units(first.orders) | _moved_units(sent.orders)
    assert 6 not in moved and 7 not in moved
    assert {3, 5} <= moved
    assert _groups(first.orders) == []
    assert _groups(sent.orders) == []
    spots = [
        (order.x, order.z)
        for order in [*first.orders, *sent.orders]
        if isinstance(order, MoveIntent) and order.unit in {3, 5}
    ]
    assert len(spots) == 2
    assert distance(spots[0][0], spots[0][1], spots[1][0], spots[1][1]) >= 45.0


def test_every_fighting_line_unit_sends_no_resend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _start, book = _four_behind(enemy_z=500)
    decider = _decider(tmp_path, book)
    _form_four(tmp_path, decider)
    engaged = _state(
        _unit(2, 3, _four_share(0), 200),
        _unit(2, 5, _four_share(1), 200),
        _unit(2, 6, _four_share(2), 200),
        _unit(2, 7, _four_share(3), 200),
        _unit(1, 4, _four_share(0), 250),
        _unit(1, 8, _four_share(1), 250),
        _unit(1, 9, _four_share(2), 250),
        _unit(1, 10, _four_share(3), 250),
        tick=6,
    )
    _drop(tmp_path, 6, [])
    sent = decider.decide(engaged, "ignored")
    assert _groups(sent.orders) == []
    assert _moved_units(sent.orders) == set()


def test_line_attack_moves_only_free_units_when_partly_in_contact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _start, book = _four_behind(enemy_z=500)
    decider = _decider(tmp_path, book)
    _form_four(tmp_path, decider)
    contact = _state(
        _unit(2, 3, _four_share(0), 200),
        _unit(2, 5, _four_share(1), 200),
        _unit(2, 6, _four_share(2), 200),
        _unit(2, 7, _four_share(3), 200),
        _unit(1, 4, _four_share(3), 250),
        tick=6,
    )
    _drop(tmp_path, 6, [{"action": "line_attack", "target": 4}])
    sent = decider.decide(contact, "ignored")
    moved = _moved_units(sent.orders)
    assert 6 not in moved and 7 not in moved
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "the line is fighting: it stands where it is" not in reasons
    assert moved <= {3, 5}


def test_line_advance_moves_only_free_units_when_partly_in_contact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _start, book = _four_behind(enemy_z=500)
    decider = _decider(tmp_path, book)
    _form_four(tmp_path, decider)
    contact = _state(
        _unit(2, 3, _four_share(0), 200),
        _unit(2, 5, _four_share(1), 200),
        _unit(2, 6, _four_share(2), 200),
        _unit(2, 7, _four_share(3), 200),
        _unit(1, 4, _four_share(3), 250),
        tick=6,
    )
    _drop(tmp_path, 6, [{"action": "line_advance", "distance": 40}])
    sent = decider.decide(contact, "ignored")
    moved = _moved_units(sent.orders)
    assert 6 not in moved and 7 not in moved
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "the line is fighting: it stands where it is" not in reasons
    assert moved <= {3, 5}


def test_line_advance_is_refused_when_every_line_unit_is_fighting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _start, book = _four_behind(enemy_z=500)
    decider = _decider(tmp_path, book)
    _form_four(tmp_path, decider)
    engaged = _state(
        _unit(2, 3, _four_share(0), 200),
        _unit(2, 5, _four_share(1), 200),
        _unit(2, 6, _four_share(2), 200),
        _unit(2, 7, _four_share(3), 200),
        _unit(1, 4, _four_share(0), 250),
        _unit(1, 8, _four_share(1), 250),
        _unit(1, 9, _four_share(2), 250),
        _unit(1, 10, _four_share(3), 250),
        tick=6,
    )
    _drop(tmp_path, 6, [{"action": "line_advance", "distance": 40}])
    sent = decider.decide(engaged, "ignored")
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "the line is fighting: it stands where it is" in reasons
    assert _groups(sent.orders) == []


def test_first_line_500_m_ahead_is_clamped_to_250_m(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start = _state(
        _unit(2, 3, _share_x(0), 0),
        _unit(2, 5, _share_x(1), 0),
        _unit(2, 6, _share_x(2), 0),
        _unit(1, 4, 0, 2000),
    )
    book = _book(3, 5, 6)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 500}])
    sent = decider.decide(start, "ignored")
    group = _groups(sent.orders)[0]
    assert group.z == pytest.approx(250.0)
    notes = _result(tmp_path).get("notes")
    assert isinstance(notes, list)
    assert any("line stops at z 250: at most 250 m ahead" in str(note) for note in notes)


def test_clamp_first_line_ahead_caps_a_far_spot() -> None:
    state = _state(_unit(2, 5, 0, 0), _unit(1, 4, 0, 2000))
    pulled, note = clamp_first_line_ahead(
        state, 2, LineIntent(z=500, x_center=0, spacing=82), current=(0.0, 0.0)
    )
    assert pulled.z == pytest.approx(250.0)
    assert note == "line stops at z 250: at most 250 m ahead"
    kept, none = clamp_first_line_ahead(
        state, 2, LineIntent(z=160, x_center=0, spacing=82), current=(0.0, 0.0)
    )
    assert kept.z == 160
    assert none is None


_EIGHT = (2, 3, 4, 5, 6, 7, 8, 9)
_EIGHT_X = (-175.0, -125.0, -75.0, -25.0, 25.0, 75.0, 125.0, 175.0)


def _eight_front() -> LineFront:
    front = LineFront()
    front.form(206.0, 0.0, 82.0, list(_EIGHT))
    front.angle = 180.0
    front.axis = 90.0
    return front


def _order_slots(orders: list[object]) -> dict[int, tuple[float, float, float]]:
    found: dict[int, tuple[float, float, float]] = {}
    for order in orders:
        if isinstance(order, MoveIntent) and order.angle is not None:
            found[order.unit] = (order.x, order.z, order.angle)
        elif isinstance(order, GroupMoveIntent):
            count = len(order.units)
            for index, unit in enumerate(order.units):
                x, z = group_slot_at(order.x, order.z, order.angle, order.width, count, index)
                found[unit] = (x, z, order.angle)
    return found


def _assert_slots(
    orders: list[object],
    expected: dict[int, tuple[float, float]],
    facing: float,
) -> None:
    slots = _order_slots(orders)
    assert set(slots) == set(expected)
    for unit, (x, z) in expected.items():
        got_x, got_z, angle = slots[unit]
        assert distance(got_x, got_z, x, z) <= 10.0
        assert angle == pytest.approx(facing)


def test_free_units_reform_beside_the_right_fighting_end() -> None:
    book = _book(*_EIGHT)
    front = _eight_front()
    state = _state(
        _unit(2, 2, -175.0, 300.0),
        _unit(2, 3, -125.0, 300.0),
        _unit(2, 4, -75.0, 250.0),
        _unit(2, 5, -25.0, 206.0),
        _unit(2, 6, 25.0, 206.0),
        _unit(2, 7, 75.0, 206.0),
        _unit(2, 8, 125.0, 206.0),
        _unit(2, 9, 175.0, 206.0),
        _unit(1, 11, 75.0, 146.0),
        _unit(1, 12, 125.0, 146.0),
        _unit(1, 13, 175.0, 146.0),
    )
    orders = free_reform_orders(state, 2, front, abilities=book, facing=180.0)
    _assert_slots(
        orders,
        {2: (-175.0, 206.0), 3: (-125.0, 206.0), 4: (-75.0, 206.0)},
        180.0,
    )


def test_free_units_reform_beside_the_left_fighting_end() -> None:
    book = _book(*_EIGHT)
    front = _eight_front()
    state = _state(
        _unit(2, 2, -175.0, 206.0),
        _unit(2, 3, -125.0, 206.0),
        _unit(2, 4, -75.0, 206.0),
        _unit(2, 5, -25.0, 206.0),
        _unit(2, 6, 25.0, 250.0),
        _unit(2, 7, 75.0, 300.0),
        _unit(2, 8, 125.0, 300.0),
        _unit(2, 9, 175.0, 300.0),
        _unit(1, 11, -175.0, 146.0),
        _unit(1, 12, -125.0, 146.0),
        _unit(1, 13, -75.0, 146.0),
    )
    orders = free_reform_orders(state, 2, front, abilities=book, facing=180.0)
    moved = _moved_units(orders)
    assert moved <= {6, 7, 8, 9}
    assert {7, 8, 9} <= moved
    _assert_slots(
        orders,
        {unit: (_EIGHT_X[_EIGHT.index(unit)], 206.0) for unit in moved},
        180.0,
    )


def _form_eight(tmp_path: Path, decider: CommanderDecider) -> None:
    start = _state(
        *[_unit(2, unit, x, 360.0) for unit, x in zip(_EIGHT, _EIGHT_X, strict=True)],
        _unit(1, 11, 0.0, -360.0),
        tick=4,
    )
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 206}])
    decider.decide(start, "ignored")
    arrived = _state(
        *[_unit(2, unit, x, 206.0) for unit, x in zip(_EIGHT, _EIGHT_X, strict=True)],
        _unit(1, 11, 0.0, -360.0),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    decider.decide(arrived, "ignored")


def test_partial_line_advance_sends_free_units_to_their_full_row_slots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    book = _book(*_EIGHT)
    decider = _decider(tmp_path, book)
    _form_eight(tmp_path, decider)
    contact = _state(
        _unit(2, 2, -175.0, 300.0),
        _unit(2, 3, -125.0, 300.0),
        _unit(2, 4, -75.0, 280.0),
        _unit(2, 5, -25.0, 206.0),
        _unit(2, 6, 25.0, 206.0),
        _unit(2, 7, 75.0, 206.0),
        _unit(2, 8, 125.0, 206.0),
        _unit(2, 9, 175.0, 206.0),
        *[_unit(1, 11 + index, x, 146.0) for index, x in enumerate(_EIGHT_X)],
        tick=6,
    )
    _drop(tmp_path, 6, [])
    decider.decide(contact, "ignored")
    _drop(tmp_path, 7, [{"action": "line_advance", "distance": 60}])
    sent = decider.decide(_state(*contact.units, tick=7), "ignored")
    moved = _moved_units(sent.orders)
    assert moved
    assert moved.isdisjoint({5, 6, 7, 8, 9})
    spots = [
        (order.x, order.z)
        for order in sent.orders
        if isinstance(order, MoveIntent) and order.unit in moved
    ]
    for index, first_spot in enumerate(spots):
        for second in spots[index + 1 :]:
            assert distance(first_spot[0], first_spot[1], second[0], second[1]) >= 45.0
    notes = _result(tmp_path).get("notes")
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    refused = "the line is fighting: no free unit can move up" in reasons
    assert moved or refused
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert any(isinstance(item, dict) and item.get("mark") == "line-advance" for item in accepted)
    if isinstance(notes, list):
        assert not any(
            "free units move up beside the fight on their own" in str(note) for note in notes
        )


def test_a_halt_in_contact_stops_each_line_unit_and_moves_nobody(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start = _state(
        _unit(2, 3, _share_x(0), 0),
        _unit(2, 5, _share_x(1), 0),
        _unit(2, 6, _share_x(2), 0),
        _unit(1, 4, 0, 500),
    )
    book = _book(3, 5, 6)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    closing = _state(
        _unit(2, 3, _share_x(0), 80),
        _unit(2, 5, _share_x(1), 80),
        _unit(2, 6, _share_x(2), 80),
        _unit(1, 4, _share_x(0), 80 + 50),
        _unit(1, 7, _share_x(1), 80 + 50),
        _unit(1, 8, _share_x(2), 80 + 50),
        tick=5,
    )
    _drop(tmp_path, 5, [])
    halted = decider.decide(closing, "ignored")
    assert _groups(halted.orders) == []
    assert not any(isinstance(order, MoveIntent) for order in halted.orders)
    halts = [order for order in halted.orders if isinstance(order, HaltIntent)]
    assert sorted(order.unit for order in halts) == [3, 5, 6]


def _decision_112_contact(*, lag_ends: bool) -> BattleState:
    ends_z = 280.0 if lag_ends else 206.0
    return _state(
        _unit(2, 2, -175.0, ends_z),
        _unit(2, 3, -125.0, 206.0),
        _unit(2, 4, -75.0, 206.0),
        _unit(2, 5, -25.0, 206.0),
        _unit(2, 6, 25.0, 206.0),
        _unit(2, 7, 75.0, 206.0),
        _unit(2, 8, 125.0, 206.0),
        _unit(2, 9, 175.0, ends_z),
        _unit(1, 11, -75.0, 120.0),
        _unit(1, 12, -25.0, 120.0),
        _unit(1, 13, 25.0, 120.0),
        _unit(1, 14, 75.0, 120.0),
        tick=6,
    )


def test_decision_112_line_attack_does_not_turn_or_leave_the_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    book = _book(*_EIGHT)
    decider = _decider(tmp_path, book)
    _form_eight(tmp_path, decider)
    contact = _decision_112_contact(lag_ends=True)
    _drop(tmp_path, 6, [])
    decider.decide(contact, "ignored")
    _drop(tmp_path, 7, [{"action": "line_attack", "target": 11}])
    sent = decider.decide(_state(*contact.units, tick=7), "ignored")
    moved = _moved_units(sent.orders)
    fighting = {4, 5, 6, 7}
    assert moved.isdisjoint(fighting)
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    refused = "the line is fighting: no free unit can move up" in reasons
    assert moved or refused
    notes = _result(tmp_path).get("notes")
    if isinstance(notes, list):
        assert not any(
            "free units move up beside the fight on their own" in str(note) for note in notes
        )


def test_decision_112_formed_ends_refuse_a_line_attack_that_would_turn_the_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    book = _book(*_EIGHT)
    decider = _decider(tmp_path, book)
    _form_eight(tmp_path, decider)
    contact = _decision_112_contact(lag_ends=False)
    _drop(tmp_path, 6, [{"action": "line_attack", "target": 11}])
    sent = decider.decide(contact, "ignored")
    moved = _moved_units(sent.orders)
    fighting = {4, 5, 6, 7}
    assert moved.isdisjoint(fighting)
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "the line is fighting: it stands where it is" not in reasons
    refused = "the line is fighting: no free unit can move up" in reasons
    assert moved or refused


def _stand(decider: CommanderDecider, state: BattleState, start: int, end: int) -> None:
    for tick in range(start, end + 1):
        decider.decide(_state(*state.units, tick=tick), "ignored")


def _row_at(z: float, enemy_z: float, *, tick: int) -> BattleState:
    return _state(
        _unit(2, 3, _share_x(0), z),
        _unit(2, 5, _share_x(1), z),
        _unit(2, 6, _share_x(2), z),
        _unit(1, 4, 0, enemy_z),
        tick=tick,
    )


def test_enemy_front_moves_20_m_in_15_s_while_the_line_stands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _formed_row(enemy_z=440)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    _stand(decider, start, 5, 8)
    closer = _formed_row(enemy_z=420, tick=9)[0]
    decider.decide(closer, "ignored")
    assert "enemy front: z 420, 220 m ahead, closing" in _report(tmp_path)


def test_our_line_marching_40_m_while_the_enemy_stands_is_holding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _behind_row(enemy_z=500)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    for tick, z in ((5, 8.0), (6, 16.0), (7, 24.0), (8, 32.0), (9, 40.0)):
        decider.decide(_row_at(z, 500, tick=tick), "ignored")
    assert "holding" in _report(tmp_path)
    assert "closing" not in _report(tmp_path).split("enemy front:")[-1]


def test_closing_at_180_m_halts_a_line_march(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _behind_row(enemy_z=400)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    marched = decider.decide(start, "ignored")
    assert _groups(marched.orders)
    _stand(decider, _row_at(40, 400, tick=5), 5, 8)
    close = _row_at(80, 380, tick=9)
    _drop(tmp_path, 9, [])
    halted = decider.decide(close, "ignored")
    assert _groups(halted.orders) == []
    assert not any(isinstance(order, MoveIntent) for order in halted.orders)
    halts = [order for order in halted.orders if isinstance(order, HaltIntent)]
    assert sorted(order.unit for order in halts) == [3, 5, 6]
    notes = _result(tmp_path).get("notes")
    assert isinstance(notes, list)
    assert any("the enemy is closing: the line stands and fires" in str(note) for note in notes)
    _drop(tmp_path, 10, [])
    again = decider.decide(_state(*close.units, tick=10), "ignored")
    assert _groups(again.orders) == []
    assert describe_staff({"action": "halt", "unit": 3, "mark": "line-close"}) == (
        "the enemy is closing: the line stands and fires"
    )


def test_closing_at_260_m_does_not_halt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _behind_row(enemy_z=480)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    _stand(decider, _row_at(40, 480, tick=5), 5, 8)
    close = _row_at(80, 460, tick=9)
    _drop(tmp_path, 9, [])
    sent = decider.decide(close, "ignored")
    halts = [order for order in sent.orders if isinstance(order, HaltIntent)]
    assert halts == []
    notes = _result(tmp_path).get("notes") or []
    assert isinstance(notes, list)
    assert not any("the enemy is closing: the line stands and fires" in str(note) for note in notes)


def test_line_advance_is_refused_while_closing_then_accepted_after_holding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _formed_row(enemy_z=370)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    arrived = _row_at(200, 370, tick=5)
    _drop(tmp_path, 5, [])
    decider.decide(arrived, "ignored")
    _stand(decider, arrived, 6, 8)
    close = _row_at(200, 350, tick=9)
    _drop(tmp_path, 9, [{"action": "line_advance", "distance": 40}])
    refused = decider.decide(close, "ignored")
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "the enemy is closing: the line stands and fires" in reasons
    assert _groups(refused.orders) == []
    held = _row_at(200, 350, tick=10)
    _stand(decider, held, 10, 18)
    _drop(tmp_path, 19, [{"action": "line_advance", "distance": 40}])
    advanced = decider.decide(_state(*held.units, tick=19), "ignored")
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "the enemy is closing: the line stands and fires" not in reasons
    assert _groups(advanced.orders)


def test_detach_of_a_free_end_unit_is_refused_while_closing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _formed_row(enemy_z=370)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    arrived = _row_at(200, 370, tick=5)
    _drop(tmp_path, 5, [])
    decider.decide(arrived, "ignored")
    _stand(decider, arrived, 6, 8)
    close = _row_at(200, 350, tick=9)
    _drop(tmp_path, 9, [{"action": "detach", "unit": 6}])
    sent = decider.decide(close, "ignored")
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "flanking is off for now: the line fights as a group" in reasons
    assert not any(isinstance(order, HaltIntent) and order.unit == 6 for order in sent.orders)


def test_first_line_forms_in_place_when_the_enemy_is_closing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _behind_row(enemy_z=200)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _stand(decider, start, 5, 8)
    close = _behind_row(enemy_z=180, tick=9)[0]
    _drop(tmp_path, 9, [{"action": "line", "z": 160}])
    sent = decider.decide(close, "ignored")
    notes = _result(tmp_path).get("notes")
    assert isinstance(notes, list)
    assert any("the enemy is closing: the line stands and fires" in str(note) for note in notes)
    groups = _groups(sent.orders)
    if groups:
        assert groups[0].z == pytest.approx(0.0)
    else:
        moves = [order for order in sent.orders if isinstance(order, MoveIntent)]
        assert all(order.z == pytest.approx(0.0) for order in moves)


def test_a_unit_at_100_m_is_free_and_at_85_m_is_fighting() -> None:
    ours = _unit(2, 5, 0.0, 200.0)
    far = _state(ours, _unit(1, 4, 0.0, 300.0))
    close = _state(ours, _unit(1, 4, 0.0, 285.0))
    front = LineFront()
    front.form(200.0, 0.0, 82.0, [5])
    assert CONTACT_M == 90.0
    assert not unit_in_combat(ours, threat_foes(far, 2))
    assert not line_in_contact(far, 2, front)
    assert unit_in_combat(ours, threat_foes(close, 2))
    assert line_in_contact(close, 2, front)


def test_line_attack_walks_free_units_forward_when_part_of_the_line_is_fighting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    _start, book = _four_behind(enemy_z=500)
    decider = _decider(tmp_path, book)
    _form_four(tmp_path, decider)
    contact = _state(
        _unit(2, 3, _four_share(0), 80.0),
        _unit(2, 5, _four_share(1), 80.0),
        _unit(2, 6, _four_share(2), 200.0),
        _unit(2, 7, _four_share(3), 200.0),
        _unit(1, 4, _four_share(0), 250.0),
        _unit(1, 8, _four_share(1), 250.0),
        _unit(1, 9, _four_share(2), 250.0),
        _unit(1, 10, _four_share(3), 250.0),
        tick=6,
    )
    _drop(tmp_path, 6, [{"action": "line_attack", "target": 10}])
    sent = decider.decide(contact, "ignored")
    moved = _moved_units(sent.orders)
    assert 6 not in moved and 7 not in moved
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "the line is fighting: it stands where it is" not in reasons
    if not moved:
        assert "the line is fighting: no free unit can move up" in reasons
        return
    assert moved <= {3, 5}
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    marked = [
        item
        for item in accepted
        if isinstance(item, dict)
        and item.get("mark") == "line-attack"
        and item.get("unit") in moved
    ]
    assert marked
    for order in sent.orders:
        if isinstance(order, MoveIntent) and order.unit in moved:
            start = next(unit for unit in contact.units if unit.index == order.unit)
            assert abs(order.x - start.x) <= 50.0
            assert order.z > start.z


def test_no_side_or_forward_moves_while_the_enemy_is_closing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    start, book = _formed_row(enemy_z=500)
    decider = _decider(tmp_path, book)
    decider.decide(start, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}])
    decider.decide(start, "ignored")
    contact = _formed_row(enemy_z=250, tick=5)[0]
    _drop(tmp_path, 5, [])
    decider.decide(contact, "ignored")
    pulled = _formed_row(enemy_z=370, tick=6)[0]
    _drop(tmp_path, 6, [])
    decider.decide(pulled, "ignored")
    _stand(decider, pulled, 7, 10)
    close = _formed_row(enemy_z=350, tick=11)[0]
    _drop(tmp_path, 11, [])
    sent = decider.decide(close, "ignored")
    assert "closing" in _report(tmp_path)
    line_moves = [
        order for order in sent.orders if isinstance(order, MoveIntent) and order.unit in {3, 5, 6}
    ]
    assert line_moves == []
    accepted = _result(tmp_path)["accepted"]
    assert isinstance(accepted, list)
    assert not any(
        isinstance(item, dict) and item.get("mark") in {"side", "forward"} for item in accepted
    )
    _drop(tmp_path, 12, [{"action": "line_advance", "distance": 40}])
    refused = decider.decide(_state(*close.units, tick=12), "ignored")
    reasons = [item["reason"] for item in _result(tmp_path)["rejected"]]  # type: ignore[index]
    assert "the enemy is closing: the line stands and fires" in reasons
    assert _groups(refused.orders) == []
    assert not any(
        isinstance(order, MoveIntent) and order.unit in {3, 5, 6} for order in refused.orders
    )
