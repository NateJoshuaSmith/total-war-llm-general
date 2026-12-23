import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.models.decision import (
    AttackIntent,
    CameraIntent,
    DetachIntent,
    GroupMoveIntent,
    HaltIntent,
    LineAdvanceIntent,
    LineIntent,
    LineWheelIntent,
    MoveIntent,
    RejoinIntent,
    ReleaseIntent,
    ToggleIntent,
)
from tw_general.models.scenario import (
    ArrivedTogetherCheck,
    CloserCheck,
    CountCheck,
    FacingCheck,
    LineOrderCheck,
    LineSlotsCheck,
    MinGapCheck,
    MovedCheck,
    OrdersStep,
    OrderStep,
    PaceCheck,
    ReflexFaceStep,
    Scenario,
    ScenarioProgress,
    SpeedStep,
    parse_unit_id,
)
from tw_general.repositories.run_files import ScenarioRepository
from tw_general.services.scenario_checks import (
    evaluate,
    evaluate_line_order,
    evaluate_line_slots,
    evaluate_min_gap,
    evaluate_pace,
    expected_slots,
    slot_gaps,
)
from tw_general.services.scenario_decider import ScenarioDecider
from tw_general.services.unit_abilities import AbilityBook

SCENARIOS = Path(__file__).resolve().parents[3] / "eval" / "scenarios"


def _state(
    tick: int, ours: tuple[float, float], men: int = 160, ammo: int | None = 30
) -> BattleState:
    return BattleState(
        tick=tick,
        units=[
            Unit(alliance=2, army=1, index=1, x=ours[0], z=ours[1], men=men, ammo=ammo),
            Unit(alliance=1, army=1, index=4, x=0.0, z=400.0, men=160),
        ],
    )


# -- format -----------------------------------------------------------------


@pytest.mark.parametrize("path", sorted(SCENARIOS.glob("*.json")), ids=lambda p: p.stem)
def test_every_scenario_file_loads_and_is_named_after_its_file(path: Path) -> None:
    scenario = ScenarioRepository(SCENARIOS).read(path.stem)
    assert scenario.name == path.stem


def test_unit_ids_follow_the_report() -> None:
    assert parse_unit_id("a2.1.13") == (2, 1, 13)
    with pytest.raises(ValueError):
        parse_unit_id("2.1.1")


def test_unknown_step_or_order_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Scenario.model_validate({"name": "x", "steps": [{"fly": 1}]})
    with pytest.raises(ValidationError):
        Scenario.model_validate({"name": "x", "steps": [{"order": {"action": "fly", "unit": 1}}]})
    with pytest.raises(ValidationError):
        Scenario.model_validate({"name": "x", "steps": [{"check": "moved", "unit": "general"}]})
    with pytest.raises(ValidationError):
        Scenario.model_validate(
            {"name": "x", "steps": [{"check": "min_gap", "units": ["a2.1.3", "a2.1.5"]}]}
        )


def test_order_without_action_is_a_move() -> None:
    scenario = Scenario.model_validate(
        {"name": "x", "steps": [{"order": {"unit": 1, "x": 0, "z": 0}}]}
    )
    assert isinstance(scenario.steps[0].order, MoveIntent)


# -- checks -----------------------------------------------------------------


def test_moved_check_min_and_max() -> None:
    before, after = _state(1, (0, -366)), _state(3, (0, -330))
    assert evaluate(MovedCheck(check="moved", unit="a2.1.1", min_m=30), after, before)[0]
    assert not evaluate(MovedCheck(check="moved", unit="a2.1.1", max_m=2), after, before)[0]


def test_closer_check_reports_the_gap() -> None:
    before, after = _state(1, (0, -366)), _state(3, (0, -300))
    ok, detail = evaluate(
        CloserCheck(check="closer", unit="a2.1.1", to="a1.1.4", min_m=50), after, before
    )
    assert ok
    assert "closed 66 m" in detail


def test_ammo_check_ignores_rounds_lost_with_dead_men() -> None:
    # test1, fire at will off: 16 men die and take about 10 rounds each.
    before = _state(1, (0, 0), men=160, ammo=1560)
    shot_at = _state(5, (0, 0), men=144, ammo=1400)
    unchanged = CountCheck(check="ammo", unit="a2.1.1", expect="unchanged")
    dropped = CountCheck(check="ammo", unit="a2.1.1", expect="dropped")
    assert evaluate(unchanged, shot_at, before)[0]
    assert not evaluate(dropped, shot_at, before)[0]
    # Two volleys: two rounds per man gone.
    fired = _state(9, (0, 0), men=144, ammo=1116)
    ok, detail = evaluate(dropped, fired, before)
    assert ok
    assert "9.75 -> 7.75 rounds per man" in detail
    assert not evaluate(unchanged, fired, before)[0]
    # Ranks fire in turn: 30 s of firing cost 0.23-0.37 rounds per man in game.
    some_fired = _state(9, (0, 0), men=144, ammo=1370)
    assert evaluate(dropped, some_fired, before)[0]


def test_facing_check_wraps_around_north() -> None:
    state = _state(1, (0, 0))
    facing = state.units[0].model_copy(update={"bearing": 355.0})
    state = state.model_copy(update={"units": [facing, *state.units[1:]]})
    ok, detail = evaluate(FacingCheck(check="facing", unit="a2.1.1", degrees=5), state, state)
    assert ok
    assert "off by 10" in detail
    assert not evaluate(FacingCheck(check="facing", unit="a2.1.1", degrees=90), state, state)[0]
    no_bearing = _state(1, (0, 0))
    assert not evaluate(FacingCheck(check="facing", unit="a2.1.1", degrees=0), no_bearing, state)[0]


def test_count_checks() -> None:
    before = _state(1, (0, 0), men=160, ammo=30)
    after = _state(5, (0, 0), men=150, ammo=30)
    assert evaluate(CountCheck(check="men", unit="a2.1.1", expect="dropped"), after, before)[0]
    assert evaluate(CountCheck(check="ammo", unit="a2.1.1", expect="unchanged"), after, before)[0]
    blank = _state(5, (0, 0), ammo=None)
    assert not evaluate(CountCheck(check="ammo", unit="a2.1.1", expect="unchanged"), blank, before)[
        0
    ]


