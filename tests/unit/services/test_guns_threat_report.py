from pathlib import Path

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.report import (
    BattleWatch,
    build_change_report,
    build_report,
)
from tw_general.services.state_parser import parse_state

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
REPLAY = FIXTURES / "replay"
REPORTS = FIXTURES / "reports"
TEST4 = FIXTURES / "change_reports" / "test4"


def _unit(
    alliance: int,
    index: int,
    x: float,
    z: float,
    *,
    men: int = 100,
    kind: UnitType = UnitType.inf,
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
        gone=gone,
        ammo=10,
        bearing=0.0,
    )


def _state(tick: int, *units: Unit) -> BattleState:
    return BattleState(tick=tick, units=list(units))


def _flag(report: str, name: str) -> str:
    prefix = f"{name}:"
    for line in report.splitlines():
        if line.startswith(prefix):
            return line
    raise AssertionError(f"missing {name}")


def test_guns_threat_lists_a_gun_with_cavalry_at_240m() -> None:
    state = _state(
        1,
        _unit(2, 2, 0, 0, kind=UnitType.art),
        _unit(1, 1, 240, 0, kind=UnitType.cav),
    )
    report = build_report(state)
    assert _flag(report, "guns_threat") == "guns_threat: a2.1.2"
    change = build_change_report(state, _state(0, *state.units))
    assert _flag(change, "guns_threat") == "guns_threat: a2.1.2"
    assert "a2.1.2 art 100% (0,0) ok" in change


def test_guns_threat_ignores_cavalry_at_260m_and_infantry_only() -> None:
    far = _state(
        1,
        _unit(2, 2, 0, 0, kind=UnitType.art),
        _unit(1, 1, 260, 0, kind=UnitType.cav),
    )
    infantry = _state(
        1,
        _unit(2, 2, 0, 0, kind=UnitType.art),
        _unit(1, 1, 100, 0, kind=UnitType.inf),
    )
    assert _flag(build_report(far), "guns_threat") == "guns_threat: none"
    assert _flag(build_report(infantry), "guns_threat") == "guns_threat: none"


def test_guns_threat_ignores_dead_and_gone_cavalry() -> None:
    dead = _state(
        1,
        _unit(2, 2, 0, 0, kind=UnitType.art),
        _unit(1, 1, 100, 0, men=0, kind=UnitType.cav),
    )
    gone = _state(
        1,
        _unit(2, 2, 0, 0, kind=UnitType.art),
        _unit(1, 1, 100, 0, kind=UnitType.cav, gone=True),
    )
    assert _flag(build_report(dead), "guns_threat") == "guns_threat: none"
    assert _flag(build_report(gone), "guns_threat") == "guns_threat: none"


def test_battle_hysteresis_holds_the_previous_word() -> None:
    watch = BattleWatch()
    winning = _state(1, _unit(2, 1, 0, 0, men=120), _unit(1, 1, 0, 400, men=100))
    even_after = _state(2, _unit(2, 1, 0, 0, men=100), _unit(1, 1, 0, 400, men=100))
    losing = _state(3, _unit(2, 1, 0, 0, men=80), _unit(1, 1, 0, 400, men=100))
    still_close = _state(4, _unit(2, 1, 0, 0, men=90), _unit(1, 1, 0, 400, men=100))

    assert watch.observe(winning, 2) == "winning"
    assert "battle: winning (ours 120 men, theirs 100, ratio 1.20)" in build_report(
        winning, battle="winning"
    )
    assert watch.observe(even_after, 2) == "winning"
    assert watch.observe(losing, 2) == "losing"
    assert watch.observe(still_close, 2) == "losing"
    watch.clear()
    assert watch.observe(even_after, 2) == "even"


