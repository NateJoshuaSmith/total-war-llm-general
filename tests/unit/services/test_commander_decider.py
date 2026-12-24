import json
import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.models.decision import (
    GroupMoveIntent,
    LineIntent,
    MoveIntent,
    ReleaseIntent,
    ToggleIntent,
)
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.line_order import line_moves
from tw_general.services.opportunities import opportunities_line
from tw_general.services.report import build_report, label_report
from tw_general.services.situation import situation_line
from tw_general.services.unit_abilities import AbilityBook

_SRC = Path(__file__).resolve().parents[3] / "src" / "tw_general"


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _unit(
    alliance: int,
    index: int,
    *,
    army: int = 1,
    men: int = 100,
    routing: bool = False,
    shattered: bool = False,
) -> Unit:
    return Unit(
        alliance=alliance,
        army=army,
        index=index,
        x=0.0,
        z=0.0,
        men=men,
        routing=routing,
        shattered=shattered,
    )


def _battle(tick: int) -> BattleState:
    # Army 1 is who we can order. Army 2 is on the field but not in the index lists.
    return BattleState(
        tick=tick,
        units=[
            _unit(2, 1),
            _unit(2, 2),
            _unit(2, 3),
            _unit(2, 5, army=2),
            _unit(1, 2),
            _unit(1, 1),
            _unit(1, 4, army=2),
        ],
    )


def _decider(
    tmp_path: Path,
    *,
    clock: Callable[[], float] | None = None,
    silence_s: float = 60.0,
) -> CommanderDecider:
    folder = tmp_path / "commander"
    run = tmp_path / "run"
    if clock is None:
        return CommanderDecider(folder, run, silence_s=silence_s)
    return CommanderDecider(folder, run, silence_s=silence_s, clock=clock)


def _move(unit: int, x: float = 10, z: float = 0) -> dict[str, object]:
    return {"action": "move", "unit": unit, "x": x, "z": z, "run": True}


def _drop(
    tmp_path: Path,
    request_id: int,
    orders: list[dict[str, object]],
    plan: str = "Advance",
) -> None:
    folder = tmp_path / "commander"
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": request_id, "plan": plan, "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _request(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))