def test_missing_unit_fails_the_check() -> None:
    ok, detail = evaluate(
        MovedCheck(check="moved", unit="a2.1.9", min_m=1), _state(1, (0, 0)), _state(1, (0, 0))
    )
    assert not ok
    assert "not in the state file" in detail


# -- decider ----------------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _decider(steps: list[dict], clock: _Clock) -> tuple[ScenarioDecider, list[ScenarioProgress]]:
    saved: list[ScenarioProgress] = []
    scenario = Scenario.model_validate({"name": "t", "steps": steps})
    decider = ScenarioDecider(
        scenario,
        lambda p: saved.append(p.model_copy(deep=True)),
        lambda label: Path(f"{label}.png"),
        clock=clock,
    )
    return decider, saved


def test_one_order_per_tick_then_check_passes_later() -> None:
    clock = _Clock()
    decider, saved = _decider(
        [
            {"order": {"action": "move", "unit": 1, "x": 0, "z": -200}},
            {"order": {"action": "release", "unit": 1}},
            {"check": "moved", "unit": "a2.1.1", "min_m": 20, "within_s": 10},
        ],
        clock,
    )
    first = decider.decide(_state(1, (0, -366)), "")
    assert [type(o) for o in first.orders] == [MoveIntent]
    clock.now = 3
    second = decider.decide(_state(2, (0, -360)), "")
    assert [type(o) for o in second.orders] == [ReleaseIntent]
    assert saved[-1].status == "running"  # moved 6 m so far, still inside within_s
    clock.now = 6
    decider.decide(_state(3, (0, -330)), "")
    assert saved[-1].status == "passed"


def test_orders_step_sends_the_whole_batch_in_one_tick() -> None:
    clock = _Clock()
    decider, saved = _decider(
        [
            {
                "orders": [
                    {"action": "move", "unit": 3, "x": -120, "z": -280, "run": True},
                    {"action": "move", "unit": 6, "x": 120, "z": -280, "run": True},
                    {"action": "fire_at_will", "unit": 5, "on": False},
                ]
            },
            {"check": "moved", "unit": "a2.1.3", "min_m": 10, "within_s": 45},
        ],
        clock,
    )
    decision = decider.decide(_state(1, (0, -360)), "")
    assert decision.orders == [
        MoveIntent(unit=3, x=-120, z=-280, run=True),
        MoveIntent(unit=6, x=120, z=-280, run=True),
        ToggleIntent(action="fire_at_will", unit=5, on=False),
    ]
    assert saved[-1].status == "running"
    assert saved[-1].step == 1


def test_multi_order_scenario_moves_two_units_and_holds_fire() -> None:
    scenario = ScenarioRepository(SCENARIOS).read("multi_order")
    assert scenario.battle == "test1"
    step = scenario.steps[0]
    assert isinstance(step, OrdersStep)
    assert step.orders == [
        MoveIntent(unit=3, x=-120.0, z=-280.0, run=True),
        MoveIntent(unit=6, x=120.0, z=-280.0, run=True),
        ToggleIntent(action="fire_at_will", unit=5, on=False),
    ]
    assert [s.unit for s in scenario.steps[1:]] == ["a2.1.3", "a2.1.6"]


def test_halt_step_sends_a_halt() -> None:
    decider, _ = _decider([{"order": {"action": "halt", "unit": 3}}], _Clock())
    assert decider.decide(_state(1, (0, -366)), "").orders == [HaltIntent(unit=3)]


def test_toggle_step_sends_a_toggle() -> None:
    decider, _ = _decider(
        [{"order": {"action": "melee", "unit": 2, "on": True}}],
        _Clock(),
    )
    orders = decider.decide(_state(1, (0, -366)), "").orders
    assert orders == [ToggleIntent(action="melee", unit=2, on=True)]


def test_camera_step_sends_a_camera() -> None:
    decider, _ = _decider([{"order": {"action": "camera", "unit": 3}}], _Clock())
    assert decider.decide(_state(1, (0, -366)), "").orders == [CameraIntent(unit=3)]


def test_attack_step_sends_an_attack() -> None:
    decider, _ = _decider(
        [{"order": {"action": "attack", "unit": 3, "target": 4, "run": False}}], _Clock()
    )
    orders = decider.decide(_state(1, (0, -366)), "").orders
    assert orders == [AttackIntent(unit=3, target=4, run=False)]


def test_check_fails_when_its_time_runs_out() -> None:
    clock = _Clock()
    decider, saved = _decider(
        [{"check": "moved", "unit": "a2.1.1", "min_m": 20, "within_s": 5}], clock
    )
    decider.decide(_state(1, (0, 0)), "")
    clock.now = 6
    decider.decide(_state(3, (0, 1)), "")
    assert saved[-1].status == "failed"
    assert "moved 1.0 m" in saved[-1].message


def test_wait_mark_and_screenshot() -> None:
    clock = _Clock()
    decider, saved = _decider(
        [
            {"wait": 5},
            {"mark": "later"},
            {"screenshot": "shot"},
            {"check": "moved", "unit": "a2.1.1", "since": "later", "max_m": 1},
        ],
        clock,
    )
    decider.decide(_state(1, (0, 0)), "")
    assert saved[-1].step == 0
    clock.now = 6
    decider.decide(_state(3, (50, 0)), "")
    assert saved[-1].status == "passed"
    assert saved[-1].results[2].detail == "shot.png"


def test_unknown_mark_fails() -> None:
    decider, saved = _decider(
        [{"check": "moved", "unit": "a2.1.1", "since": "nope", "min_m": 1}], _Clock()
    )
    decider.decide(_state(1, (0, 0)), "")
    assert saved[-1].status == "failed"


def _at(tick: int, index: int, xz: tuple[float, float]) -> BattleState:
    return BattleState(
        tick=tick,
        units=[Unit(alliance=2, army=1, index=index, x=xz[0], z=xz[1], men=160)],
    )


