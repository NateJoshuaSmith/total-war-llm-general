import json
from pathlib import Path

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.models.wing import Wing, WingRoster
from tw_general.repositories.wing_roster import WingRosterRepository
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.contact import ContactTrack
from tw_general.services.line_order import LineFront
from tw_general.services.opportunities import opportunities_line
from tw_general.services.report import build_change_report, build_report, label_report
from tw_general.services.situation import situation_line
from tw_general.services.state_parser import parse_state
from tw_general.services.wing_loops import WingLoops

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
REPLAY = FIXTURES / "replay"
TEST4 = FIXTURES / "change_reports" / "test4"


def _unit(
    alliance: int,
    index: int,
    x: float,
    z: float,
    *,
    men: int = 100,
    initial_men: int | None = 100,
    ammo: int | None = 10,
    routing: bool | None = False,
    gone: bool = False,
    kind: UnitType = UnitType.inf,
    bearing: float | None = 0.0,
) -> Unit:
    return Unit(
        alliance=alliance,
        army=1,
        index=index,
        x=x,
        z=z,
        men=0 if gone else men,
        initial_men=initial_men,
        type=kind,
        ammo=ammo,
        routing=routing,
        gone=gone,
        bearing=bearing,
    )


def _state(tick: int, *units: Unit, reflexes: list[Reflex] | None = None) -> BattleState:
    return BattleState(tick=tick, units=list(units), reflexes=reflexes or [])


def _pair() -> tuple[BattleState, BattleState]:
    previous = _state(
        1,
        _unit(2, 1, 0, 0),
        _unit(2, 2, 40, 0),
        _unit(2, 3, 80, 0),
        _unit(1, 1, 0, 400),
        _unit(1, 2, 40, 400),
    )
    current = _state(
        2,
        _unit(2, 1, 0, 0),
        _unit(2, 2, 40, 0),
        _unit(2, 3, 80, 0),
        _unit(1, 1, 0, 400),
        _unit(1, 2, 40, 400),
    )
    return previous, current


def _enemy_front(state: BattleState, our_alliance: int = 2) -> str | None:
    track = ContactTrack()
    front = LineFront()
    track.observe(state, our_alliance, front)
    return track.enemy_front_text(state, our_alliance, front)


def test_a_move_under_10m_stays_collapsed() -> None:
    previous, current = _pair()
    moved = current.units[0].model_copy(update={"z": 9.9})
    current = current.model_copy(update={"units": [moved, *current.units[1:]]})
    report = build_change_report(current, previous)
    assert "a2.1.1" not in [line.split()[0] for line in report.splitlines() if line.startswith("a")]
    assert "unchanged: a2.1.1, a2.1.2, a2.1.3" in report


def test_a_move_of_10m_is_listed() -> None:
    previous, current = _pair()
    moved = current.units[0].model_copy(update={"z": 10.0})
    current = current.model_copy(update={"units": [moved, *current.units[1:]]})
    report = build_change_report(current, previous)
    assert "a2.1.1 inf 100% (0,10) ok" in report
    assert "unchanged: a2.1.2, a2.1.3" in report


def test_losing_under_5_percent_of_men_stays_collapsed() -> None:
    previous, current = _pair()
    hurt = current.units[1].model_copy(update={"men": 96})
    current = current.model_copy(update={"units": [current.units[0], hurt, *current.units[2:]]})
    report = build_change_report(current, previous)
    assert "a2.1.2 inf" not in report
    assert "unchanged: a2.1.1, a2.1.2, a2.1.3" in report


def test_losing_5_percent_of_men_is_listed() -> None:
    previous, current = _pair()
    hurt = current.units[1].model_copy(update={"men": 95})
    current = current.model_copy(update={"units": [current.units[0], hurt, *current.units[2:]]})
    report = build_change_report(current, previous)
    assert "a2.1.2 inf 95% (40,0) ok" in report
    assert "unchanged: a2.1.1, a2.1.3" in report


def test_routing_ammo_low_square_and_gone_are_listed() -> None:
    previous, current = _pair()
    routing = current.units[0].model_copy(update={"routing": True})
    low = current.units[1].model_copy(update={"ammo": 3})
    gone = current.units[2].model_copy(update={"gone": True, "men": 0})
    current = current.model_copy(update={"units": [routing, low, gone, *current.units[3:]]})
    report = build_change_report(
        current,
        previous,
        squared={1},
        previous_squared=set(),
    )
    assert "a2.1.1 inf 100% (0,0) routing" in report
    assert "a2.1.2 inf 100% (40,0) ammo-low" in report
    assert "a2.1.3 inf gone" in report
    assert "unchanged: none" in report


