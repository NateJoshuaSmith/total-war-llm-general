import json
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.models.decision import AttackIntent
from tw_general.repositories.commander_files import CommanderFiles
from tw_general.repositories.playbook import PlaybookRepository
from tw_general.services.auto_engage import auto_engage_orders
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.commander_tool import CommanderTool
from tw_general.services.report import IDLE_AFTER_TICKS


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


def _state(tick: int, *units: Unit, reflexes: list[Reflex] | None = None) -> BattleState:
    return BattleState(tick=tick, units=list(units), reflexes=reflexes or [])


def _ids(*units: Unit) -> frozenset[str]:
    return frozenset(f"a{unit.alliance}.{unit.army}.{unit.index}" for unit in units)


def test_idle_infantry_attacks_the_nearest_enemy_infantry_or_cavalry() -> None:
    ours = _unit(2, 1, 0, 0)
    gun_target = _unit(1, 1, 0, 40, kind=UnitType.art)
    far_inf = _unit(1, 2, 0, 180)
    near_cav = _unit(1, 3, 30, 0, kind=UnitType.cav)
    orders = auto_engage_orders(
        _state(20, ours, gun_target, far_inf, near_cav),
        2,
        _ids(ours),
        squared=(),
        moved=(),
    )
    assert orders == [AttackIntent(unit=1, target=3, run=True)]


def test_gun_cavalry_square_own_order_and_far_enemy_get_nothing() -> None:
    infantry = _unit(2, 1, 0, 0)
    gun = _unit(2, 2, 80, 0, kind=UnitType.art)
    horse = _unit(2, 3, 160, 0, kind=UnitType.cav)
    squared = _unit(2, 4, 240, 0)
    ordered = _unit(2, 5, 320, 0)
    guard = _unit(2, 6, 0, 50)
    near_gun = _unit(2, 7, 0, 90, kind=UnitType.art)
    far = _unit(2, 8, 0, 900)
    enemy = _unit(1, 1, 0, 200)
    far_enemy = _unit(1, 2, 0, 1400)
    state = _state(
        20, infantry, gun, horse, squared, ordered, guard, near_gun, far, enemy, far_enemy
    )
    idle = _ids(infantry, gun, horse, squared, ordered, guard, far)
    assert auto_engage_orders(state, 2, _ids(gun), (), ()) == []
    assert auto_engage_orders(state, 2, _ids(horse), (), ()) == []
    assert auto_engage_orders(state, 2, _ids(squared), squared={4}, moved=()) == []
    assert auto_engage_orders(state, 2, _ids(ordered), (), moved={5}) == []
    assert auto_engage_orders(state, 2, _ids(guard), (), ()) == []
    assert auto_engage_orders(state, 2, _ids(far), (), ()) == []
    assert auto_engage_orders(state, 2, idle, squared={4}, moved={5}) == [
        AttackIntent(unit=1, target=1, run=True)
    ]


def test_at_most_two_auto_engaged_units_share_a_target() -> None:
    a = _unit(2, 1, 0, 0)
    b = _unit(2, 2, 10, 0)
    c = _unit(2, 3, 20, 0)
    near = _unit(1, 1, 0, 80)
    other = _unit(1, 2, 200, 80)
    orders = auto_engage_orders(_state(20, a, b, c, near, other), 2, _ids(a, b, c), (), ())
    assert orders == [
        AttackIntent(unit=1, target=1, run=True),
        AttackIntent(unit=2, target=1, run=True),
        AttackIntent(unit=3, target=2, run=True),
    ]


def test_at_most_three_auto_engage_orders_per_decision() -> None:
    ours = [_unit(2, index, index * 20, 0) for index in range(1, 5)]
    enemies = [_unit(1, index, index * 20, 80) for index in range(1, 5)]
    orders = auto_engage_orders(_state(20, *ours, *enemies), 2, _ids(*ours), (), ())
    assert len(orders) == 3
    assert [order.unit for order in orders] == [1, 2, 3]


def _decider(tmp_path: Path) -> CommanderDecider:
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", full_report_every=100)
    decider.prepare()
    return decider


def _drop(tmp_path: Path, request_id: int, orders: list[dict[str, object]]) -> None:
    folder = tmp_path / "commander"
    payload = {"request_id": request_id, "plan": "Hold", "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _idle_battle(tmp_path: Path, *units: Unit) -> CommanderDecider:
    decider = _decider(tmp_path)
    for tick in range(1, IDLE_AFTER_TICKS + 1):
        decider.decide(_state(tick, *units), "ignored")
    return decider


def _result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "commander" / "result.json").read_text(encoding="utf-8"))