def test_pace_on_two_legs_is_at_most_the_ratio() -> None:
    marks = {
        "full_start": (_at(1, 3, (-120.0, -360.0)), 0.0),
        "full_end": (_at(8, 3, (-120.0, -380.0)), 20.0),
        "half_start": (_at(10, 3, (-120.0, -380.0)), 26.0),
        "half_end": (_at(17, 3, (-120.0, -390.0)), 46.0),
    }
    check = PaceCheck.model_validate(
        {
            "check": "pace",
            "unit": "a2.1.3",
            "from": "half_start",
            "to": "half_end",
            "max_ratio": 0.7,
            "baseline_from": "full_start",
            "baseline_to": "full_end",
        }
    )
    ok, detail = evaluate_pace(check, marks)
    assert ok
    assert "0.50 of 1.00" in detail
    assert "max 0.70" in detail

    still_fast = dict(marks)
    still_fast["half_end"] = (_at(17, 3, (-120.0, -398.0)), 46.0)
    ok, detail = evaluate_pace(check, still_fast)
    assert not ok
    assert "0.90 of 1.00" in detail


def test_recorded_pace_notes_whether_the_unit_stopped() -> None:
    check = PaceCheck.model_validate(
        {
            "check": "pace",
            "unit": "a2.1.3",
            "from": "paused_start",
            "to": "paused_end",
            "record": True,
        }
    )
    stopped = {
        "paused_start": (_at(1, 3, (0.0, 0.0)), 0.0),
        "paused_end": (_at(2, 3, (0.0, 1.0)), 20.0),
    }
    ok, detail = evaluate_pace(check, stopped)
    assert ok
    assert "stopped" in detail

    moving = {
        "paused_start": stopped["paused_start"],
        "paused_end": (_at(2, 3, (0.0, 20.0)), 20.0),
    }
    ok, detail = evaluate_pace(check, moving)
    assert ok
    assert "kept moving" in detail


def test_pace_check_needs_a_ratio_or_record() -> None:
    with pytest.raises(ValidationError):
        PaceCheck.model_validate({"check": "pace", "unit": "a2.1.3", "from": "a", "to": "b"})


def test_plan_step_sends_the_plan_and_no_orders() -> None:
    decider, saved = _decider([{"plan": "Hold the ridge"}], _Clock())
    decision = decider.decide(_state(1, (0.0, 0.0)), "")
    assert decision.orders == []
    assert decision.speed is None
    assert decision.plan == "Hold the ridge"
    assert saved[-1].status == "passed"
    assert saved[-1].results[0].kind == "plan"


def test_plan_display_scenario_sends_a_plan_and_waits() -> None:
    scenario = ScenarioRepository(SCENARIOS).read("plan_display")
    assert scenario.battle == "test1"
    assert len(scenario.steps) == 2
    assert scenario.steps[0].plan == "Hold the ridge"
    assert scenario.steps[1].wait == 6


def test_speed_step_sends_speed_and_no_orders() -> None:
    decider, saved = _decider([{"speed": 0.5}], _Clock())
    decision = decider.decide(_state(1, (0.0, 0.0)), "")
    assert decision.orders == []
    assert decision.speed == 0.5
    assert saved[-1].status == "passed"
    assert saved[-1].results[0].kind == "speed"


def test_speed_outside_0_1_to_1_is_rejected() -> None:
    for speed in (0, 0.05, 2, -0.1):
        with pytest.raises(ValidationError):
            Scenario.model_validate({"name": "x", "steps": [{"speed": speed}]})
    accepted = Scenario.model_validate({"name": "x", "steps": [{"speed": 0.1}]})
    assert isinstance(accepted.steps[0], SpeedStep)
    assert accepted.steps[0].speed == 0.1


def test_battle_speed_scenario_compares_half_speed_then_restores_it() -> None:
    scenario = ScenarioRepository(SCENARIOS).read("battle_speed")
    assert scenario.battle == "test1"
    speeds = [step.speed for step in scenario.steps if isinstance(step, SpeedStep)]
    assert speeds == [0.5, 1.0]
    paces = [step for step in scenario.steps if isinstance(step, PaceCheck)]
    assert len(paces) == 2
    assert paces[0].max_ratio == 0.7
    assert paces[0].from_mark == "half_start"
    assert paces[0].baseline_from == "full_start"
    assert paces[1].record is True
    assert paces[1].from_mark == "restored_start"


def _field(
    tick: int,
    ours: tuple[float, float],
    dragoon: tuple[float, float] = (250.0, 396.0),
    reflexes: list[Reflex] | None = None,
) -> BattleState:
    return BattleState(
        tick=tick,
        units=[
            Unit(alliance=2, army=1, index=6, x=ours[0], z=ours[1], men=160),
            Unit(alliance=1, army=1, index=2, x=dragoon[0], z=dragoon[1], men=120),
        ],
        reflexes=reflexes or [],
    )


def test_optional_reflex_check_continues_when_the_time_is_up() -> None:
    clock = _Clock()
    decider, saved = _decider(
        [
            {
                "check": "reflex",
                "unit": "a2.1.6",
                "action": "square",
                "within_s": 10,
                "optional": True,
            },
            {"order": {"action": "halt", "unit": 6}, "reflex_closing_m": 0},
        ],
        clock,
    )
    state = _field(1, (0.0, 0.0))
    assert decider.decide(state, "").orders == []
    assert saved[-1].status == "running"
    clock.now = 10
    decision = decider.decide(state, "")
    assert decision.reflex_closing_m == 0
    assert decision.orders == [HaltIntent(unit=6)]
    assert saved[-1].status == "passed"
    assert saved[-1].results[0].ok
    assert "optional" in saved[-1].results[0].detail


def test_reflex_closing_step_sends_the_setting_and_no_orders() -> None:
    decider, saved = _decider([{"reflex_closing_m": 0}], _Clock())
    decision = decider.decide(_state(1, (0.0, 0.0)), "")
    assert decision.orders == []
    assert decision.reflex_closing_m == 0
    assert saved[-1].status == "passed"