def test_a_unit_in_contact_is_listed_even_when_it_did_not_move() -> None:
    previous = _state(1, _unit(2, 1, 0, 0), _unit(1, 1, 0, 80))
    current = _state(2, _unit(2, 1, 0, 0), _unit(1, 1, 0, 80))
    report = build_change_report(current, previous)
    assert "a2.1.1 inf 100% (0,0) ok" in report
    assert "within150: a2.1.1" in report
    assert "unchanged: none" in report


def test_enemy_units_that_did_not_change_collapse_to_a_count() -> None:
    previous, current = _pair()
    report = build_change_report(current, previous)
    assert "enemy unchanged: 2 units" in report
    assert "a1.1.1" not in report
    assert "within150:" in report
    assert "cav300:" in report
    assert "flanked:" in report
    assert "below50:" in report
    assert report.splitlines()[1].startswith("ours a2 ")


def test_summary_lines_always_appear() -> None:
    previous, current = _pair()
    report = build_change_report(current, previous)
    for name in (
        "within150",
        "cav300",
        "flanked",
        "cavalry",
        "below50",
        "idle",
        "guns_threat",
        "battle",
    ):
        assert any(line.startswith(f"{name}:") for line in report.splitlines())
    full = build_report(current)
    assert "ours a2 men" in report
    assert report.splitlines()[1] == full.splitlines()[1]


def _decider(tmp_path: Path, *, every: int = 5) -> CommanderDecider:
    decider = CommanderDecider(
        tmp_path / "commander",
        tmp_path / "run",
        full_report_every=every,
    )
    decider.prepare()
    return decider


def _request(tmp_path: Path, wing: str | None = None) -> dict[str, object]:
    folder = tmp_path / "commander" if wing is None else tmp_path / "commander" / wing
    return json.loads((folder / "request.json").read_text(encoding="utf-8"))


def test_the_first_request_is_full_and_the_next_is_changes(tmp_path: Path) -> None:
    previous, current = _pair()
    decider = _decider(tmp_path)
    decider.decide(previous, "ignored")
    first = _request(tmp_path)
    assert str(first["report"]).splitlines()[1] == "report: full"
    assert first["report"] == label_report(
        build_report(
            previous,
            advance="off",
            enemy_front=_enemy_front(previous),
            situation=situation_line(previous, 2),
            opportunities=opportunities_line(previous, 2, situation=situation_line(previous, 2)),
        ),
        "report: full",
    )
    decider.decide(current, "ignored")
    second = str(_request(tmp_path)["report"])
    assert second.splitlines()[1] == "report: changes since request 1"
    assert "unchanged: a2.1.1, a2.1.2, a2.1.3" in second
    assert "enemy unchanged: 2 units" in second


def test_every_fifth_request_is_full(tmp_path: Path) -> None:
    previous, current = _pair()
    decider = _decider(tmp_path)
    kinds: list[str] = []
    for tick in range(1, 7):
        state = previous if tick == 1 else current.model_copy(update={"tick": tick})
        decider.decide(state, "ignored")
        kinds.append(str(_request(tmp_path)["report"]).splitlines()[1])
    assert kinds == [
        "report: full",
        "report: changes since request 1",
        "report: changes since request 2",
        "report: changes since request 3",
        "report: full",
        "report: changes since request 5",
    ]


def test_a_square_reflex_lists_that_unit(tmp_path: Path) -> None:
    previous, current = _pair()
    decider = _decider(tmp_path)
    decider.decide(previous, "ignored")
    formed = current.model_copy(update={"reflexes": [Reflex(unit=2, action=ReflexKind.square)]})
    decider.decide(formed, "ignored")
    report = str(_request(tmp_path)["report"])
    assert "a2.1.2 inf 100% (40,0) ok" in report
    assert "unit 2 formed square (reflex)" in report
    assert "unchanged: a2.1.1, a2.1.3" in report