def test_new_lines_appear_in_full_and_change_reports() -> None:
    previous = _state(
        1,
        _unit(2, 2, 0, 0, kind=UnitType.art),
        _unit(1, 1, 400, 0, kind=UnitType.inf),
    )
    current = _state(
        2,
        _unit(2, 2, 0, 0, kind=UnitType.art),
        _unit(1, 1, 400, 0, kind=UnitType.inf),
    )
    full = build_report(current)
    change = build_change_report(current, previous)
    for report in (full, change):
        assert _flag(report, "guns_threat") == "guns_threat: none"
        assert _flag(report, "battle").startswith("battle: ")
        assert report.index("idle:") < report.index("guns_threat:")
        assert report.index("guns_threat:") < report.index("battle:")


def test_replay_and_snapshot_reports_include_the_new_lines() -> None:
    for path in sorted(REPORTS.glob("*.txt")):
        text = path.read_text(encoding="ascii")
        assert "guns_threat:" in text
        assert "battle:" in text
    for folder, alliance in ((REPLAY / "test1", 2), (REPLAY / "commander_full", 2)):
        paths = sorted(folder.glob("*.txt"))
        states = [parse_state(path.read_bytes().decode("ascii")) for path in paths]
        previous = states[0]
        watch = BattleWatch()
        word = watch.observe(states[0], alliance)
        full = build_report(states[0], our_alliance=alliance, battle=word)
        assert "guns_threat:" in full
        assert f"battle: {word} " in full
        for state in states[1:]:
            word = watch.observe(state, alliance)
            full = build_report(state, our_alliance=alliance, battle=word)
            change = build_change_report(state, previous, our_alliance=alliance, battle=word)
            assert "guns_threat:" in full
            assert f"battle: {word} " in full
            assert "guns_threat:" in change
            assert "battle:" in change
            previous = state


def test_commander_reports_keep_battle_hysteresis(tmp_path: Path) -> None:
    decider = CommanderDecider(tmp_path / "commander", tmp_path / "run", full_report_every=100)
    decider.prepare()
    winning = _state(1, _unit(2, 1, 0, 0, men=120), _unit(1, 1, 0, 400, men=100))
    even_after = _state(2, _unit(2, 1, 0, 0, men=100), _unit(1, 1, 0, 400, men=100))
    decider.decide(winning, "ignored")
    first = (tmp_path / "commander" / "request.json").read_text(encoding="utf-8")
    assert "battle: winning (ours 120 men, theirs 100, ratio 1.20)" in first
    decider.decide(even_after, "ignored")
    second = (tmp_path / "commander" / "request.json").read_text(encoding="utf-8")
    assert "battle: winning (ours 100 men, theirs 100, ratio 1.00)" in second
    decider.prepare()
    decider.decide(even_after, "ignored")
    reset = (tmp_path / "commander" / "request.json").read_text(encoding="utf-8")
    assert "battle: even (ours 100 men, theirs 100, ratio 1.00)" in reset


def _without_new_lines(report: str) -> str:
    skip = ("guns_threat:", "battle:")
    return "".join(line + "\n" for line in report.splitlines() if not line.startswith(skip))


def _median(values: list[int]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2


def test_replay_reports_keep_their_length_with_the_new_lines() -> None:
    replay_extra: list[int] = []
    today: list[int] = []
    now: list[int] = []
    samples = (
        (REPLAY / "test1", 2),
        (REPLAY / "commander_full", 2),
        (TEST4, 1),
    )
    for folder, alliance in samples:
        paths = sorted(folder.glob("*.txt"))
        states = [parse_state(path.read_bytes().decode("ascii")) for path in paths]
        watch = BattleWatch()
        for state in states:
            word = watch.observe(state, alliance)
            full = build_report(state, our_alliance=alliance, battle=word)
            extra = len(full) - len(_without_new_lines(full))
            if folder != TEST4:
                replay_extra.append(extra)
            now.append(len(full))
            today.append(len(_without_new_lines(full)))
    assert replay_extra
    assert max(replay_extra) <= 80
    before = _median(today)
    after = _median(now)
    assert after <= before * 1.05
    assert after - before <= 80