def test_reflex_closing_outside_0_to_50_is_rejected() -> None:
    for metres in (-1, 51):
        with pytest.raises(ValidationError):
            Scenario.model_validate({"name": "x", "steps": [{"reflex_closing_m": metres}]})
    accepted = Scenario.model_validate(
        {"name": "x", "steps": [{"reflex_closing_m": 0}, {"reflex_closing_m": 50}]}
    )
    assert accepted.steps[0].reflex_closing_m == 0
    assert accepted.steps[1].reflex_closing_m == 50


def test_reflex_release_step_sends_the_setting_and_no_orders() -> None:
    decider, saved = _decider([{"reflex_release_m": 50}], _Clock())
    decision = decider.decide(_state(1, (0.0, 0.0)), "")
    assert decision.orders == []
    assert decision.reflex_release_m == 50
    assert decision.reflex_closing_m is None
    assert saved[-1].status == "passed"


def test_reflex_release_step_can_set_closing_on_the_same_file() -> None:
    decider, saved = _decider(
        [{"reflex_release_m": 50, "reflex_closing_m": 15}],
        _Clock(),
    )
    decision = decider.decide(_state(1, (0.0, 0.0)), "")
    assert decision.orders == []
    assert decision.reflex_release_m == 50
    assert decision.reflex_closing_m == 15
    assert saved[-1].status == "passed"
    assert "reflex closing 15" in saved[-1].results[0].detail
    with pytest.raises(ValidationError):
        Scenario.model_validate(
            {"name": "x", "steps": [{"reflex_release_m": 50, "reflex_closing_m": 51}]}
        )


def test_face_enemy_scenario_arrives_then_turns_away_before_the_reflex() -> None:
    scenario = ScenarioRepository(SCENARIOS).read("face_enemy")
    assert scenario.battle == "test1"
    steps = scenario.steps
    assert isinstance(steps[0], ReflexFaceStep)
    assert steps[0].reflex_face_m == 0
    assert isinstance(steps[1], OrderStep)
    assert isinstance(steps[1].order, MoveIntent)
    assert steps[1].order.unit == 3
    assert steps[1].order.z == 250.0
    closer = next(step for step in steps if isinstance(step, CloserCheck))
    assert closer.min_m >= 600
    closer_at = steps.index(closer)
    halt_at = next(
        i
        for i, step in enumerate(steps)
        if isinstance(step, OrderStep) and isinstance(step.order, HaltIntent)
    )
    turn_at = next(
        i
        for i, step in enumerate(steps)
        if isinstance(step, OrderStep)
        and isinstance(step.order, MoveIntent)
        and step.order.angle == 180.0
        and step.order.run is False
    )
    face_away = next(
        i for i, step in enumerate(steps) if isinstance(step, FacingCheck) and step.degrees == 180.0
    )
    reflex_on = next(
        i
        for i, step in enumerate(steps)
        if isinstance(step, ReflexFaceStep) and step.reflex_face_m == 150
    )
    assert closer_at < halt_at < turn_at < face_away < reflex_on


def test_reflex_face_step_sends_the_setting_and_no_orders() -> None:
    decider, saved = _decider([{"reflex_face_m": 0}], _Clock())
    decision = decider.decide(_state(1, (0.0, 0.0)), "")
    assert decision.orders == []
    assert decision.reflex_face_m == 0
    assert saved[-1].status == "passed"


def test_reflex_face_outside_0_to_300_is_rejected() -> None:
    for metres in (-1, 301):
        with pytest.raises(ValidationError):
            Scenario.model_validate({"name": "x", "steps": [{"reflex_face_m": metres}]})
    accepted = Scenario.model_validate(
        {"name": "x", "steps": [{"reflex_face_m": 0}, {"reflex_face_m": 300}]}
    )
    assert accepted.steps[0].reflex_face_m == 0
    assert accepted.steps[1].reflex_face_m == 300


def test_reflex_release_outside_0_to_1000_is_rejected() -> None:
    for metres in (-1, 1001):
        with pytest.raises(ValidationError):
            Scenario.model_validate({"name": "x", "steps": [{"reflex_release_m": metres}]})
    accepted = Scenario.model_validate(
        {"name": "x", "steps": [{"reflex_release_m": 0}, {"reflex_release_m": 1000}]}
    )
    assert accepted.steps[0].reflex_release_m == 0
    assert accepted.steps[1].reflex_release_m == 1000


def _cavalry_steps() -> list[dict]:
    payload = json.loads((SCENARIOS / "cavalry_square.json").read_text(encoding="utf-8"))
    description = payload["description"]
    assert "does not charge on its own" in description
    assert "ignores a move that arrives on the same tick" in description
    assert "points the camera" in description
    assert "set back to 15" in description
    assert "does not form again" in description
    assert "does not wait for another square" in description
    return payload["steps"]


