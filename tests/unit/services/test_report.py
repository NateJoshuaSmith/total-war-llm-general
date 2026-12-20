import math
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.services.report import AMMO_LOW_AT, build_report, direction, distance, facing_side
from tw_general.services.state_parser import parse_state

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
REPORTS = FIXTURES / "reports"


def _unit(
    alliance: int,
    index: int,
    x: float,
    z: float,
    *,
    kind: UnitType | None = UnitType.inf,
    men: int = 100,
    initial_men: int | None = 100,
    army: int = 1,
    ammo: int | None = None,
    bearing: float | None = None,
    routing: bool | None = None,
) -> Unit:
    return Unit(
        alliance=alliance,
        army=army,
        index=index,
        x=x,
        z=z,
        men=men,
        initial_men=initial_men,
        type=kind,
        ammo=ammo,
        bearing=bearing,
        routing=routing,
    )


def _flag(report: str, name: str) -> str:
    prefix = f"{name}:"
    for line in report.splitlines():
        if line.startswith(prefix):
            return line
    raise AssertionError(f"missing {name}")


@pytest.mark.parametrize(
    ("dx", "dz", "point"),
    [
        (0, 1, "N"),
        (1, 1, "NE"),
        (1, 0, "E"),
        (1, -1, "SE"),
        (0, -1, "S"),
        (-1, -1, "SW"),
        (-1, 0, "W"),
        (-1, 1, "NW"),
    ],
)
def test_eight_compass_directions(dx: float, dz: float, point: str) -> None:
    assert direction(dx, dz) == point


def test_zero_step_has_no_direction() -> None:
    assert direction(0, 0) == "-"


@pytest.mark.parametrize(
    ("degrees", "point"),
    [
        (22.5, "NE"),
        (67.5, "E"),
        (112.5, "SE"),
        (157.5, "S"),
        (202.5, "SW"),
        (247.5, "W"),
        (292.5, "NW"),
        (337.5, "N"),
    ],
)
def test_exact_boundaries_go_clockwise(degrees: float, point: str) -> None:
    radians = math.radians(degrees)
    assert direction(math.sin(radians), math.cos(radians)) == point


def test_just_inside_a_boundary_stays_put() -> None:
    radians = math.radians(22.5 - 0.01)
    assert direction(math.sin(radians), math.cos(radians)) == "N"


def test_distance_is_straight_line_meters() -> None:
    assert distance(0, 0, 3, 4) == 5
    assert distance(-2, -2, -2, 2) == 4


def test_zero_distance() -> None:
    assert distance(5, -3, 5, -3) == 0


@pytest.mark.parametrize("degrees", [0, 45, 90, 135, 180, 225, 270, 315])
def test_distance_along_each_compass_direction(degrees: float) -> None:
    radians = math.radians(degrees)
    assert distance(0, 0, math.sin(radians), math.cos(radians)) == pytest.approx(1)


def test_each_state_fixture_matches_its_snapshot() -> None:
    paths = sorted(FIXTURES.glob("state_*.txt"))
    assert [path.name for path in paths] == [
        "state_v0_test1_tick20.txt",
        "state_v1_handwritten.txt",
        "state_v1_test1_tick21_gate.txt",
    ]
    for path in paths:
        report = build_report(parse_state(path.read_bytes().decode("ascii")))
        snapshot = (REPORTS / path.name).read_bytes()
        assert snapshot.decode("ascii") == report
        assert b"\r" not in snapshot


def test_a_gone_unit_is_shown_as_gone() -> None:
    state = BattleState(
        tick=8,
        units=[
            _unit(2, 1, 0, 0),
            Unit(
                alliance=2,
                army=1,
                index=3,
                x=10.0,
                z=-5.0,
                men=0,
                initial_men=160,
                type=UnitType.inf,
                gone=True,
            ),
            _unit(1, 1, 0, 20),
        ],
    )
    report = build_report(state)
    assert "a2.1.3 inf gone" in report
    assert "a2.1.1" in report
    assert "units 1 skipped 1" in report.splitlines()[1]


