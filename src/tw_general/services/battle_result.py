"""Who won a full battle, and what the general did during it. Pure functions."""

import math
from collections.abc import Iterable, Mapping

from tw_general.models.battle_state import BattleState
from tw_general.services.battle_over import beaten_alliances

# Napoleon's battle phases after the fighting (CA's scripts name them like this).
END_PHASES = ("VictoryCountdown", "Complete")


def men_by_side(state: BattleState, our_alliance: int) -> dict[str, int]:
    """Men still alive on our side and theirs, every army counted."""
    ours = sum(
        max(unit.men, 0) for unit in state.units if unit.alliance == our_alliance and not unit.gone
    )
    theirs = sum(
        max(unit.men, 0) for unit in state.units if unit.alliance != our_alliance and not unit.gone
    )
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


def timeout_winner(men: dict[str, int]) -> str:
    """ours or theirs when one side has more than twice the other's men; else none.

    Exactly twice is not enough. Both sides at zero is a draw.
    """
    ours = men.get("ours", 0)
    theirs = men.get("theirs", 0)
    if ours > 2 * theirs:
        return "ours"
    if theirs > 2 * ours:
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
    """From decisions.jsonl: decisions handled, and request-to-decision seconds (p50, max).

    With wings, this is the general's decisions only. Wing decisions are in
    ``wing_decision_stats``.
    """
    handled = 0
    seconds: list[float] = []
    for record in records:
        if record.get("kind") != "decision" or not _is_general_record(record):
            continue
        handled += 1
        value = record.get("seconds")
        if isinstance(value, int | float) and not isinstance(value, bool):
            seconds.append(float(value))
    if not seconds:
        return handled, None, None
    return handled, percentile(seconds, 0.5), max(seconds)


def wing_decision_stats(
    records: Iterable[Mapping[str, object]],
) -> list[tuple[str, int, float | None]]:
    """Each wing's decision count and p50 request-to-decision seconds.

    Wings are listed in the order they first appear. The general is left out.
    """
    order: list[str] = []
    counts: dict[str, int] = {}
    seconds: dict[str, list[float]] = {}
    for record in records:
        if record.get("kind") != "decision":
            continue
        wing = record.get("wing")
        if not isinstance(wing, str) or not wing or wing == "general":
            continue
        if wing not in counts:
            order.append(wing)
            counts[wing] = 0
            seconds[wing] = []
        counts[wing] += 1
        value = record.get("seconds")
        if isinstance(value, int | float) and not isinstance(value, bool):
            seconds[wing].append(float(value))
    return [(name, counts[name], percentile(seconds[name], 0.5)) for name in order]


def format_wing_metrics(stats: list[tuple[str, int, float | None]]) -> str:
    """One metrics cell: wing count, then decisions and p50 seconds per wing."""
    if not stats:
        return "0"
    parts = [str(len(stats))]
    for name, count, p50 in stats:
        shown = "-" if p50 is None else str(p50)
        parts.append(f"{name} {count} p50 {shown}")
    return "; ".join(parts)


def _is_general_record(record: Mapping[str, object]) -> bool:
    wing = record.get("wing")
    return wing is None or wing == "general"


def silence_fallbacks(bridge_lines: Iterable[str]) -> int:
    """How often the commander handed our units back to the game's AI."""
    return sum(1 for line in bridge_lines if "general silent:" in line)


def end_phase(line: str) -> str | None:
    """The phase name if this Lua log line says the battle has ended."""
    for phase in END_PHASES:
        if f"phase: {phase}" in line:
            return phase
    return None