def test_cavalry_square_scenario_forms_in_place_then_walks_south() -> None:
    clock = _Clock()
    decider, saved = _decider(_cavalry_steps(), clock)
    start = (120.0, -360.0)
    near = (250.0, 286.0)
    square = [Reflex(unit=6, action=ReflexKind.square)]
    unsquare = [Reflex(unit=6, action=ReflexKind.unsquare)]
    first = decider.decide(_field(1, start), "")
    assert first.orders == [
        MoveIntent(unit=6, x=250.0, z=286.0, run=True, angle=0.0, width=40.0),
        ToggleIntent(action="fire_at_will", unit=6, on=True),
    ]
    assert first.reflex_closing_m is None
    assert first.reflex_release_m is None
    clock.now = 30
    still = decider.decide(_field(2, start), "")
    assert still.orders == []
    assert saved[-1].status == "running"
    clock.now = 200
    arrived = decider.decide(_field(3, near), "")
    assert arrived.orders == []
    assert arrived.reflex_closing_m is None
    assert saved[-1].status == "running"
    clock.now = 380
    closing = decider.decide(_field(4, near), "")
    assert closing.orders == []
    assert closing.reflex_closing_m == 0
    assert closing.reflex_release_m is None
    assert saved[-1].results[-2].ok
    assert "optional" in saved[-1].results[-2].detail
    clock.now = 390
    formed = decider.decide(_field(5, near, reflexes=square), "")
    assert formed.orders == [CameraIntent(unit=6)]
    assert formed.reflex_closing_m is None
    assert formed.reflex_release_m is None
    clock.now = 393
    shot = decider.decide(_field(6, near), "")
    assert shot.orders == []
    assert shot.reflex_release_m == 50
    assert shot.reflex_closing_m == 15
    assert saved[-1].results[-2].kind == "screenshot"
    clock.now = 400
    left = decider.decide(_field(7, near, reflexes=unsquare), "")
    assert left.orders == [CameraIntent(unit=6)]
    assert left.reflex_release_m is None
    clock.now = 403
    clear = decider.decide(_field(8, near), "")
    assert clear.orders == []
    assert clear.reflex_release_m == 200
    assert saved[-1].results[-2].kind == "screenshot"
    clock.now = 410
    again = decider.decide(_field(9, near), "")
    assert again.reflex_release_m is None
    assert again.reflex_closing_m == 15
    assert again.orders == [MoveIntent(unit=6, x=250.0, z=136.0, run=False)]
    assert saved[-1].status == "running"
    clock.now = 470
    decider.decide(_field(10, (250.0, 136.0)), "")
    assert saved[-1].status == "passed"


def test_cavalry_square_scenario_sets_closing_without_a_move_when_a_charge_forms_square() -> None:
    clock = _Clock()
    decider, _saved = _decider(_cavalry_steps(), clock)
    decider.decide(_field(1, (120.0, -360.0)), "")
    clock.now = 200
    decider.decide(_field(2, (250.0, 286.0)), "")
    clock.now = 210
    charged = decider.decide(
        _field(3, (250.0, 286.0), reflexes=[Reflex(unit=6, action=ReflexKind.square)]),
        "",
    )
    assert charged.reflex_closing_m == 0
    assert charged.reflex_release_m is None
    assert charged.orders == []


def test_progress_round_trips_through_json() -> None:
    progress = ScenarioProgress(name="t", status="passed", total=2)
    assert ScenarioProgress.model_validate_json(progress.model_dump_json()) == progress
    assert json.loads(progress.model_dump_json())["status"] == "passed"


def _line_state(positions: dict[int, tuple[float, float]]) -> BattleState:
    return BattleState(
        tick=1,
        units=[
            Unit(alliance=2, army=1, index=index, x=x, z=z, men=160)
            for index, (x, z) in positions.items()
        ],
    )


def test_line_slots_and_order_follow_the_mark_before_the_move() -> None:
    before = _line_state({3: (-20.0, -360.0), 5: (20.0, -360.0)})
    now = _line_state({3: (-20.0, -210.0), 5: (20.0, -210.0)})
    slots = LineSlotsCheck(
        check="line_slots",
        units=["a2.1.3", "a2.1.5"],
        x=0,
        z=-210,
        angle=0,
        width=80,
        since="start",
    )
    order = LineOrderCheck(
        check="line_order",
        units=["a2.1.3", "a2.1.5"],
        angle=0,
        since="start",
    )
    assert evaluate_line_slots(slots, now, before)[0] is True
    assert evaluate_line_order(order, now, before)[0] is True
    crossed = _line_state({3: (20.0, -210.0), 5: (-20.0, -210.0)})
    assert evaluate_line_order(order, crossed, before)[0] is False
    listed = LineOrderCheck(
        check="line_order",
        units=["a2.1.5", "a2.1.3"],
        angle=0,
        since="start",
    )
    assert evaluate_line_order(listed, crossed, before)[0] is True


def test_expected_slots_put_each_unit_in_the_middle_of_its_share() -> None:
    ids = ["a2.1.3", "a2.1.5", "a2.1.6", "a2.1.7"]
    forward = expected_slots(ids, 0.0, -210.0, 0.0, 280.0)
    assert [(unit_id, x, z) for unit_id, x, z in forward] == [
        ("a2.1.3", -105.0, -210.0),
        ("a2.1.5", -35.0, -210.0),
        ("a2.1.6", 35.0, -210.0),
        ("a2.1.7", 105.0, -210.0),
    ]
    turned = expected_slots(ids, 120.0, -210.0, 90.0, 280.0)
    assert [unit_id for unit_id, _x, _z in turned] == ids
    assert [x for _unit_id, x, _z in turned] == pytest.approx([120.0, 120.0, 120.0, 120.0])
    assert [z for _unit_id, _x, z in turned] == pytest.approx([-105.0, -175.0, -245.0, -315.0])


def test_line_slots_match_the_in_game_group_line() -> None:
    before = _line_state(
        {3: (-106.0, -360.0), 5: (-35.0, -360.0), 6: (36.0, -360.0), 7: (105.0, -360.0)}
    )
    now = _line_state(
        {3: (-106.0, -211.0), 5: (-35.0, -211.0), 6: (36.0, -211.0), 7: (105.0, -211.0)}
    )
    slots = LineSlotsCheck(
        check="line_slots",
        units=["a2.1.3", "a2.1.5", "a2.1.6", "a2.1.7"],
        x=0,
        z=-210,
        angle=0,
        width=280,
        max_m=25,
        since="start",
    )
    arrived = ArrivedTogetherCheck(
        check="arrived_together",
        units=["a2.1.3", "a2.1.5", "a2.1.6", "a2.1.7"],
        x=0,
        z=-210,
        angle=0,
        width=280,
        max_m=25,
        since="start",
    )
    assert evaluate_line_slots(slots, now, before)[0] is True
    gaps = slot_gaps(arrived, now, before)
    assert isinstance(gaps, dict)
    assert all(gap <= 25 for gap in gaps.values())
    edges = _line_state(
        {3: (-140.0, -210.0), 5: (-47.0, -210.0), 6: (47.0, -210.0), 7: (140.0, -210.0)}
    )
    ok, detail = evaluate_line_slots(slots, edges, before)
    assert ok is False
    assert "from (-105.0, -210.0)" in detail
    edge_gaps = slot_gaps(arrived, edges, before)
    assert isinstance(edge_gaps, dict)
    assert edge_gaps["a2.1.3"] > 25
    assert edge_gaps["a2.1.7"] > 25


