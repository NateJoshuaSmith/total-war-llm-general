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
    clock = _clock_text(timeout_winner, our_side)
    ratio = _ratio_text(ours, theirs)
    need = "have 2x" if _has_2x(ours, theirs) else "need 2x"
    left = _time_left(state.tick, time_cap_s)
    return f"situation: {clock}; men {ours} v {theirs} ({ratio}x, {need}); {left}"


def _clock_text(timeout_winner: int | None, our_side: int | None) -> str:
    if timeout_winner not in (0, 1) or our_side not in (0, 1):
        return "clock unknown"
    if enemy_wins_on_time(timeout_winner, our_side):
        return "clock favours enemy (draw = loss for us; waiting loses)"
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
