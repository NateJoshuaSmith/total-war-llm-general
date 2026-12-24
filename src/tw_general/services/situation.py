"""Situation line for the commander report: clock, men, 2x rule, time left."""

from tw_general.models.battle_state import BattleState
from tw_general.services.line_advance import enemy_wins_on_time

# Full battles stop after this many seconds unless test_run is given another cap.
DEFAULT_TIME_CAP_S = 25 * 60.0
SCRIPT_TICK_S = 3.0
WIN_RATIO = 2.0


def situation_line(
    state: BattleState,
    our_alliance: int,
    *,
    timeout_winner: int | None = None,
    our_side: int | None = None,
    time_cap_s: float = DEFAULT_TIME_CAP_S,
) -> str:
    """One line: who the clock favours, men, the 2x rule, and time left."""
    ours, theirs = _living_men(state, our_alliance)
    has_2x = _has_2x(ours, theirs)
    clock = _clock_text(timeout_winner, our_side, has_2x)
    ratio = _ratio_text(ours, theirs)
    men = f"men {ours} v {theirs} ({ratio}x)"
    if has_2x:
        men = f"men {ours} v {theirs} ({ratio}x, have 2x)"
    left = _time_left(state.tick, time_cap_s)
    return f"situation: {clock}; {men}; {left}"


def _clock_text(timeout_winner: int | None, our_side: int | None, has_2x: bool) -> str:
    known = timeout_winner in (0, 1) and our_side in (0, 1)
    if not has_2x:
        # Our win rule needs more than 2x their men, or a rout. A game time-out
        # at even men is a draw for us, even when the battle file gives us the clock.
        if known and not enemy_wins_on_time(timeout_winner, our_side):
            return "game clock favours us, but waiting does not win (need 2x or a rout)"
        if known:
            return "clock favours enemy; waiting does not win (need 2x or a rout)"
        return "clock unknown; waiting does not win (need 2x or a rout)"
    if not known:
        return "clock unknown"
    if enemy_wins_on_time(timeout_winner, our_side):
        return "clock favours enemy"
    return "clock favours us"


def _living_men(state: BattleState, our_alliance: int) -> tuple[int, int]:
    ours = 0
    theirs = 0
    for unit in state.units:
        if unit.men <= 0 or unit.gone:
            continue
        if unit.alliance == our_alliance:
            ours += unit.men
        else:
            theirs += unit.men
    return ours, theirs


def _ratio_text(ours: int, theirs: int) -> str:
    if theirs <= 0:
        return "inf" if ours > 0 else "1.00"
    return f"{ours / theirs:.2f}"


def _has_2x(ours: int, theirs: int) -> bool:
    if theirs <= 0:
        return ours > 0
    return ours > WIN_RATIO * theirs


def _time_left(tick: int, time_cap_s: float) -> str:
    elapsed = max(tick, 0) * SCRIPT_TICK_S
    left = max(time_cap_s - elapsed, 0.0)
    minutes = int(left // 60)
    seconds = int(left % 60)
    return f"{minutes}:{seconds:02d} left"
