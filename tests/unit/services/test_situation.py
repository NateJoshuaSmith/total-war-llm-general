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


def test_test5_situation_uses_the_battle_clock() -> None:
    battle = BattleRepository().read(BATTLES / "test5.json")
    line = situation_line(
        _state(),
        battle.our_alliance,
        timeout_winner=battle.timeout_winner,
        our_side=battle.our_side,
    )
    assert line.startswith("situation: ")
    if battle.timeout_winner == battle.our_side:
        assert "clock favours us" in line
        assert "waiting loses" not in line
    else:
        assert "clock favours enemy" in line
        assert "waiting loses" in line
    assert "men 799 v 775" in line
    assert "need 2x" in line
    assert "left" in line


def test_test7_situation_clock_favours_us() -> None:
    battle = BattleRepository().read(BATTLES / "test7.json")
    assert battle.timeout_winner == battle.our_side
    line = situation_line(
        _state(),
        battle.our_alliance,
        timeout_winner=battle.timeout_winner,
        our_side=battle.our_side,
    )
    assert "clock favours us" in line
    assert "waiting loses" not in line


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
    assert "waiting loses" in line


def test_unknown_battle_says_clock_unknown() -> None:
    line = situation_line(_state(), 1)
    assert "clock unknown" in line
    assert "men 799 v 775" in line
    assert "1.03x" in line
    assert "need 2x" in line


def test_time_left_counts_down_from_the_cap() -> None:
    line = situation_line(_state(tick=10), 1, time_cap_s=25 * 60)
    # tick 10 is 30 s of battle, so 24:30 left.
    assert line.endswith("24:30 left")
