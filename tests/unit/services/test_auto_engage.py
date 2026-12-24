import json
import math
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.models.decision import MoveIntent
from tw_general.repositories.commander_files import CommanderFiles
from tw_general.repositories.playbook import PlaybookRepository
from tw_general.services.auto_engage import (
    AUTO_ENGAGE_M,
    STAND_OFF_M,
    STAND_OFF_WIDTH_M,
    auto_engage_orders,
)
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.commander_tool import CommanderTool
from tw_general.services.report import IDLE_AFTER_TICKS, distance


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


def _facing(x: float, z: float, target_x: float, target_z: float) -> float:
    degrees = math.degrees(math.atan2(target_x - x, target_z - z))
    if degrees < 0.0:
        degrees += 360.0
    return degrees


def _stand_off(unit: int, ours: Unit, target: Unit) -> MoveIntent:
    gap = distance(ours.x, ours.z, target.x, target.z)
    x = target.x + STAND_OFF_M * (ours.x - target.x) / gap
    z = target.z + STAND_OFF_M * (ours.z - target.z) / gap
    return MoveIntent(
        unit=unit,
        x=x,
        z=z,
        run=False,
        angle=_facing(x, z, target.x, target.z),
        width=STAND_OFF_WIDTH_M,
    )


def test_idle_infantry_walks_to_musket_range_of_the_nearest_enemy() -> None:
    ours = _unit(2, 1, 0, 0)
    gun_target = _unit(1, 1, 0, 40, kind=UnitType.art)
    far_inf = _unit(1, 2, 0, 180)
    near_cav = _unit(1, 3, 150, 0, kind=UnitType.cav)
    orders = auto_engage_orders(
        _state(20, ours, gun_target, far_inf, near_cav),
        2,
        _ids(ours),
        squared=(),
        moved=(),
    )
    assert orders == [_stand_off(1, ours, near_cav)]


def test_stand_off_is_85m_from_the_target_and_faces_it() -> None:
    ours = _unit(2, 1, 0, 0)
    enemy = _unit(1, 1, 20, 120)
    orders = auto_engage_orders(_state(20, ours, enemy), 2, _ids(ours), (), ())
    assert len(orders) == 1
    order = orders[0]
    assert order.run is False
    assert order.width == STAND_OFF_WIDTH_M
    assert distance(order.x, order.z, enemy.x, enemy.z) == pytest.approx(STAND_OFF_M)
    assert order.angle == pytest.approx(_facing(order.x, order.z, enemy.x, enemy.z))
    along_x = order.x - enemy.x
    along_z = order.z - enemy.z
    unit_x = ours.x - enemy.x
    unit_z = ours.z - enemy.z
    assert along_x * unit_z == pytest.approx(along_z * unit_x)
    assert along_x * unit_x + along_z * unit_z > 0


def test_no_order_when_already_within_95m() -> None:
    ours = _unit(2, 1, 0, 0)
    at_hold = _unit(1, 1, 0, 95)
    inside = _unit(1, 2, 0, 80)
    just_over = _unit(1, 3, 0, 96)
    assert auto_engage_orders(_state(20, ours, at_hold), 2, _ids(ours), (), ()) == []
    assert auto_engage_orders(_state(20, ours, inside), 2, _ids(ours), (), ()) == []
    orders = auto_engage_orders(_state(20, ours, just_over), 2, _ids(ours), (), ())
    assert orders == [_stand_off(1, ours, just_over)]


def test_idle_infantry_beyond_150m_stays_put() -> None:
    ours = _unit(2, 1, 0, 0)
    just_over = _unit(1, 1, 0, AUTO_ENGAGE_M + 1)
    old_range = _unit(1, 2, 0, 200)
    assert AUTO_ENGAGE_M == 150.0
    assert auto_engage_orders(_state(20, ours, just_over), 2, _ids(ours), (), ()) == []
    assert auto_engage_orders(_state(20, ours, old_range), 2, _ids(ours), (), ()) == []


def test_idle_infantry_at_150m_still_steps_to_musket_range() -> None:
    ours = _unit(2, 1, 0, 0)
    enemy = _unit(1, 1, 0, AUTO_ENGAGE_M)
    orders = auto_engage_orders(_state(20, ours, enemy), 2, _ids(ours), (), ())
    assert orders == [_stand_off(1, ours, enemy)]


