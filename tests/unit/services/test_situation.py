from pathlib import Path

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.repositories.battle_files import BattleRepository
from tw_general.services.situation import situation_line

BATTLES = Path(__file__).resolve().parents[3] / "eval" / "battles"


def _unit(alliance: int, index: int, men: int = 100) -> Unit:
    return Unit(
        alliance=alliance,
        army=1,
        index=index,
        x=0.0,
        z=0.0,
        men=men,
        initial_men=100,
        type=UnitType.inf,
    )


def _state(tick: int = 10, ours: int = 799, theirs: int = 775) -> BattleState:
    return BattleState(
        tick=tick,
        units=[_unit(1, 1, ours), _unit(2, 1, theirs)],
    )


def test_test5_situation_says_waiting_does_not_win() -> None:
    battle = BattleRepository().read(BATTLES / "test5.json")
    assert battle.our_side == 0
    assert battle.timeout_winner == 0
    line = situation_line(
        _state(),
        battle.our_alliance,
        timeout_winner=battle.timeout_winner,
        our_side=battle.our_side,
    )
    assert line.startswith("situation: ")
    assert "game clock favours us" in line
    assert "waiting does not win" in line
    assert "need 2x or a rout" in line
    assert "men 799 v 775" in line
    assert "1.03x" in line
    assert "left" in line


def test_test7_situation_clock_favours_us_but_waiting_does_not_win() -> None:
    battle = BattleRepository().read(BATTLES / "test7.json")
    assert battle.timeout_winner == battle.our_side
    line = situation_line(
        _state(),
        battle.our_alliance,
        timeout_winner=battle.timeout_winner,
        our_side=battle.our_side,
    )
    assert "clock favours us" in line
    assert "waiting does not win" in line


def test_test8_situation_clock_favours_enemy() -> None:
    battle = BattleRepository().read(BATTLES / "test8.json")
    assert battle.timeout_winner != battle.our_side
    line = situation_line(
        _state(),
        battle.our_alliance,
        timeout_winner=battle.timeout_winner,
        our_side=battle.our_side,
    )
    assert "clock favours enemy" in line
    assert "waiting does not win" in line


def test_unknown_battle_says_clock_unknown() -> None:
    line = situation_line(_state(), 1)
    assert "clock unknown" in line
    assert "waiting does not win" in line
    assert "men 799 v 775" in line
    assert "1.03x" in line


def test_have_2x_does_not_say_waiting_does_not_win() -> None:
    battle = BattleRepository().read(BATTLES / "test5.json")
    line = situation_line(
        _state(ours=1600, theirs=775),
        battle.our_alliance,
        timeout_winner=battle.timeout_winner,
        our_side=battle.our_side,
    )
    assert "have 2x" in line
    assert "waiting does not win" not in line
    assert "clock favours us" in line


def test_time_left_counts_down_from_the_cap() -> None:
    line = situation_line(_state(tick=10), 1, time_cap_s=25 * 60, elapsed_s=30)
    assert line.endswith("24:30 left")


def test_time_left_uses_a_six_minute_cap() -> None:
    line = situation_line(_state(tick=10), 1, time_cap_s=6 * 60, elapsed_s=30)
    assert line.endswith("5:30 left")


def test_time_left_ignores_the_tick_number() -> None:
    line = situation_line(_state(tick=200), 1, time_cap_s=8 * 60, elapsed_s=120)
    assert line.endswith("6:00 left")