def test_line_slots_follow_the_listed_unit_order() -> None:
    before = _line_state(
        {3: (-120.0, -360.0), 5: (0.0, -380.0), 6: (120.0, -360.0), 7: (240.0, -360.0)}
    )
    arrived = _line_state(
        {3: (35.0, -210.9), 5: (-105.0, -210.9), 6: (-35.0, -210.9), 7: (105.1, -211.9)}
    )
    slots = LineSlotsCheck(
        check="line_slots",
        units=["a2.1.5", "a2.1.6", "a2.1.3", "a2.1.7"],
        x=0,
        z=-210,
        angle=0,
        width=280,
        max_m=25,
        since="start",
    )
    arrived_together = ArrivedTogetherCheck(
        check="arrived_together",
        units=["a2.1.5", "a2.1.6", "a2.1.3", "a2.1.7"],
        x=0,
        z=-210,
        angle=0,
        width=280,
        max_m=25,
        since="start",
    )
    assert evaluate_line_slots(slots, arrived, before)[0] is True
    gaps = slot_gaps(arrived_together, arrived, before)
    assert isinstance(gaps, dict)
    assert all(gap <= 25 for gap in gaps.values())
    start_order = slots.model_copy(update={"units": ["a2.1.3", "a2.1.5", "a2.1.6", "a2.1.7"]})
    ok, detail = evaluate_line_slots(start_order, arrived, before)
    assert ok is False
    assert "a2.1.3 is 140.0 m from (-105.0, -210.0)" in detail


def test_arrived_together_uses_the_centre_of_each_share() -> None:
    clock = _Clock()
    decider, saved = _decider(
        [
            {"mark": "before_forward"},
            {
                "check": "arrived_together",
                "units": ["a2.1.3", "a2.1.5", "a2.1.6", "a2.1.7"],
                "x": 0,
                "z": -210,
                "angle": 0,
                "width": 280,
                "max_m": 25,
                "spread_s": 15,
                "since": "before_forward",
                "within_s": 10,
            },
        ],
        clock,
    )
    start = _line_state(
        {3: (-106.0, -360.0), 5: (-35.0, -360.0), 6: (36.0, -360.0), 7: (105.0, -360.0)}
    )
    edges = _line_state(
        {3: (-140.0, -210.0), 5: (-47.0, -210.0), 6: (47.0, -210.0), 7: (140.0, -210.0)}
    )
    arrived = _line_state(
        {3: (-106.0, -211.0), 5: (-35.0, -211.0), 6: (36.0, -211.0), 7: (105.0, -211.0)}
    )
    decider.decide(start, "")
    clock.now = 3
    decider.decide(edges, "")
    assert saved[-1].status == "running"
    clock.now = 6
    decider.decide(arrived, "")
    assert saved[-1].status == "passed"
    assert "all arrived" in saved[-1].results[-1].detail


def test_min_gap_records_the_smallest_neighbour_gap() -> None:
    before = _line_state({3: (-140.0, -360.0), 5: (-47.0, -360.0), 6: (47.0, -360.0)})
    spaced = _line_state({3: (-140.0, -210.0), 5: (-47.0, -210.0), 6: (47.0, -210.0)})
    bunched = _line_state({3: (-140.0, -210.0), 5: (-100.0, -210.0), 6: (47.0, -210.0)})
    turned = _line_state({3: (120.0, -70.0), 5: (120.0, -163.0), 6: (120.0, -350.0)})
    check = MinGapCheck(
        check="min_gap",
        units=["a2.1.3", "a2.1.5", "a2.1.6"],
        min_m=60,
        since="start",
    )
    ok, detail = evaluate_min_gap(check, spaced, before)
    assert ok is True
    assert "smallest gap 93.0 m" in detail
    ok, detail = evaluate_min_gap(check, bunched, before)
    assert ok is False
    assert "smallest gap 40.0 m" in detail
    ok, detail = evaluate_min_gap(check, turned, before)
    assert ok is True
    assert "smallest gap 93.0 m" in detail
    missing = _line_state({3: (-140.0, -210.0), 5: (-47.0, -210.0)})
    ok, detail = evaluate_min_gap(check, missing, before)
    assert ok is False
    assert "not in the state file" in detail


def test_min_gap_retries_until_neighbours_are_far_enough_apart() -> None:
    clock = _Clock()
    decider, saved = _decider(
        [
            {"mark": "before_forward"},
            {
                "check": "min_gap",
                "units": ["a2.1.3", "a2.1.5"],
                "min_m": 60,
                "since": "before_forward",
                "within_s": 10,
            },
        ],
        clock,
    )
    bunched = _line_state({3: (-15.0, -210.0), 5: (15.0, -210.0)})
    decider.decide(bunched, "")
    clock.now = 3
    decider.decide(bunched, "")
    assert saved[-1].status == "running"
    clock.now = 6
    decider.decide(_line_state({3: (-40.0, -210.0), 5: (40.0, -210.0)}), "")
    assert saved[-1].status == "passed"
    assert "smallest gap 80.0 m" in saved[-1].results[-1].detail


def test_min_gap_fails_when_neighbours_stay_too_close() -> None:
    clock = _Clock()
    decider, saved = _decider(
        [
            {
                "check": "min_gap",
                "units": ["a2.1.3", "a2.1.5"],
                "min_m": 60,
                "within_s": 5,
            },
        ],
        clock,
    )
    bunched = _line_state({3: (-15.0, -210.0), 5: (15.0, -210.0)})
    decider.decide(bunched, "")
    clock.now = 6
    decider.decide(bunched, "")
    assert saved[-1].status == "failed"
    assert "smallest gap 30.0 m" in saved[-1].results[-1].detail