def _full(state: BattleState) -> str:
    return label_report(
        build_report(
            state,
            advance="off",
            situation=situation_line(state, 2),
            opportunities=opportunities_line(state, 2, situation=situation_line(state, 2)),
        ),
        "report: full",
    )


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def _lines(tmp_path: Path) -> list[dict[str, object]]:
    text = (tmp_path / "run" / "decisions.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_a_new_state_writes_a_request_and_sends_nothing(tmp_path: Path) -> None:
    decision = _decider(tmp_path).decide(_battle(4), "report")
    assert decision.orders == []
    body = _request(tmp_path)
    assert body["request_id"] == 4
    datetime.fromisoformat(str(body["written_at"]))
    assert body["battle_over"] is False
    assert body["report"] == _full(_battle(4))
    assert body["our_units"] == [1, 2, 3]
    assert body["enemy_units"] == [1, 2]
    assert body["plan"] == ""
    assert body["last_result"] is None
    assert not (tmp_path / "commander" / "result.json").exists()
    assert _lines(tmp_path) == [
        {"kind": "request", "id": 4, "tick": 4, "report_size": len(_full(_battle(4)))}
    ]
    assert not list((tmp_path / "commander").glob("*.tmp"))


def test_a_valid_decision_is_sent_and_recorded(tmp_path: Path) -> None:
    clock = _Clock()
    decider = _decider(tmp_path, clock=clock)
    assert decider.decide(_battle(1), "the report").orders == []
    clock.now = 2.5
    _drop(tmp_path, 1, [_move(1, x=30, z=-4)], plan="Hold the ridge")
    sent = decider.decide(_battle(2), "the report")
    assert sent.orders == [MoveIntent(unit=1, x=30, z=-4, run=True)]
    assert sent.plan == "Hold the ridge"
    assert sent.note == "Hold the ridge"
    result = _result(tmp_path)
    assert result["request_id"] == 1
    assert result["accepted"] == [{"action": "move", "unit": 1, "x": 30.0, "z": -4.0, "run": True}]
    assert result["rejected"] == []
    archive = tmp_path / "run" / "decisions" / "1.json"
    assert json.loads(archive.read_text(encoding="utf-8"))["plan"] == "Hold the ridge"
    assert not (tmp_path / "commander" / "decision.json").exists()
    lines = _lines(tmp_path)
    first = _full(_battle(1))
    assert lines[0] == {"kind": "request", "id": 1, "tick": 1, "report_size": len(first)}
    assert lines[1]["kind"] == "decision"
    assert lines[1]["id"] == 1
    assert lines[1]["plan"] == "Hold the ridge"
    assert lines[1]["seconds"] == 2.5
    assert lines[1]["report_chars"] == len(first)
    assert lines[1]["accepted"][0]["unit"] == 1
    assert lines[1]["rejected"] == []
    assert lines[2]["kind"] == "request" and lines[2]["id"] == 2
    decider.decide(_battle(3), "next")
    later = _request(tmp_path)
    assert later["plan"] == "Hold the ridge"
    assert later["last_result"]["accepted"][0]["unit"] == 1
    assert later["battle_over"] is False


def test_time_left_uses_the_real_clock_not_the_tick(tmp_path: Path) -> None:
    clock = _Clock()
    decider = CommanderDecider(
        tmp_path / "commander",
        tmp_path / "run",
        clock=clock,
        time_cap_s=8 * 60,
    )
    decider.prepare()
    decider.decide(_battle(1), "ignored")
    clock.now = 120.0
    decider.decide(_battle(200), "ignored")
    report = str(_request(tmp_path)["report"])
    assert "6:00 left" in report


def test_the_request_carries_the_decision_just_handled(tmp_path: Path) -> None:
    decider = _decider(tmp_path)
    decider.decide(_battle(4), "before")
    assert _request(tmp_path)["last_result"] is None
    assert _request(tmp_path)["plan"] == ""

    _drop(tmp_path, 4, [_move(2, x=12, z=3)], plan="Push the left")
    sent = decider.decide(_battle(5), "after")
    assert sent.orders == [MoveIntent(unit=2, x=12, z=3, run=True)]

    body = _request(tmp_path)
    assert body["request_id"] == 5
    assert body["plan"] == "Push the left"
    assert body["last_result"]["request_id"] == 4
    assert body["last_result"]["accepted"] == [
        {"action": "move", "unit": 2, "x": 12.0, "z": 3.0, "run": True}
    ]
    assert body["last_result"]["rejected"] == []


def test_an_empty_order_list_is_a_hold(tmp_path: Path) -> None:
    decider = _decider(tmp_path)
    _drop(tmp_path, 1, [], plan="Hold")
    decision = decider.decide(_battle(1), "r")
    assert decision.orders == []
    assert decision.plan == "Hold"
    assert decision.note == "Hold"
    assert _result(tmp_path)["accepted"] == []
    assert _result(tmp_path)["rejected"] == []
    decider.decide(_battle(2), "r")
    assert _request(tmp_path)["plan"] == "Hold"


def test_bad_json_is_not_sent(tmp_path: Path) -> None:
    folder = tmp_path / "commander"
    folder.mkdir()
    (folder / "decision.json").write_text("{", encoding="utf-8")
    decision = _decider(tmp_path).decide(_battle(1), "r")
    assert decision.orders == []
    result = _result(tmp_path)
    assert result["request_id"] is None
    assert result["accepted"] == []
    assert result["rejected"][0]["order"] is None
    assert "could not be read" in result["rejected"][0]["reason"]
    assert not (folder / "decision.json").exists()
    assert (tmp_path / "run" / "decisions" / "unreadable.json").is_file()
    logged = [line for line in _lines(tmp_path) if line["kind"] == "decision"]
    assert "could not be read" in logged[0]["rejected"][0]["reason"]


def test_a_plan_must_be_one_line_of_at_most_120_characters(tmp_path: Path) -> None:
    decider = _decider(tmp_path)
    _drop(tmp_path, 1, [_move(1)], plan="a" * 121)
    assert decider.decide(_battle(1), "r").orders == []
    assert "could not be read" in _result(tmp_path)["rejected"][0]["reason"]

    _drop(tmp_path, 2, [_move(1)], plan="two\nlines")
    assert decider.decide(_battle(2), "r").orders == []
    assert "one line" in _result(tmp_path)["rejected"][0]["reason"]

    plan = "b" * 120
    _drop(tmp_path, 3, [_move(1)], plan=plan)
    sent = decider.decide(_battle(3), "r")
    assert sent.orders == [MoveIntent(unit=1, x=10, z=0, run=True)]
    assert sent.plan == plan
    assert sent.note == plan


def test_a_stale_decision_is_refused(tmp_path: Path) -> None:
    decider = _decider(tmp_path)
    _drop(tmp_path, 1, [_move(1)], plan="Too late")
    refused = decider.decide(_battle(17), "r")
    assert refused.orders == []
    assert refused.plan == ""
    result = _result(tmp_path)
    assert result["request_id"] == 1
    assert result["accepted"] == []
    assert result["rejected"][0]["reason"] == (
        "stale: request 1 is 48 s behind the battle (limit 45 s)"
    )
    assert result["rejected"][0]["order"]["unit"] == 1
    decider.decide(_battle(18), "r")
    assert _request(tmp_path)["plan"] == ""
    logged = [line for line in _lines(tmp_path) if line["kind"] == "decision"]
    assert logged[0]["rejected"][0]["reason"].startswith("stale:")


def test_a_decision_at_the_age_limit_is_still_accepted(tmp_path: Path) -> None:
    _drop(tmp_path, 1, [_move(1)])
    decision = _decider(tmp_path).decide(_battle(16), "r")
    assert decision.orders == [MoveIntent(unit=1, x=10, z=0, run=True)]


def test_invalid_orders_keep_the_validator_reason(tmp_path: Path) -> None:
    _drop(tmp_path, 3, [_move(1, x=4, z=5), _move(9)])
    sent = _decider(tmp_path).decide(_battle(3), "r")
    assert sent.orders == [MoveIntent(unit=1, x=4, z=5, run=True)]
    result = _result(tmp_path)
    assert result["accepted"][0]["unit"] == 1
    assert result["rejected"] == [
        {
            "order": {"action": "move", "unit": 9, "x": 10.0, "z": 0.0, "run": True},
            "reason": "unit 9: no such unit (we have 3)",
        }
    ]


def test_silence_releases_only_the_units_we_ordered_and_only_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    clock = _Clock()
    decider = _decider(tmp_path, clock=clock, silence_s=60)
    decider.decide(_battle(1), "r")
    clock.now = 1
    _drop(
        tmp_path,
        1,
        [_move(1), _move(3, x=20), {"action": "camera", "unit": 2}],
        plan="Take the hill",
    )
    sent = decider.decide(_battle(2), "r")
    assert [order.unit for order in sent.orders if isinstance(order, MoveIntent)] == [1, 3]
    clock.now = 60  # 59 s after the decision: still their orders
    assert decider.decide(_battle(3), "r").orders == []
    clock.now = 61
    released = decider.decide(_battle(4), "r")
    assert released.orders == [ReleaseIntent(unit=1), ReleaseIntent(unit=3)]
    assert released.note == "general silent: 2 units handed to the game AI"
    assert "general silent: 2 units handed to the game AI" in caplog.text
    clock.now = 121
    assert decider.decide(_battle(5), "r").orders == []

    clock.now = 200
    _drop(tmp_path, 20, [_move(2)], plan="Bring up the guns")
    took = decider.decide(_battle(20), "r")
    assert [order.unit for order in took.orders] == [2]
    clock.now = 259
    assert decider.decide(_battle(21), "r").orders == []
    clock.now = 260
    again = decider.decide(_battle(22), "r")
    assert again.orders == [ReleaseIntent(unit=2)]


def test_a_finished_battle_sends_no_orders(tmp_path: Path) -> None:
    clock = _Clock()
    decider = _decider(tmp_path, clock=clock, silence_s=60)
    decider.decide(_battle(1), "r")
    clock.now = 1
    _drop(tmp_path, 1, [_move(1)])
    assert decider.decide(_battle(2), "r").orders
    clock.now = 100
    over = BattleState(tick=3, units=[_unit(2, 1), _unit(1, 1, men=0)])
    decision = decider.decide(over, "r")
    assert decision.orders == []
    assert decision.note == "commander: battle over"
    assert _request(tmp_path)["battle_over"] is True

    _drop(tmp_path, 4, [_move(1)], plan="Keep going")
    refused = decider.decide(_battle(4), "r")
    assert refused.orders == []
    assert _result(tmp_path)["rejected"][0]["reason"] == "battle is over"
    decider.decide(_battle(5), "r")
    assert _request(tmp_path)["plan"] == "Advance"
    assert _request(tmp_path)["battle_over"] is True


def test_prepare_empties_the_commander_folder(tmp_path: Path) -> None:
    folder = tmp_path / "commander"
    folder.mkdir()
    (folder / "decision.json").write_text("old", encoding="utf-8")
    nested = folder / "old"
    nested.mkdir()
    (nested / "x.txt").write_text("x", encoding="utf-8")
    _decider(tmp_path).prepare()
    assert list(folder.iterdir()) == []


def test_prepare_refuses_to_empty_a_project_folder(tmp_path: Path) -> None:
    folder = tmp_path / "repo"
    folder.mkdir()
    (folder / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    (folder / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(RuntimeError):
        CommanderDecider(folder, tmp_path / "run").prepare()
    assert (folder / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_the_package_does_not_import_anthropic() -> None:
    for path in _SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "import anthropic" not in text
        assert "from anthropic" not in text


_LINE_TYPE = "Inf_Line_Austrian_German_Fusiliers"
_LIGHT_TYPE = "Inf_Light_Austrian_Grenzers"
_MILITIA_TYPE = "Inf_Militia_Austrian_Landwehr"
_ABILITY_TABLE = {
    _LINE_TYPE: ["square_formation"],
    _LIGHT_TYPE: ["light_infantry_behaviour"],
    _MILITIA_TYPE: [],
}


def _infantry(
    alliance: int,
    index: int,
    x: float,
    z: float,
    *,
    men: int = 100,
) -> Unit:
    return Unit(
        alliance=alliance,
        army=1,
        index=index,
        x=x,
        z=z,
        men=men,
        initial_men=100,
        type=UnitType.inf,
        routing=False,
        shattered=False,
        ammo=10,
        bearing=0.0,
    )


def _line_battle() -> tuple[BattleState, AbilityBook]:
    ours = [
        _infantry(2, 3, -40, 0, men=120),
        _infantry(2, 4, -20, 10, men=80),
        _infantry(2, 5, 0, 0, men=100),
        _infantry(2, 6, 20, 5, men=90),
        _infantry(2, 7, 40, 0, men=70),
    ]
    enemy = Unit(
        alliance=1,
        army=1,
        index=1,
        x=0.0,
        z=400.0,
        men=100,
        initial_men=100,
        type=UnitType.inf,
    )
    types = {3: _LINE_TYPE, 4: _LIGHT_TYPE, 5: _LINE_TYPE, 6: _LINE_TYPE, 7: _MILITIA_TYPE}
    return BattleState(tick=4, units=[*ours, enemy]), AbilityBook(_ABILITY_TABLE, types)


def _line_decider(tmp_path: Path, book: AbilityBook) -> CommanderDecider:
    return CommanderDecider(tmp_path / "commander", tmp_path / "run", abilities=book)


def test_line_still_places_units_that_only_got_fire_at_will(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _line_battle()
    expected = {move.unit: move for move in line_moves(state, 2, LineIntent(z=200), book)}
    decider = _line_decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(
        tmp_path,
        4,
        [
            {"action": "line", "z": 200},
            {"action": "fire_at_will", "unit": 3, "on": False},
            {"action": "fire_at_will", "unit": 4, "on": False},
            {"action": "fire_at_will", "unit": 5, "on": False},
            {"action": "fire_at_will", "unit": 6, "on": False},
            {"action": "fire_at_will", "unit": 7, "on": False},
        ],
    )
    sent = decider.decide(state, "ignored")
    groups = [order for order in sent.orders if isinstance(order, GroupMoveIntent)]
    assert len(groups) == 1
    row = {unit for unit in expected if unit != 4}
    assert set(groups[0].units) == row
    moved = {order.unit: order for order in sent.orders if isinstance(order, MoveIntent)}
    assert 4 in moved
    assert moved[4].x == expected[4].x
    assert moved[4].z == 208.0
    toggles = [
        order
        for order in sent.orders
        if isinstance(order, ToggleIntent) and order.action == "fire_at_will"
    ]
    assert {order.unit for order in toggles} == {3, 4, 5, 6, 7}


@pytest.mark.parametrize(
    "override",
    [
        {"action": "move", "unit": 6, "x": 10, "z": 20, "run": False},
        {"action": "attack", "unit": 6, "target": 1, "run": True},
        {"action": "halt", "unit": 6},
        {"action": "release", "unit": 6},
    ],
)
def test_a_movement_order_still_drops_that_unit_line_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, override: dict[str, object]
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _line_battle()
    expected = {move.unit: move for move in line_moves(state, 2, LineIntent(z=200), book)}
    decider = _line_decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(tmp_path, 4, [{"action": "line", "z": 200}, override])
    sent = decider.decide(state, "ignored")
    line_moves_sent = [
        order
        for order in sent.orders
        if isinstance(order, MoveIntent) and order.unit == 6 and order.z == expected[6].z
    ]
    assert line_moves_sent == []
    groups = [order for order in sent.orders if isinstance(order, GroupMoveIntent)]
    row = {unit for unit in expected if unit != 4}
    assert 6 not in row or all(6 not in group.units for group in groups)
    grouped = {unit for group in groups for unit in group.units}
    moved = {order.unit for order in sent.orders if isinstance(order, MoveIntent)}
    assert 4 in moved
    assert (row - {6}) <= (grouped | moved)
    if override["action"] == "move":
        kept = next(
            order for order in sent.orders if isinstance(order, MoveIntent) and order.unit == 6
        )
        assert kept.x == 10
        assert kept.z == 20


def test_a_model_skirmish_toggle_still_wins_over_the_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    state, book = _line_battle()
    decider = _line_decider(tmp_path, book)
    decider.decide(state, "ignored")
    _drop(
        tmp_path,
        4,
        [
            {"action": "line", "z": 200},
            {"action": "skirmish", "unit": 4, "on": False},
        ],
    )
    sent = decider.decide(state, "ignored")
    skirmish = [
        order
        for order in sent.orders
        if isinstance(order, ToggleIntent) and order.action == "skirmish" and order.unit == 4
    ]
    assert not any(order.on for order in skirmish)
    moved = {order.unit: order for order in sent.orders if isinstance(order, MoveIntent)}
    assert moved[4].z == 208.0


def test_reflexes_are_logged_once_and_not_repeated_on_the_next_tick(tmp_path: Path) -> None:
    decider = _decider(tmp_path)
    first = _battle(4).model_copy(
        update={
            "reflexes": [
                Reflex(unit=3, action=ReflexKind.square),
                Reflex(unit=2, action=ReflexKind.face),
            ]
        }
    )
    decider.decide(first, "report")
    logged = [line for line in _lines(tmp_path) if line["kind"] == "reflex"]
    assert logged == [
        {"kind": "reflex", "tick": 4, "unit": 3, "action": "square"},
        {"kind": "reflex", "tick": 4, "unit": 2, "action": "face"},
    ]
    decider.decide(_battle(5), "report")
    later = [line for line in _lines(tmp_path) if line["kind"] == "reflex"]
    assert later == logged
    again = _battle(6).model_copy(update={"reflexes": [Reflex(unit=3, action=ReflexKind.unsquare)]})
    decider.decide(again, "report")
    assert [line for line in _lines(tmp_path) if line["kind"] == "reflex"] == [
        *logged,
        {"kind": "reflex", "tick": 6, "unit": 3, "action": "unsquare"},
    ]
