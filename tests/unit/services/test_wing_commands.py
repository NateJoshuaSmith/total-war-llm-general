import json
import logging
from pathlib import Path

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import MoveIntent
from tw_general.models.wing import Wing, WingRoster
from tw_general.repositories.orders_file import OrdersFileRepository
from tw_general.repositories.state_file import StateFileRepository
from tw_general.repositories.wing_roster import WingRosterRepository
from tw_general.services.bridge_service import BridgeService
from tw_general.services.order_service import OrderService
from tw_general.services.wing_loops import WingLoops


def _unit(
    index: int,
    x: float,
    *,
    alliance: int = 2,
    z: float = 0.0,
    men: int = 100,
    initial: int | None = 100,
) -> Unit:
    return Unit(
        alliance=alliance,
        army=1,
        index=index,
        x=x,
        z=z,
        men=men,
        initial_men=initial,
        type=UnitType.inf,
    )


def _state(tick: int, *units: Unit) -> BattleState:
    return BattleState(tick=tick, units=list(units))


def _loops(tmp_path: Path) -> WingLoops:
    loops = WingLoops(tmp_path / "commander", tmp_path / "run")
    loops.prepare()
    return loops


def _save(tmp_path: Path, roster: WingRoster) -> None:
    WingRosterRepository(tmp_path / "commander" / "roster.json").save(roster)