_LINE_UNITS = ["a2.1.3", "a2.1.5", "a2.1.6", "a2.1.7"]
_PER_UNIT_LINE_UNITS = ["a2.1.5", "a2.1.6", "a2.1.3", "a2.1.7"]
_FORWARD = {"x": 0.0, "z": -210.0, "angle": 0.0, "width": 280.0}
_SIDE = {"x": 120.0, "z": -210.0, "angle": 90.0, "width": 280.0}


def _line_checks(
    scenario: Scenario,
) -> list[LineSlotsCheck | LineOrderCheck | ArrivedTogetherCheck | MinGapCheck]:
    return [
        step
        for step in scenario.steps
        if isinstance(step, (LineSlotsCheck, LineOrderCheck, ArrivedTogetherCheck, MinGapCheck))
    ]


def _assert_line_move_checks(
    checks: list[LineSlotsCheck | LineOrderCheck | ArrivedTogetherCheck | MinGapCheck],
    line: dict[str, float],
    since: str,
    units: list[str] = _LINE_UNITS,
) -> None:
    assert [type(step) for step in checks] == [
        LineSlotsCheck,
        LineOrderCheck,
        ArrivedTogetherCheck,
        MinGapCheck,
    ]
    for step in checks:
        assert step.units == units
        assert step.since == since
        if isinstance(step, LineOrderCheck):
            assert step.angle == line["angle"]
        elif isinstance(step, MinGapCheck):
            assert step.min_m == 60
            assert step.within_s == 150
        else:
            assert (step.x, step.z, step.angle, step.width) == (
                line["x"],
                line["z"],
                line["angle"],
                line["width"],
            )
            assert step.max_m == 25
            assert step.within_s == 150
            if isinstance(step, ArrivedTogetherCheck):
                assert step.spread_s == 15


def _assert_same_line_checks(scenario: Scenario, units: list[str] = _LINE_UNITS) -> None:
    checks = _line_checks(scenario)
    _assert_line_move_checks(checks[:4], _FORWARD, "before_forward", units)
    _assert_line_move_checks(checks[4:], _SIDE, "before_side", units)


def test_group_move_scenario_keeps_the_group_steps_and_the_single_move() -> None:
    scenario = ScenarioRepository(SCENARIOS).read("group_move")
    assert scenario.battle == "test1"
    assert scenario.time_limit_s == 600
    group_moves = [
        step.order
        for step in scenario.steps
        if isinstance(step, OrderStep) and isinstance(step.order, GroupMoveIntent)
    ]
    assert [(order.units, order.x, order.z, order.angle, order.width) for order in group_moves] == [
        ([3, 5, 6, 7], 0.0, -210.0, 0.0, 280.0),
        ([3, 5, 6, 7], 120.0, -210.0, 90.0, 280.0),
    ]
    assert not any(isinstance(step, OrdersStep) for step in scenario.steps)
    single = [
        step.order
        for step in scenario.steps
        if isinstance(step, OrderStep) and isinstance(step.order, MoveIntent)
    ]
    assert single == [MoveIntent(unit=3, x=120.0, z=-180.0, run=False, angle=90.0, width=70.0)]
    _assert_same_line_checks(scenario)


def test_group_square_hold_scenario_squares_one_unit_and_holds_the_rest() -> None:
    scenario = ScenarioRepository(SCENARIOS).read("group_square_hold")
    assert scenario.battle == "test1"
    assert scenario.time_limit_s == 600
    group_moves = [
        step.order
        for step in scenario.steps
        if isinstance(step, OrderStep) and isinstance(step.order, GroupMoveIntent)
    ]
    assert [(order.units, order.x, order.z, order.angle, order.width) for order in group_moves] == [
        ([3, 5, 6, 7], 0.0, -210.0, 0.0, 280.0)
    ]
    squares = [
        step.order
        for step in scenario.steps
        if isinstance(step, OrderStep) and getattr(step.order, "name", None) == "square_formation"
    ]
    assert len(squares) == 1
    held = [
        step
        for step in scenario.steps
        if isinstance(step, MovedCheck) and step.max_m == 20 and step.since == "squared"
    ]
    assert [step.unit for step in held] == ["a2.1.5", "a2.1.6", "a2.1.7"]


def test_per_unit_move_scenario_repeats_the_same_moves_and_checks() -> None:
    scenario = ScenarioRepository(SCENARIOS).read("per_unit_move")
    group = ScenarioRepository(SCENARIOS).read("group_move")
    assert scenario.battle == "test1"
    assert scenario.time_limit_s == 600
    assert not any(
        isinstance(step, OrderStep) and isinstance(step.order, GroupMoveIntent)
        for step in scenario.steps
    )
    batches = [step.orders for step in scenario.steps if isinstance(step, OrdersStep)]
    assert len(batches) == 2
    for batch, line in zip(batches, (_FORWARD, _SIDE), strict=True):
        assert all(isinstance(order, MoveIntent) for order in batch)
        assert sorted(order.unit for order in batch) == [3, 5, 6, 7]
        assert all(order.run is False and order.width == 70.0 for order in batch)
        assert all(order.angle == line["angle"] for order in batch)
        by_unit = {order.unit: order for order in batch}
        if line is _FORWARD:
            assert [by_unit[unit].x for unit in (5, 6, 3, 7)] == [-105.0, -35.0, 35.0, 105.0]
        else:
            assert [by_unit[unit].z for unit in (5, 6, 3, 7)] == [-105.0, -175.0, -245.0, -315.0]
    _assert_same_line_checks(scenario, _PER_UNIT_LINE_UNITS)
    assert [
        (step.check, getattr(step, "within_s", None), getattr(step, "max_m", None))
        for step in _line_checks(scenario)
    ] == [
        (step.check, getattr(step, "within_s", None), getattr(step, "max_m", None))
        for step in _line_checks(group)
    ]


_LINE_UNITS_TEST1 = ["a2.1.3", "a2.1.5", "a2.1.6", "a2.1.7"]


