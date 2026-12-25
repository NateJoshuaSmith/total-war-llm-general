import json
import logging
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import HaltIntent, MoveIntent, ReleaseIntent, ToggleIntent
from tw_general.models.wing import Wing, WingRoster
from tw_general.repositories.wing_roster import WingRosterRepository
from tw_general.services.contact import ContactTrack
from tw_general.services.line_order import LineFront
from tw_general.services.opportunities import opportunities_line
from tw_general.services.report import build_report, label_report
from tw_general.services.situation import situation_line
from tw_general.services.unit_abilities import AbilityBook
from tw_general.services.wing_loops import WingLoops
from tw_general.services.wing_roster import neighbour_edges


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _unit(
    index: int,
    x: float,
    *,
    alliance: int = 2,
    z: float = 0.0,
    men: int = 100,
    kind: UnitType = UnitType.inf,
) -> Unit:
    return Unit(alliance=alliance, army=1, index=index, x=x, z=z, men=men, type=kind)


def _line() -> BattleState:
    return BattleState(
        tick=1,
        units=[
            _unit(1, -100),
            _unit(2, 0),
            _unit(3, 100),
            _unit(4, 0, z=-40),
            _unit(1, 0, alliance=1, z=200, kind=UnitType.cav),
        ],
    )


def _roster() -> WingRoster:
    return WingRoster(
        wings=[
            Wing(name="left", units=[1], intent="Hold the flank"),
            Wing(name="centre", units=[2], intent="Advance"),
            Wing(name="right", units=[3], intent="Press"),
            Wing(name="reserve", units=[4], intent="Wait"),
        ]
    )


def _loops(
    tmp_path: Path,
    *,
    clock: _Clock | None = None,
    silence_s: float = 60,
    abilities: AbilityBook | None = None,
) -> WingLoops:
    loops = WingLoops(
        tmp_path / "commander",
        tmp_path / "run",
        silence_s=silence_s,
        hand_back_s=silence_s * 2,
        clock=clock or _Clock(),
        abilities=abilities,
    )
    loops.prepare()
    return loops


def _save(tmp_path: Path, roster: WingRoster) -> None:
    WingRosterRepository(tmp_path / "commander" / "roster.json").save(roster)