def _read(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def _drop(folder: Path, request_id: int, orders: list[dict[str, object]], plan: str = "") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": request_id, "plan": plan, "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _lines(tmp_path: Path) -> list[dict[str, object]]:
    text = (tmp_path / "run" / "decisions.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def _roster() -> WingRoster:
    return WingRoster(
        wings=[
            Wing(name="left", units=[1], intent="Hold"),
            Wing(name="right", units=[2], intent="Press"),
        ]
    )


def test_assign_and_intent_are_accepted_and_shown(tmp_path: Path) -> None:
    loops = _loops(tmp_path)
    units = [_unit(1, -100), _unit(2, 0), _unit(3, 100), _unit(4, 40)]
    _save(tmp_path, _roster())
    loops.decide(_state(1, *units), "report")
    _drop(
        tmp_path / "commander",
        1,
        [
            {"action": "assign", "wing": "left", "units": [3, 4]},
            {
                "action": "intent",
                "wing": "left",
                "text": "hold z=250 west of x=-100, protect the guns, square if cavalry comes",
            },
        ],
        plan="Give the left more men",
    )
    decision = loops.decide(_state(2, *units), "report")
    assert decision.orders == []
    assert decision.note == "Give the left more men"
    result = _read(tmp_path / "commander" / "result.json")
    assert result["accepted"] == [
        {"action": "assign", "wing": "left", "units": [3, 4]},
        {
            "action": "intent",
            "wing": "left",
            "text": "hold z=250 west of x=-100, protect the guns, square if cavalry comes",
        },
    ]
    assert result["rejected"] == []
    saved = WingRosterRepository(tmp_path / "commander" / "roster.json").load()
    assert saved.units_of("left") == [1, 3, 4]
    assert saved.intent_of("left").startswith("hold z=250")
    general = _read(tmp_path / "commander" / "request.json")
    assert general["roster"] == [
        {
            "name": "left",
            "units": [1, 3, 4],
            "intent": "hold z=250 west of x=-100, protect the guns, square if cavalry comes",
        },
        {"name": "right", "units": [2], "intent": "Press"},
    ]
    summaries = general["wing_summaries"]
    assert isinstance(summaries, list)
    assert summaries[0] == "left: men 300/300 at (13,0); plan: (none)"
    assert summaries[1] == "right: men 100/100 at (0,0); plan: (none)"
    left = _read(tmp_path / "commander" / "left" / "request.json")
    assert left["intent"] == (
        "hold z=250 west of x=-100, protect the guns, square if cavalry comes"
    )
    assert left["our_units"] == [1, 3, 4]
    logged = [
        line
        for line in _lines(tmp_path)
        if line["kind"] == "decision" and line["wing"] == "general"
    ]
    assert logged[0]["accepted"] == result["accepted"]


def test_assign_says_which_units_moved_and_refuses_dead_or_unknown(tmp_path: Path) -> None:
    loops = _loops(tmp_path)
    units = [_unit(1, -100), _unit(3, 40), _unit(9, 10, men=0)]
    _save(tmp_path, WingRoster(wings=[Wing(name="left", units=[1], intent="Hold")]))
    loops.decide(_state(1, *units), "report")
    _drop(
        tmp_path / "commander",
        1,
        [{"action": "assign", "wing": "left", "units": [3, 9, 8]}],
    )
    loops.decide(_state(2, *units), "report")
    result = _read(tmp_path / "commander" / "result.json")
    assert result["accepted"] == [{"action": "assign", "wing": "left", "units": [3]}]
    assert [item["reason"] for item in result["rejected"]] == [
        "unit 9: dead",
        "unit 8: no such unit (we have 3)",
    ]
    saved = WingRosterRepository(tmp_path / "commander" / "roster.json").load()
    assert saved.units_of("left") == [1, 3]
    assert saved.owner(9) == "general"


def test_assign_to_general_takes_the_units_back(tmp_path: Path) -> None:
    loops = _loops(tmp_path)
    units = [_unit(1, -100), _unit(2, 0)]
    _save(tmp_path, _roster())
    loops.decide(_state(1, *units), "report")
    _drop(tmp_path / "commander", 1, [{"action": "assign", "wing": "general", "units": [1]}])
    loops.decide(_state(2, *units), "report")
    result = _read(tmp_path / "commander" / "result.json")
    assert result["accepted"] == [{"action": "assign", "wing": "general", "units": [1]}]
    saved = WingRosterRepository(tmp_path / "commander" / "roster.json").load()
    assert saved.owner(1) == "general"
    assert saved.units_of("left") == []


def test_a_wing_cannot_assign_or_set_intent(tmp_path: Path) -> None:
    loops = _loops(tmp_path)
    units = [_unit(1, -100), _unit(2, 0), _unit(3, 40)]
    _save(tmp_path, _roster())
    loops.decide(_state(1, *units), "report")
    _drop(
        tmp_path / "commander" / "left",
        1,
        [
            {"action": "assign", "wing": "left", "units": [3]},
            {"action": "intent", "wing": "left", "text": "Charge"},
            {"action": "move", "unit": 1, "x": 5, "z": 0, "run": True},
        ],
    )
    decision = loops.decide(_state(2, *units), "report")
    assert decision.orders == [MoveIntent(unit=1, x=5, z=0, run=True)]
    result = _read(tmp_path / "commander" / "left" / "result.json")
    assert result["accepted"] == [{"action": "move", "unit": 1, "x": 5.0, "z": 0.0, "run": True}]
    assert [item["reason"] for item in result["rejected"]] == [
        "only the general can assign units",
        "only the general can set a wing's intent",
    ]
    saved = WingRosterRepository(tmp_path / "commander" / "roster.json").load()
    assert saved.units_of("left") == [1]
    assert saved.intent_of("left") == "Hold"


def test_the_general_sees_a_wings_last_plan(tmp_path: Path) -> None:
    loops = _loops(tmp_path)
    units = [_unit(1, -100), _unit(2, 0)]
    _save(tmp_path, _roster())
    loops.decide(_state(1, *units), "report")
    _drop(
        tmp_path / "commander" / "left",
        1,
        [{"action": "halt", "unit": 1}],
        plan="Hold the guns",
    )
    loops.decide(_state(2, *units), "report")
    loops.decide(_state(3, *units), "report")
    general = _read(tmp_path / "commander" / "request.json")
    summaries = general["wing_summaries"]
    assert isinstance(summaries, list)
    assert summaries[0] == "left: men 100/100 at (-100,0); plan: Hold the guns"


def test_command_orders_never_reach_the_orders_file(tmp_path: Path) -> None:
    state_path = tmp_path / "state.txt"
    orders_path = tmp_path / "orders.txt"
    loops = WingLoops(tmp_path / "commander", tmp_path / "run")
    loops.prepare()
    bridge = BridgeService(
        StateFileRepository(state_path),
        OrderService(OrdersFileRepository(orders_path), clock=lambda: 1000),
        loops,
        logging.getLogger("test-wing-commands"),
    )
    _save(tmp_path, WingRoster(wings=[Wing(name="left", units=[1], intent="Hold")]))
    state_path.write_text(_state_text(1), encoding="ascii")
    bridge.tick()
    _drop(
        tmp_path / "commander",
        1,
        [
            {"action": "assign", "wing": "left", "units": [3]},
            {"action": "intent", "wing": "left", "text": "Hold the guns"},
            {"action": "move", "unit": 1, "x": 12, "z": -4, "run": True},
        ],
        plan="Shift the left",
    )
    state_path.write_text(_state_text(2), encoding="ascii")
    bridge.tick()
    text = orders_path.read_text(encoding="ascii")
    assert "unit=1" in text
    assert "x=12" in text
    assert "assign" not in text
    assert "intent" not in text
    saved = WingRosterRepository(tmp_path / "commander" / "roster.json").load()
    assert saved.units_of("left") == [1, 3]
    assert saved.intent_of("left") == "Hold the guns"


def _state_text(tick: int) -> str:
    return "\n".join(
        [
            f"tick={tick}",
            "u=2,1,1,-100.0,0.0,100,100,0.0,inf,0,0,0",
            "u=2,1,3,40.0,0.0,100,100,0.0,inf,0,0,0",
            "u=1,1,1,0.0,200.0,100,100,0.0,cav,0,0,0",
            "end",
            "",
        ]
    )
