"""Who won a full battle, and what the general did during it. Pure functions."""

import math
from collections.abc import Iterable, Mapping

from tw_general.models.battle_state import BattleState
from tw_general.services.battle_over import beaten_alliances

# Napoleon's battle phases after the fighting (CA's scripts name them like this).
END_PHASES = ("VictoryCountdown", "Complete")


def men_by_side(state: BattleState, our_alliance: int) -> dict[str, int]:
    """Men still alive on our side and theirs, every army counted."""
    ours = sum(max(unit.men, 0) for unit in state.units if unit.alliance == our_alliance)
    theirs = sum(max(unit.men, 0) for unit in state.units if unit.alliance != our_alliance)
    return {"ours": ours, "theirs": theirs}


def winner(state: BattleState, our_alliance: int) -> str:
    """ours, theirs, or none when neither side (or both) is beaten."""
    beaten = beaten_alliances(state)
    we_lost = our_alliance in beaten
    they_lost = any(alliance != our_alliance for alliance in beaten)
    if they_lost and not we_lost:
        return "ours"
    if we_lost and not they_lost:
        return "theirs"
    return "none"


def percentile(values: list[float], fraction: float) -> float | None:
    """Nearest-rank percentile; None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return ordered[index]


def decision_stats(
    records: Iterable[Mapping[str, object]],
) -> tuple[int, float | None, float | None]:
    """From decisions.jsonl: decisions handled, and request-to-decision seconds (p50, max)."""
    handled = 0
    seconds: list[float] = []
    for record in records:
        if record.get("kind") != "decision":
            continue
        handled += 1
        value = record.get("seconds")
        if isinstance(value, int | float) and not isinstance(value, bool):
            seconds.append(float(value))
    if not seconds:
        return handled, None, None
    return handled, percentile(seconds, 0.5), max(seconds)


def silence_fallbacks(bridge_lines: Iterable[str]) -> int:
    """How often the commander handed our units back to the game's AI."""
    return sum(1 for line in bridge_lines if "general silent:" in line)


def end_phase(line: str) -> str | None:
    """The phase name if this Lua log line says the battle has ended."""
    for phase in END_PHASES:
        if f"phase: {phase}" in line:
            return phase
    return None