def _read(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def _lines(tmp_path: Path) -> list[dict[str, object]]:
    text = (tmp_path / "run" / "decisions.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def _drop(folder: Path, request_id: int, orders: list[dict[str, object]], plan: str = "") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"request_id": request_id, "plan": plan, "orders": orders}
    (folder / "decision.json").write_text(json.dumps(payload), encoding="utf-8")


def _move(unit: int, x: float = 10, z: float = 0) -> dict[str, object]:
    return {"action": "move", "unit": unit, "x": x, "z": z, "run": True}


def _enemy_front(state: BattleState, our_alliance: int = 2) -> str | None:
    track = ContactTrack()
    front = LineFront()
    track.observe(state, our_alliance, front)
    return track.enemy_front_text(state, our_alliance, front)


def test_no_roster_matches_todays_files(tmp_path: Path) -> None:
    loops = _loops(tmp_path)
    state = BattleState(tick=4, units=[_unit(1, 0), _unit(1, 5, alliance=1)])
    decision = loops.decide(state, "report")
    assert decision.orders == []
    assert decision.note == "commander: waiting"
    folder = tmp_path / "commander"
    body = _read(folder / "request.json")
    assert set(body) == {
        "request_id",
        "written_at",
        "battle_over",
        "report",
        "our_units",
        "enemy_units",
        "plan",
        "last_result",
    }
    expected = label_report(
        build_report(
            state,
            advance="off",
            enemy_front=_enemy_front(state),
            situation=situation_line(state, 2),
            opportunities=opportunities_line(state, 2, situation=situation_line(state, 2)),
        ),
        "report: full",
    )
    assert body["report"] == expected
    assert body["our_units"] == [1]
    assert [path.name for path in folder.iterdir()] == ["request.json"]
    assert _lines(tmp_path) == [
        {"kind": "request", "id": 4, "tick": 4, "report_size": len(expected)}
    ]


def test_a_wing_request_has_its_own_units_and_the_edges(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    book = AbilityBook({"Inf_Line": ("square_formation", "rally")}, {1: "Inf_Line"})
    loops = _loops(tmp_path, abilities=book)
    state = _line()
    roster = _roster()
    _save(tmp_path, roster)
    loops.decide(state, "ignored")

    folder = tmp_path / "commander"
    left = _read(folder / "left" / "request.json")
    owned = {1}
    detail = label_report(
        build_report(
            state,
            abilities=book,
            only_units=owned,
            include_enemies=False,
            situation=situation_line(state, 2),
            opportunities=opportunities_line(state, 2, situation=situation_line(state, 2)),
        ),
        "report: full",
    )
    assert left["wing"] == "left"
    assert left["intent"] == "Hold the flank"
    assert left["report"] == detail
    assert "abilities: square_formation, rally" in str(left["report"])
    assert "a2.1.2" not in str(left["report"])
    assert "\nenemy " not in str(left["report"])
    assert "near " in str(left["report"])
    summary = str(left["summary"])
    assert "a2.1.1" not in summary
    assert "wing centre" in summary
    assert "wing right" in summary
    assert "wing reserve" in summary
    assert summary.splitlines()[-1].endswith(" enemy")
    assert left["neighbours"] == neighbour_edges(roster, state, "left", 2)
    assert left["our_units"] == [1]
    assert left["enemy_units"] == [1]
    general = _read(folder / "request.json")
    assert "wing" not in general
    assert general["report"] == label_report(
        build_report(
            state,
            abilities=book,
            advance="off",
            situation=situation_line(state, 2),
            opportunities=opportunities_line(state, 2, situation=situation_line(state, 2)),
        ),
        "report: full",
    )
    assert general["our_units"] == [1, 2, 3, 4]
    wings = {line["wing"] for line in _lines(tmp_path)}
    assert wings == {"general", "left", "centre", "right", "reserve"}
    assert "wings: left, centre, right, reserve" in caplog.text


def test_a_wing_order_for_someone_elses_unit_is_refused(tmp_path: Path) -> None:
    loops = _loops(tmp_path)
    state = BattleState(tick=1, units=[_unit(1, 0), _unit(2, 10), _unit(7, 40)])
    _save(
        tmp_path,
        WingRoster(
            wings=[
                Wing(name="left", units=[1], intent="Hold"),
                Wing(name="right", units=[7], intent="Press"),
            ]
        ),
    )
    loops.decide(state, "r")
    _drop(tmp_path / "commander" / "left", 1, [_move(7), _move(2, x=3)])
    decision = loops.decide(BattleState(tick=2, units=state.units), "r")
    assert decision.orders == []
    result = _read(tmp_path / "commander" / "left" / "result.json")
    assert result["accepted"] == []
    assert [item["reason"] for item in result["rejected"]] == [
        "unit 7: owned by wing right",
        "unit 2: owned by the general",
    ]


def test_the_general_overrides_a_wing_and_one_movement_order_is_kept(tmp_path: Path) -> None:
    loops = _loops(tmp_path)
    units = [_unit(1, -20), _unit(2, 0), _unit(7, 40), _unit(1, 0, alliance=1, z=140)]
    _save(
        tmp_path,
        WingRoster(
            wings=[
                Wing(name="left", units=[1], intent="Hold"),
                Wing(name="right", units=[7], intent="Press"),
            ]
        ),
    )
    waiting = loops.decide(BattleState(tick=1, units=units), "r")
    assert waiting.note == "commander: waiting"
    commander = tmp_path / "commander"
    _drop(commander / "left", 1, [_move(1, x=5, z=5)])
    sent = loops.decide(BattleState(tick=2, units=units), "r")
    assert sent.note == "wings: 1 orders"
    assert sent.orders == [MoveIntent(unit=1, x=5, z=5, run=True)]

    _drop(
        commander,
        2,
        [{"action": "halt", "unit": 1}, _move(2, x=3, z=4)],
        plan="Take the hill",
    )
    _drop(
        commander / "left",
        2,
        [_move(1, x=9, z=9), {"action": "fire_at_will", "unit": 1, "on": False}],
    )
    _drop(
        commander / "right",
        2,
        [_move(7, x=50, z=0), {"action": "fire_at_will", "unit": 7, "on": False}],
    )
    merged = loops.decide(BattleState(tick=3, units=units), "r")
    assert merged.plan == "Take the hill"
    assert merged.note == "Take the hill"
    assert merged.orders == [
        HaltIntent(unit=1),
        MoveIntent(unit=2, x=3, z=4, run=True),
        MoveIntent(unit=7, x=50, z=0, run=True),
        ToggleIntent(action="fire_at_will", unit=7, on=False),
    ]


def test_a_silent_wing_keeps_its_orders_then_returns_them(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    clock = _Clock()
    loops = _loops(tmp_path, clock=clock)
    units = [_unit(1, 0), _unit(2, 10)]
    _save(tmp_path, WingRoster(wings=[Wing(name="left", units=[1, 2], intent="Hold")]))
    loops.decide(BattleState(tick=1, units=units), "r")
    clock.now = 1
    _drop(tmp_path / "commander" / "left", 1, [_move(1)], plan="Hold")
    assert loops.decide(BattleState(tick=2, units=units), "r").orders == [
        MoveIntent(unit=1, x=10, z=0, run=True)
    ]

    clock.now = 61
    kept = loops.decide(BattleState(tick=3, units=units), "r")
    assert kept.orders == []
    assert WingRosterRepository(tmp_path / "commander" / "roster.json").load().units_of("left") == [
        1,
        2,
    ]
    clock.now = 120
    assert loops.decide(BattleState(tick=4, units=units), "r").orders == []
    assert WingRosterRepository(tmp_path / "commander" / "roster.json").load().owner(1) == "left"

    clock.now = 121
    handed = loops.decide(BattleState(tick=5, units=units), "r")
    assert handed.orders == []
    saved = WingRosterRepository(tmp_path / "commander" / "roster.json").load()
    assert saved.units_of("left") == []
    assert saved.intent_of("left") == "Hold"
    assert saved.owner(1) == "general"
    assert "returned" not in _read(tmp_path / "commander" / "request.json")

    clock.now = 122
    loops.decide(BattleState(tick=6, units=units), "r")
    body = _read(tmp_path / "commander" / "request.json")
    sentence = "Wing left was silent for 120 s. Units 1, 2 are yours again."
    assert body["returned"] == [sentence]
    assert sentence in str(body["report"])
    assert caplog.text.count("wing left silent: units keep their orders") == 1
    assert "wing left silent: 2 units handed to the general" in caplog.text
    assert "general silent:" not in caplog.text


def test_a_quiet_general_releases_only_the_units_he_still_owns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    clock = _Clock()
    loops = _loops(tmp_path, clock=clock)
    units = [_unit(1, -10), _unit(2, 0), _unit(3, 10)]
    _save(tmp_path, WingRoster(wings=[Wing(name="left", units=[1, 2], intent="Hold")]))
    loops.decide(BattleState(tick=1, units=units), "r")
    clock.now = 1
    _drop(
        tmp_path / "commander",
        1,
        [_move(1), _move(2), _move(3)],
        plan="Hold the line",
    )
    ordered = loops.decide(BattleState(tick=2, units=units), "r")
    assert [order.unit for order in ordered.orders] == [1, 2, 3]

    clock.now = 61
    assert loops.decide(BattleState(tick=3, units=units), "r").orders == []
    assert "general silent:" not in caplog.text

    clock.now = 121
    released = loops.decide(BattleState(tick=4, units=units), "r")
    assert released.orders == [ReleaseIntent(unit=3)]
    assert "general silent: 1 units handed to the game AI" in caplog.text

    clock.now = 180
    assert loops.decide(BattleState(tick=5, units=units), "r").orders == []


def test_a_full_batch_tells_the_wing_which_orders_were_left_out(tmp_path: Path) -> None:
    loops = _loops(tmp_path)
    units = [_unit(index, float(index)) for index in range(1, 21)]
    _save(
        tmp_path,
        WingRoster(
            wings=[
                Wing(name="left", units=list(range(1, 11)), intent="Hold"),
                Wing(name="right", units=list(range(11, 16)), intent="Press"),
            ]
        ),
    )
    loops.decide(BattleState(tick=1, units=units), "r")
    commander = tmp_path / "commander"
    _drop(commander, 1, [_move(unit) for unit in range(16, 21)], plan="Hold")
    left_orders: list[dict[str, object]] = []
    for unit in range(1, 11):
        left_orders.append(_move(unit, x=float(unit)))
        left_orders.append({"action": "fire_at_will", "unit": unit, "on": False})
    right_orders = [_move(unit, x=float(unit)) for unit in range(11, 16)]
    right_orders += [
        {"action": "fire_at_will", "unit": unit, "on": False} for unit in range(11, 16)
    ]
    _drop(commander / "left", 1, left_orders)
    _drop(commander / "right", 1, right_orders)

    merged = loops.decide(BattleState(tick=2, units=units), "r")
    assert len(merged.orders) == 30
    assert merged.orders[-5:] == [
        MoveIntent(unit=unit, x=float(unit), z=0, run=True) for unit in range(11, 16)
    ]
    assert not any(isinstance(order, ToggleIntent) and order.unit >= 11 for order in merged.orders)

    loops.decide(BattleState(tick=3, units=units), "r")
    right = _read(commander / "right" / "result.json")
    assert right["accepted"] == [
        {"action": "move", "unit": unit, "x": float(unit), "z": 0.0, "run": True}
        for unit in range(11, 16)
    ]
    assert right["rejected"] == [
        {
            "order": {"action": "fire_at_will", "unit": unit, "on": False},
            "reason": "batch full",
        }
        for unit in range(11, 16)
    ]
    request = _read(commander / "right" / "request.json")
    assert request["last_result"] == right
    left = _read(commander / "left" / "result.json")
    assert left["rejected"] == []