def test_our_side_0_titles_alliance_1_as_ours() -> None:
    state = BattleState(
        tick=3,
        units=[
            _unit(1, 1, 0, 10),
            _unit(2, 1, 0, -10, kind=UnitType.cav, men=80),
        ],
    )
    report = build_report(state, our_alliance=1)
    lines = report.splitlines()
    assert lines[1].startswith("ours a1 ")
    assert any(line.startswith("enemy a2 ") for line in lines)


def test_forty_unit_report_stays_under_8000_characters() -> None:
    units: list[Unit] = []
    for index in range(1, 21):
        units.append(
            Unit(
                alliance=2,
                army=1,
                index=index,
                x=-1500.0 + index,
                z=800.0 - index * 3,
                men=40,
                initial_men=160,
                type=UnitType.inf,
                routing=True,
                shattered=True,
                ammo=0,
                bearing=float(index * 17),
            )
        )
        units.append(
            Unit(
                alliance=1,
                army=1,
                index=index,
                x=1500.0 - index,
                z=-800.0 + index * 3,
                men=12,
                initial_men=60,
                type=UnitType.cav,
                routing=True,
                ammo=1,
                bearing=180.0,
            )
        )
    report = build_report(BattleState(tick=99, units=units))
    assert len(report) < 8000
    assert sum(line.startswith("a") for line in report.splitlines()) == 40


@pytest.mark.parametrize(
    ("gap", "raised"),
    [(250, True), (300, True), (350, False)],
)
def test_enemy_cavalry_near_our_infantry(gap: float, raised: bool) -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, kind=UnitType.inf),
            _unit(1, 1, gap, 0, kind=UnitType.cav),
        ],
    )
    line = _flag(build_report(state), "cav300")
    assert line == ("cav300: a2.1.1" if raised else "cav300: none")


def test_cavalry_flag_ignores_other_pairings() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, kind=UnitType.cav),
            _unit(1, 1, 250, 0, kind=UnitType.inf),
        ],
    )
    assert _flag(build_report(state), "cav300") == "cav300: none"


@pytest.mark.parametrize(("gap", "raised"), [(150, True), (151, False)])
def test_enemies_within_150m(gap: float, raised: bool) -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0),
            _unit(1, 1, gap, 0, kind=UnitType.art),
        ],
    )
    line = _flag(build_report(state), "within150")
    assert line == ("within150: a2.1.1" if raised else "within150: none")


def test_below_half_strength() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, men=49, initial_men=100),
            _unit(2, 2, 10, 0, men=50, initial_men=100),
            _unit(2, 3, 20, 0, men=10, initial_men=None),
            _unit(1, 1, 1000, 0),
        ],
    )
    assert _flag(build_report(state), "below50") == "below50: a2.1.1"


def test_ammo_at_the_threshold_is_low() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, ammo=AMMO_LOW_AT),
            _unit(2, 2, 10, 0, ammo=AMMO_LOW_AT + 1),
            _unit(2, 3, 20, 0, ammo=None),
            _unit(1, 1, 500, 0),
        ],
    )
    report = build_report(state)
    assert "a2.1.1 inf 100% (0,0) ammo-low" in report
    assert "a2.1.2 inf 100% (10,0) ok" in report
    assert "a2.1.3 inf 100% (20,0) ok" in report


def test_dead_units_are_skipped_and_counted() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, men=10, initial_men=100),
            _unit(2, 2, 5, 0, men=0, initial_men=100),
            _unit(1, 1, 10, 0, men=0, initial_men=80, kind=UnitType.cav),
        ],
    )
    report = build_report(state)
    assert "a2.1.2" not in report
    assert "a1.1.1" not in report
    assert "ours a2 men 10/200 units 1 skipped 1" in report
    assert "enemy a1 men 0/80 units 0 skipped 1" in report
    assert _flag(report, "within150") == "within150: none"
    assert _flag(report, "cav300") == "cav300: none"
    assert _flag(report, "flanked") == "flanked: none"


def test_nearest_enemy_is_north_when_z_increases() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0),
            _unit(1, 1, 0, 100),
            _unit(1, 2, 300, 0),
        ],
    )
    assert "near a1.1.1 100m N" in build_report(state)