def test_an_assign_makes_the_next_general_and_wing_reports_full(tmp_path: Path) -> None:
    units = [
        _unit(2, 1, -40, 0),
        _unit(2, 2, 0, 0),
        _unit(2, 3, 40, 0),
        _unit(1, 1, 0, 400),
    ]
    first = BattleState(tick=1, units=units)
    second = BattleState(tick=2, units=units)
    third = BattleState(tick=3, units=units)
    loops = WingLoops(tmp_path / "commander", tmp_path / "run")
    loops.prepare()
    WingRosterRepository(tmp_path / "commander" / "roster.json").save(
        WingRoster(
            wings=[
                Wing(name="left", units=[1], intent="Hold"),
                Wing(name="right", units=[2], intent="Press"),
            ]
        )
    )
    loops.decide(first, "ignored")
    assert str(_request(tmp_path)["report"]).splitlines()[1] == "report: full"
    loops.decide(second, "ignored")
    assert "changes since request 1" in str(_request(tmp_path)["report"])
    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps(
            {
                "request_id": 2,
                "plan": "Give the left another unit",
                "orders": [{"action": "assign", "wing": "left", "units": [3]}],
            }
        ),
        encoding="utf-8",
    )
    loops.decide(third, "ignored")
    general = str(_request(tmp_path)["report"])
    left = str(_request(tmp_path, "left")["report"])
    right = str(_request(tmp_path, "right")["report"])
    assert general.splitlines()[1] == "report: full"
    assert left.splitlines()[1] == "report: full"
    assert "a2.1.3" in left
    assert right.splitlines()[1] == "report: changes since request 2"


def test_each_wing_compares_with_its_own_last_request(tmp_path: Path) -> None:
    start = [
        _unit(2, 1, -40, 0),
        _unit(2, 2, 40, 0),
        _unit(1, 1, 0, 400),
    ]
    moved_left = [
        _unit(2, 1, -40, 20),
        _unit(2, 2, 40, 0),
        _unit(1, 1, 0, 400),
    ]
    loops = WingLoops(tmp_path / "commander", tmp_path / "run")
    loops.prepare()
    WingRosterRepository(tmp_path / "commander" / "roster.json").save(
        WingRoster(
            wings=[
                Wing(name="left", units=[1], intent="Hold"),
                Wing(name="right", units=[2], intent="Press"),
            ]
        )
    )
    loops.decide(BattleState(tick=1, units=start), "ignored")
    loops.decide(BattleState(tick=2, units=moved_left), "ignored")
    left = str(_request(tmp_path, "left")["report"])
    right = str(_request(tmp_path, "right")["report"])
    assert "a2.1.1 inf 100% (-40,20) ok" in left
    assert "unchanged: none" in left
    assert "a2.1.2" not in [line.split()[0] for line in right.splitlines() if line.startswith("a")]
    assert "unchanged: a2.1.2" in right
    assert "report: changes since request 1" in left
    assert "report: changes since request 1" in right


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def _ratios(folder: Path, our_alliance: int) -> tuple[list[int], list[int], list[float]]:
    paths = sorted(folder.glob("*.txt"))
    states = [parse_state(path.read_bytes().decode("ascii")) for path in paths]
    full_sizes: list[int] = []
    change_sizes: list[int] = []
    ratios: list[float] = []
    previous = states[0]
    for state in states[1:]:
        full = build_report(state, our_alliance=our_alliance)
        change = build_change_report(state, previous, our_alliance=our_alliance)
        full_sizes.append(len(full))
        change_sizes.append(len(change))
        ratios.append(len(change) / len(full))
        previous = state
    return full_sizes, change_sizes, ratios


def test_change_reports_are_at_least_40_percent_shorter() -> None:
    samples: list[tuple[str, Path, int]] = [
        ("replay/test1", REPLAY / "test1", 2),
        ("replay/commander_full", REPLAY / "commander_full", 2),
        ("test4", TEST4, 1),
    ]
    printed: list[str] = []
    all_full: list[int] = []
    all_change: list[int] = []
    for name, folder, alliance in samples:
        assert folder.is_dir(), name
        full_sizes, change_sizes, ratios = _ratios(folder, alliance)
        assert ratios, name
        median_full = _median([float(size) for size in full_sizes])
        median_change = _median([float(size) for size in change_sizes])
        shorter = 1.0 - (median_change / median_full)
        printed.append(
            f"{name}: median full {median_full:.0f}, median change {median_change:.0f}, "
            f"{shorter:.0%} shorter"
        )
        all_full.extend(full_sizes)
        all_change.extend(change_sizes)
        if name == "test4":
            assert shorter >= 0.40, printed[-1]
    median_full = _median([float(size) for size in all_full])
    median_change = _median([float(size) for size in all_change])
    shorter = 1.0 - (median_change / median_full)
    printed.append(
        f"all: median full {median_full:.0f}, median change {median_change:.0f}, "
        f"{shorter:.0%} shorter"
    )
    assert shorter >= 0.40, printed[-1]
    print("\n".join(printed))