def test_gun_cavalry_square_own_order_and_far_enemy_get_nothing() -> None:
    infantry = _unit(2, 1, 0, 0)
    gun = _unit(2, 2, 80, 0, kind=UnitType.art)
    horse = _unit(2, 3, 160, 0, kind=UnitType.cav)
    squared = _unit(2, 4, 240, 0)
    ordered = _unit(2, 5, 320, 0)
    far = _unit(2, 8, 0, 900)
    enemy = _unit(1, 1, 0, 140)
    far_enemy = _unit(1, 2, 0, 1400)
    state = _state(20, infantry, gun, horse, squared, ordered, far, enemy, far_enemy)
    idle = _ids(infantry, gun, horse, squared, ordered, far)
    assert auto_engage_orders(state, 2, _ids(gun), (), ()) == []
    assert auto_engage_orders(state, 2, _ids(horse), (), ()) == []
    assert auto_engage_orders(state, 2, _ids(squared), squared={4}, moved=()) == []
    assert auto_engage_orders(state, 2, _ids(ordered), (), moved={5}) == []
    assert auto_engage_orders(state, 2, _ids(far), (), ()) == []
    assert auto_engage_orders(state, 2, idle, squared={4}, moved={5}) == [
        _stand_off(1, infantry, enemy)
    ]


def test_auto_engage_never_picks_a_gun() -> None:
    ours = _unit(2, 1, 0, 0)
    near_gun = _unit(1, 1, 0, 40, kind=UnitType.art)
    far_inf = _unit(1, 2, 0, 140)
    assert auto_engage_orders(_state(20, ours, near_gun), 2, _ids(ours), (), ()) == []
    orders = auto_engage_orders(_state(20, ours, near_gun, far_inf), 2, _ids(ours), (), ())
    assert orders == [_stand_off(1, ours, far_inf)]


def test_idle_infantry_near_a_gun_is_auto_engaged() -> None:
    ours = _unit(2, 1, 0, 0)
    gun = _unit(2, 2, 0, 40, kind=UnitType.art)
    enemy = _unit(1, 1, 0, 140)
    orders = auto_engage_orders(_state(20, ours, gun, enemy), 2, _ids(ours), (), ())
    assert orders == [_stand_off(1, ours, enemy)]


def test_at_most_two_auto_engaged_units_share_a_target() -> None:
    a = _unit(2, 1, 0, 0)
    b = _unit(2, 2, 10, 0)
    c = _unit(2, 3, 20, 0)
    near = _unit(1, 1, 0, 140)
    other = _unit(1, 2, 140, 80)
    orders = auto_engage_orders(_state(20, a, b, c, near, other), 2, _ids(a, b, c), (), ())
    assert orders == [
        _stand_off(1, a, near),
        _stand_off(2, b, near),
        _stand_off(3, c, other),
    ]


def test_at_most_three_auto_engage_orders_per_decision() -> None:
    ours = [_unit(2, index, index * 20, 0) for index in range(1, 5)]
    enemies = [_unit(1, index, index * 20, 140) for index in range(1, 5)]
    orders = auto_engage_orders(_state(20, *ours, *enemies), 2, _ids(*ours), (), ())
    assert len(orders) == 3
    assert [order.unit for order in orders] == [1, 2, 3]
    assert all(isinstance(order, MoveIntent) and order.run is False for order in orders)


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
    expected = _stand_off(1, ours, enemy).model_copy(update={"run": True})
    decider = _idle_battle(tmp_path, ours, enemy)
    _drop(tmp_path, IDLE_AFTER_TICKS, [])
    sent = decider.decide(_state(IDLE_AFTER_TICKS + 1, ours, enemy), "ignored")
    assert sent.orders == [expected]
    accepted = _result(tmp_path)["accepted"]
    assert accepted == [
        {
            "action": "move",
            "unit": 1,
            "x": expected.x,
            "z": expected.z,
            "run": True,
            "angle": expected.angle,
            "width": expected.width,
            "mark": "auto-engage",
        }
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
    toggles = [{"action": "fire_at_will", "unit": 1, "on": False} for _ in range(30)]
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
                    "action": "move",
                    "unit": 1,
                    "x": 0,
                    "z": 65,
                    "run": False,
                    "angle": 0,
                    "width": 90,
                    "mark": "auto-engage",
                }
            ],
            "rejected": [],
        },
    }
    (folder / "request.json").write_text(json.dumps(payload), encoding="utf-8")
    code, text = tool.wait(0)
    assert code == 0
    assert "accepted: move unit 1: auto-engage" in text