def test_equal_distance_picks_the_lower_index() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0),
            _unit(1, 2, 100, 0),
            _unit(1, 1, -100, 0),
        ],
    )
    assert "near a1.1.1 100m W" in build_report(state)


def test_no_living_enemy() -> None:
    state = BattleState(tick=1, units=[_unit(2, 1, 0, 0)])
    report = build_report(state)
    assert "near none" in report
    assert "(on " not in report
    assert "enemy men 0/0 units 0 skipped 0" in report
    assert _flag(report, "flanked") == "flanked: none"


def test_positions_round_to_the_nearest_meter() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 1.5, -1.5),
            _unit(1, 1, 1000, 0),
        ],
    )
    assert "a2.1.1 inf 100% (2,-2)" in build_report(state)


def test_unknown_starting_strength_is_called_out() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, men=80, initial_men=100),
            _unit(2, 2, 10, 0, men=40, initial_men=None),
            _unit(1, 1, 500, 0, men=10, initial_men=10),
        ],
    )
    assert "ours a2 men 120/100 unk 1 units 2 skipped 0" in build_report(state)


def test_unreadable_lines_are_noted() -> None:
    state = BattleState(tick=4, units=[_unit(2, 1, 0, 0)], skipped_lines=2)
    assert build_report(state).startswith("tick 4 unreadable 2\n")


def test_reflex_lines_tell_the_general_what_the_script_did() -> None:
    state = BattleState(
        tick=4,
        units=[_unit(2, 3, 0, 0)],
        reflexes=[
            Reflex(unit=3, action=ReflexKind.square),
            Reflex(unit=3, action=ReflexKind.unsquare),
            Reflex(unit=3, action=ReflexKind.face),
        ],
    )
    report = build_report(state)
    assert "unit 3 formed square (reflex)" in report
    assert "unit 3 left square (reflex)" in report
    assert "unit 3 turned to face (reflex)" in report
    assert report.index("unit 3 formed square (reflex)") < report.index(
        "unit 3 left square (reflex)"
    )


def _offset(degrees: float, meters: float = 100.0) -> tuple[float, float]:
    radians = math.radians(degrees)
    return meters * math.sin(radians), meters * math.cos(radians)


@pytest.mark.parametrize(
    ("bearing", "enemy_degrees", "side"),
    [
        (0.0, 0.0, "front"),
        (0.0, 45.0, "front"),
        (0.0, 315.0, "front"),
        (0.0, 45.01, "right"),
        (0.0, 90.0, "right"),
        (0.0, 135.0, "right"),
        (0.0, 135.01, "rear"),
        (0.0, 180.0, "rear"),
        (0.0, 224.99, "rear"),
        (0.0, 225.0, "left"),
        (0.0, 270.0, "left"),
        (0.0, 314.99, "left"),
    ],
)
def test_facing_side_boundaries(bearing: float, enemy_degrees: float, side: str) -> None:
    dx, dz = _offset(enemy_degrees)
    assert facing_side(bearing, dx, dz) == side


@pytest.mark.parametrize(
    ("bearing", "enemy_degrees", "side"),
    [
        (0.0, 10.0, "front"),
        (360.0, 10.0, "front"),
        (350.0, 10.0, "front"),
        (10.0, 350.0, "front"),
        (350.0, 80.0, "right"),
        (10.0, 280.0, "left"),
        (1.0, 180.0, "rear"),
        (359.0, 180.0, "rear"),
        (90.0, 0.0, "left"),
        (90.0, 180.0, "right"),
    ],
)
def test_facing_side_wraps_around_0_and_360(
    bearing: float, enemy_degrees: float, side: str
) -> None:
    dx, dz = _offset(enemy_degrees)
    assert facing_side(bearing, dx, dz) == side


def test_nearest_enemy_shows_the_side_when_bearing_is_known() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, bearing=0.0),
            _unit(1, 1, 85, 0),
        ],
    )
    assert "near a1.1.1 85m E (on right)" in build_report(state)


def test_missing_bearing_leaves_the_facing_tag_off() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0),
            _unit(1, 1, 85, 0),
        ],
    )
    report = build_report(state)
    assert "near a1.1.1 85m E" in report
    assert "(on " not in report
    assert _flag(report, "flanked") == "flanked: none"