def _log(tmp_path: Path) -> list[dict[str, object]]:
    text = (tmp_path / "run" / "decisions.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_a_hold_sends_idle_infantry_in_and_marks_the_log(tmp_path: Path) -> None:
    ours = _unit(2, 1, 0, 0)
    enemy = _unit(1, 1, 0, 150)
    decider = _idle_battle(tmp_path, ours, enemy)
    _drop(tmp_path, IDLE_AFTER_TICKS, [])
    sent = decider.decide(_state(IDLE_AFTER_TICKS + 1, ours, enemy), "ignored")
    assert sent.orders == [AttackIntent(unit=1, target=1, run=True)]
    accepted = _result(tmp_path)["accepted"]
    assert accepted == [
        {"action": "attack", "unit": 1, "target": 1, "run": True, "mark": "auto-engage"}
    ]
    logged = [line for line in _log(tmp_path) if line["kind"] == "decision"][-1]
    assert logged["accepted"] == accepted
    later = decider.decide(_state(IDLE_AFTER_TICKS + 2, ours, enemy), "ignored")
    assert later.orders == []
    report = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))
    assert "idle: a2.1.1" not in str(report["report"])
    assert report["last_result"]["accepted"][0]["mark"] == "auto-engage"


def test_the_switch_turns_auto_engage_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWLLM_AUTO_ENGAGE", "0")
    ours = _unit(2, 1, 0, 0)
    enemy = _unit(1, 1, 0, 150)
    decider = _idle_battle(tmp_path, ours, enemy)
    _drop(tmp_path, IDLE_AFTER_TICKS, [])
    sent = decider.decide(_state(IDLE_AFTER_TICKS + 1, ours, enemy), "ignored")
    assert sent.orders == []
    assert _result(tmp_path)["accepted"] == []


def test_a_squared_unit_is_not_auto_engaged(tmp_path: Path) -> None:
    ours = _unit(2, 1, 0, 0)
    enemy = _unit(1, 1, 0, 150)
    square = [Reflex(unit=1, action=ReflexKind.square)]
    decider = _decider(tmp_path)
    for tick in range(1, IDLE_AFTER_TICKS + 1):
        decider.decide(_state(tick, ours, enemy, reflexes=square), "ignored")
    _drop(tmp_path, IDLE_AFTER_TICKS, [])
    sent = decider.decide(_state(IDLE_AFTER_TICKS + 1, ours, enemy, reflexes=square), "ignored")
    assert sent.orders == []


def test_a_rejected_auto_engage_is_marked_in_the_result(tmp_path: Path) -> None:
    ours = _unit(2, 1, 0, 0)
    enemy = _unit(1, 1, 0, 150)
    decider = _idle_battle(tmp_path, ours, enemy)
    toggles = [{"action": "fire_at_will", "unit": 1, "on": True} for _ in range(30)]
    _drop(tmp_path, IDLE_AFTER_TICKS, toggles)
    sent = decider.decide(_state(IDLE_AFTER_TICKS + 1, ours, enemy), "ignored")
    assert all(order.action == "fire_at_will" for order in sent.orders)
    rejected = _result(tmp_path)["rejected"]
    assert rejected
    assert rejected[-1]["order"]["mark"] == "auto-engage"
    assert str(rejected[-1]["reason"]).startswith("auto-engage:")


def test_wait_prints_an_auto_engage_order(tmp_path: Path) -> None:
    folder = tmp_path / "commander"
    folder.mkdir()
    book = tmp_path / "playbook.md"
    book.write_text("keep the line\n", encoding="utf-8")
    tool = CommanderTool(CommanderFiles(folder), PlaybookRepository(book))
    payload = {
        "request_id": 5,
        "battle_over": False,
        "report": "tick 5\n",
        "plan": "Hold",
        "last_result": {
            "request_id": 4,
            "accepted": [
                {
                    "action": "attack",
                    "unit": 1,
                    "target": 2,
                    "run": True,
                    "mark": "auto-engage",
                }
            ],
            "rejected": [],
        },
    }
    (folder / "request.json").write_text(json.dumps(payload), encoding="utf-8")
    code, text = tool.wait(0)
    assert code == 0
    assert "accepted: attack unit 1: auto-engage" in text