def _line_order_steps(scenario: Scenario) -> list[object]:
    return [
        step.order
        for step in scenario.steps
        if isinstance(step, OrderStep)
        and isinstance(
            step.order,
            (LineIntent, LineAdvanceIntent, LineWheelIntent, DetachIntent, RejoinIntent),
        )
    ]


def _line_checks_for(
    scenario: Scenario, since: str
) -> list[LineSlotsCheck | LineOrderCheck | MinGapCheck]:
    return [
        step
        for step in scenario.steps
        if isinstance(step, (LineSlotsCheck, LineOrderCheck, MinGapCheck)) and step.since == since
    ]


def test_line_advance_scenario_forms_then_advances_the_group() -> None:
    scenario = ScenarioRepository(SCENARIOS).read("line_advance")
    assert scenario.battle == "test1"
    assert scenario.time_limit_s == 720
    orders = _line_order_steps(scenario)
    assert orders[0] == LineIntent(z=-210)
    assert orders[1] == LineAdvanceIntent(distance=60)
    formed = _line_checks_for(scenario, "before_form")
    advanced = _line_checks_for(scenario, "before_advance")
    assert [type(step) for step in formed] == [LineSlotsCheck, LineOrderCheck, MinGapCheck]
    assert [type(step) for step in advanced] == [LineSlotsCheck, LineOrderCheck, MinGapCheck]
    assert formed[0].units == _LINE_UNITS_TEST1
    assert (formed[0].x, formed[0].z, formed[0].angle, formed[0].width) == (0.0, -210.0, 0.0, 280.0)
    assert (advanced[0].x, advanced[0].z, advanced[0].angle, advanced[0].width) == (
        0.0,
        -150.0,
        0.0,
        280.0,
    )
    assert all(step.min_m == 60 for step in (*formed, *advanced) if isinstance(step, MinGapCheck))


def test_line_wheel_scenario_forms_then_wheels_the_left_end() -> None:
    scenario = ScenarioRepository(SCENARIOS).read("line_wheel")
    assert scenario.battle == "test1"
    assert scenario.time_limit_s == 720
    orders = _line_order_steps(scenario)
    assert orders[0] == LineIntent(z=-210)
    assert orders[1] == LineWheelIntent(end="left", angle=30)
    wheeled = _line_checks_for(scenario, "before_wheel")
    assert [type(step) for step in wheeled] == [LineSlotsCheck, LineOrderCheck, MinGapCheck]
    assert wheeled[0].units == _LINE_UNITS_TEST1
    assert wheeled[0].z == pytest.approx(-157.5)
    assert wheeled[0].angle == 30
    assert wheeled[0].width == 280
    assert wheeled[0].x == pytest.approx(14.067)
    assert wheeled[2].min_m == 60


def test_detach_rejoin_scenario_moves_unit_7_aside_then_puts_it_back() -> None:
    scenario = ScenarioRepository(SCENARIOS).read("detach_rejoin")
    assert scenario.battle == "test1"
    assert scenario.time_limit_s == 720
    orders = _line_order_steps(scenario)
    assert orders[0] == LineIntent(z=-210)
    assert orders[1] == DetachIntent(unit=7)
    assert orders[2] == RejoinIntent(unit=7)
    moved = [
        step.order
        for step in scenario.steps
        if isinstance(step, OrderStep) and isinstance(step.order, MoveIntent)
    ]
    assert moved == [MoveIntent(unit=7, x=205.0, z=-210.0, run=False, angle=0.0, width=70.0)]
    held = [
        step
        for step in scenario.steps
        if isinstance(step, MovedCheck) and step.max_m == 20 and step.since == "detached"
    ]
    assert [step.unit for step in held] == ["a2.1.3", "a2.1.5", "a2.1.6"]
    rejoined = _line_checks_for(scenario, "before_rejoin")
    assert [type(step) for step in rejoined] == [LineSlotsCheck, LineOrderCheck, MinGapCheck]
    assert (rejoined[0].x, rejoined[0].z, rejoined[0].angle, rejoined[0].width) == (
        0.0,
        -210.0,
        0.0,
        280.0,
    )


def test_scenario_decider_expands_a_line_order_into_one_group_move() -> None:
    clock = _Clock()
    saved: list[ScenarioProgress] = []
    scenario = Scenario.model_validate(
        {"name": "t", "steps": [{"order": {"action": "line", "z": -210}}]}
    )
    book = AbilityBook(
        {},
        {
            3: "Inf_Line_Austrian_German_Fusiliers",
            4: "Inf_Light_Austrian_Grenzers",
            5: "Inf_Line_Austrian_German_Fusiliers",
            6: "Inf_Gren_Austrian_German_Grenadiers",
            7: "Inf_Militia_Austrian_Landwehr",
        },
    )
    decider = ScenarioDecider(
        scenario,
        lambda p: saved.append(p.model_copy(deep=True)),
        lambda label: Path(f"{label}.png"),
        clock=clock,
        abilities=book,
    )
    state = BattleState(
        tick=4,
        units=[
            Unit(alliance=2, army=1, index=3, x=-120, z=-360, men=100, type=UnitType.inf),
            Unit(alliance=2, army=1, index=4, x=-240, z=-360, men=100, type=UnitType.inf),
            Unit(alliance=2, army=1, index=5, x=0, z=-380, men=100, type=UnitType.inf),
            Unit(alliance=2, army=1, index=6, x=120, z=-360, men=100, type=UnitType.inf),
            Unit(alliance=2, army=1, index=7, x=240, z=-360, men=100, type=UnitType.inf),
            Unit(alliance=1, army=1, index=4, x=0, z=360, men=100, type=UnitType.inf),
        ],
    )
    sent = decider.decide(state, "")
    groups = [order for order in sent.orders if isinstance(order, GroupMoveIntent)]
    assert len(groups) == 1
    assert groups[0].units == [3, 5, 6, 7]
    assert groups[0].z == pytest.approx(-210.0)
    assert groups[0].width == 280.0
    assert 4 not in groups[0].units
    assert not any(isinstance(order, LineIntent) for order in sent.orders)