def test_flanked_lists_units_shot_from_the_side_or_rear() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 6, 0, 0, bearing=0.0),
            _unit(2, 9, 40, 0, bearing=0.0),
            _unit(1, 4, -85, 0),
            _unit(1, 12, 40, -120),
        ],
    )
    report = build_report(state)
    assert _flag(report, "flanked") == (
        "flanked: a2.1.6 left by a1.1.4 85m; a2.1.9 rear by a1.1.12 120m"
    )
    assert report.index("cav300:") < report.index("flanked:")
    assert report.index("flanked:") < report.index("reserve:")
    assert report.index("reserve:") < report.index("cavalry:")
    assert report.index("cavalry:") < report.index("below50:")
    assert report.index("below50:") < report.index("idle:")
    assert report.index("idle:") < report.index("guns_threat:")
    assert report.index("guns_threat:") < report.index("battle:")


def test_flanked_ignores_a_front_shot_and_a_far_flank() -> None:
    front = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, bearing=0.0),
            _unit(1, 1, 0, 85),
        ],
    )
    far = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, bearing=0.0),
            _unit(1, 1, 151, 0),
        ],
    )
    assert "near a1.1.1 85m N (on front)" in build_report(front)
    assert _flag(build_report(front), "flanked") == "flanked: none"
    assert _flag(build_report(far), "flanked") == "flanked: none"


def test_flanked_only_when_the_nearest_enemy_is_on_a_side_or_rear() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, bearing=0.0),
            _unit(1, 1, 0, 50),
            _unit(1, 2, 80, 0),
        ],
    )
    report = build_report(state)
    assert "near a1.1.1 50m N (on front)" in report
    assert _flag(report, "flanked") == "flanked: none"


def test_near_and_flanked_skip_routing_enemies() -> None:
    side_only = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, bearing=0.0),
            _unit(1, 1, 40, 0, routing=True),
            _unit(1, 2, 0, 90),
        ],
    )
    report = build_report(side_only)
    assert "near a1.1.2 90m N (on front)" in report
    assert "near a1.1.1" not in report
    assert _flag(report, "flanked") == "flanked: none"

    standing_flank = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, bearing=0.0),
            _unit(1, 1, 40, 0, routing=True),
            _unit(1, 2, 85, 0),
        ],
    )
    report = build_report(standing_flank)
    assert "near a1.1.2 85m E (on right)" in report
    assert _flag(report, "flanked") == "flanked: a2.1.1 right by a1.1.2 85m"

    only_routing = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, bearing=0.0),
            _unit(1, 1, 40, 0, routing=True),
        ],
    )
    report = build_report(only_routing)
    assert "near none" in report
    assert _flag(report, "flanked") == "flanked: none"


def test_flanked_lists_closest_first_and_caps_at_eight() -> None:
    units: list[Unit] = []
    for index in range(1, 10):
        units.append(_unit(2, index, index * 400, 0, bearing=0.0))
        units.append(_unit(1, index, index * 400 + 40 + index, 0))
    report = build_report(BattleState(tick=1, units=units))
    line = _flag(report, "flanked")
    assert line.startswith("flanked: a2.1.1 right by a1.1.1 41m;")
    assert "a2.1.8 right by a1.1.8 48m" in line
    assert "a2.1.9" not in line
    assert line.endswith("; +1 more")
    assert line.count(" by ") == 8

    closer_later = BattleState(
        tick=1,
        units=[
            _unit(2, 1, 0, 0, bearing=0.0),
            _unit(2, 2, 200, 0, bearing=0.0),
            _unit(1, 1, 120, 0),
            _unit(1, 2, 250, 0),
        ],
    )
    assert _flag(build_report(closer_later), "flanked") == (
        "flanked: a2.1.2 right by a1.1.2 50m; a2.1.1 right by a1.1.1 120m"
    )


def test_replay_fixture_builds_a_report() -> None:
    path = FIXTURES / "replay" / "commander_full" / "state_tick00150.txt"
    report = build_report(parse_state(path.read_bytes().decode("ascii")))
    assert report.startswith("tick 150\n")
    assert "flanked:" in report
    assert "(on " in report
