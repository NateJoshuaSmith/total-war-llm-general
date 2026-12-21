import json
from pathlib import Path

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.report import (
    IDLE_AFTER_TICKS,
    IdleWatch,
    build_change_report,
    build_report,
)
from tw_general.services.state_parser import parse_state

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
REPLAY = FIXTURES / "replay"


def _unit(
    alliance: int,
    index: int,
    x: float,
    z: float,
    *,
    men: int = 100,
    kind: UnitType = UnitType.inf,
    routing: bool = False,
    gone: bool = False,
    ammo: int | None = 10,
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
        gone=gone,
        ammo=ammo,
        bearing=0.0,
    )


def _state(tick: int, *units: Unit) -> BattleState:
    return BattleState(tick=tick, units=list(units))


def _close_pair() -> tuple[Unit, Unit, Unit]:
    return (
        _unit(2, 1, 0, 0),
        _unit(2, 2, 40, 0, kind=UnitType.art),
        _unit(1, 1, 0, 200),
    )


def _observe_quiet(watch: IdleWatch, units: tuple[Unit, ...], reports: int) -> frozenset[str]:
    idle: frozenset[str] = frozenset()
    for tick in range(1, reports + 1):
        idle = watch.observe(_state(tick, *units), 2)
    return idle


def test_idle_appears_after_20_quiet_reports_with_an_enemy_near() -> None:
    watch = IdleWatch()
    units = _close_pair()
    before = _observe_quiet(watch, units, IDLE_AFTER_TICKS - 1)
    assert before == frozenset()
    idle = watch.observe(_state(IDLE_AFTER_TICKS, *units), 2)
    assert idle == frozenset({"a2.1.1", "a2.1.2"})
    previous = _state(IDLE_AFTER_TICKS - 1, *units)
    current = _state(IDLE_AFTER_TICKS, *units)
    change = build_change_report(current, previous, idle=idle)
    assert "idle: a2.1.1 a2.1.2" in change
    assert "a2.1.1 inf 100% (0,0) ok" in change
    assert "a2.1.2 art 100% (40,0) ok" in change
    assert "unchanged: none" in change
    full = build_report(current, idle=idle)
    assert "idle: a2.1.1 a2.1.2" in full


def test_idle_is_none_before_20_reports_and_when_the_enemy_is_far() -> None:
    watch = IdleWatch()
    near = _close_pair()
    assert _observe_quiet(watch, near, IDLE_AFTER_TICKS - 1) == frozenset()
    far_watch = IdleWatch()
    far = (_unit(2, 1, 0, 0), _unit(1, 1, 0, 800))
    idle = _observe_quiet(far_watch, far, IDLE_AFTER_TICKS)
    assert idle == frozenset()
    report = build_report(_state(1, *near))
    assert "idle: none" in report
    assert len("idle: none\n") <= 60


def test_idle_resets_on_move_loss_state_change_and_an_accepted_order() -> None:
    units = _close_pair()
    watch = IdleWatch()
    assert _observe_quiet(watch, units, IDLE_AFTER_TICKS) == frozenset({"a2.1.1", "a2.1.2"})

    moved = (_unit(2, 1, 0, 10), units[1], units[2])
    assert watch.observe(_state(21, *moved), 2) == frozenset({"a2.1.2"})

    watch = IdleWatch()
    _observe_quiet(watch, units, IDLE_AFTER_TICKS)
    hurt = (_unit(2, 1, 0, 0, men=99), units[1], units[2])
    assert watch.observe(_state(21, *hurt), 2) == frozenset({"a2.1.2"})

    watch = IdleWatch()
    _observe_quiet(watch, units, IDLE_AFTER_TICKS)
    routing = (_unit(2, 1, 0, 0, routing=True), units[1], units[2])
    assert watch.observe(_state(21, *routing), 2) == frozenset({"a2.1.2"})

    watch = IdleWatch()
    _observe_quiet(watch, units, IDLE_AFTER_TICKS)
    watch.note_order(1, 2)
    assert watch.observe(_state(21, *units), 2) == frozenset({"a2.1.2"})


def test_idle_resets_when_rounds_per_man_fall_and_holds_when_ammo_stays_full() -> None:
    enemy = _unit(1, 1, 0, 200)
    firing = IdleWatch()
    idle = frozenset()
    for tick in range(1, IDLE_AFTER_TICKS + 1):
        unit = _unit(2, 1, 0, 0, ammo=1000 - tick)
        idle = firing.observe(_state(tick, unit, enemy), 2)
    assert idle == frozenset()

    full = IdleWatch()
    standing = (_unit(2, 1, 0, 0, ammo=1000), enemy)
    assert _observe_quiet(full, standing, IDLE_AFTER_TICKS) == frozenset({"a2.1.1"})


def test_idle_counts_game_ticks_when_reports_are_4_apart() -> None:
    watch = IdleWatch()
    units = _close_pair()
    idle = frozenset()
    for tick in (1, 5, 9, 13, 17):
        idle = watch.observe(_state(tick, *units), 2)
    assert idle == frozenset()
    idle = watch.observe(_state(21, *units), 2)
    assert idle == frozenset({"a2.1.1", "a2.1.2"})


def test_cavalry_and_routing_units_are_not_idle() -> None:
    watch = IdleWatch()
    units = (
        _unit(2, 1, 0, 0, kind=UnitType.cav),
        _unit(2, 2, 20, 0, routing=True),
        _unit(1, 1, 0, 200),
    )
    assert _observe_quiet(watch, units, IDLE_AFTER_TICKS) == frozenset()


def test_commander_names_idle_units_and_clears_them_after_an_order(tmp_path: Path) -> None:
    units = list(_close_pair())
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", full_report_every=100)
    decider.prepare()
    for tick in range(1, IDLE_AFTER_TICKS + 1):
        decider.decide(_state(tick, *units), "ignored")
    report = json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))[
        "report"
    ]
    assert "idle: a2.1.1 a2.1.2" in str(report)
    assert "a2.1.1 inf 100% (0,0) ok" in str(report)
    (tmp_path / "commander" / "decision.json").write_text(
        json.dumps(
            {
                "request_id": IDLE_AFTER_TICKS,
                "plan": "Use the spare regiment",
                "orders": [{"action": "halt", "unit": 1}],
            }
        ),
        encoding="utf-8",
    )
    decider.decide(_state(IDLE_AFTER_TICKS + 1, *units), "ignored")
    later = str(
        json.loads((tmp_path / "commander" / "request.json").read_text(encoding="utf-8"))["report"]
    )
    assert "idle: none" in later
    assert "idle: a2.1.1" not in later
    assert "idle: a2.1.2" not in later


def _without_idle(report: str) -> str:
    return "".join(line + "\n" for line in report.splitlines() if not line.startswith("idle:"))


def _median(values: list[int]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2


def test_replay_reports_keep_their_length_with_the_idle_line() -> None:
    today: list[int] = []
    now: list[int] = []
    for folder, alliance in ((REPLAY / "test1", 2), (REPLAY / "commander_full", 2)):
        paths = sorted(folder.glob("*.txt"))
        states = [parse_state(path.read_bytes().decode("ascii")) for path in paths]
        previous = states[0]
        watch = IdleWatch()
        for state in states[1:]:
            idle = watch.observe(state, alliance)
            change = build_change_report(state, previous, our_alliance=alliance, idle=idle)
            now.append(len(change))
            today.append(len(_without_idle(change)))
            previous = state
    assert now
    before = _median(today)
    after = _median(now)
    assert after <= before * 1.05
    assert after - before <= 60
