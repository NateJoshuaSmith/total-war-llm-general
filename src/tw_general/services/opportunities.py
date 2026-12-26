"""Opportunity lines for the commander: at most three short openings."""

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.services.report import distance

GUN_GUARD_M = 150.0
GUN_LINE_SLACK_M = 100.0
WAVER_FRACTION = 0.30
WAVER_WINDOW_S = 60.0
CAVALRY_FREE_M = 300.0
MAX_OPPORTUNITIES = 3
MAX_WHEN_SITUATION_LONG = 2
LONG_SITUATION_CHARS = 90
OPENING_CHARS = 56
SCRIPT_TICK_S = 3.0


def opportunities_line(
    state: BattleState,
    our_alliance: int,
    history: list[tuple[int, dict[tuple[int, int, int], int]]] | None = None,
    *,
    situation: str | None = None,
) -> str | None:
    """``opportunities: ...`` with at most 3 items, or None when there are none."""
    found = opportunities(state, our_alliance, history, situation=situation)
    if not found:
        return None
    return "opportunities: " + "; ".join(found)


def opportunities(
    state: BattleState,
    our_alliance: int,
    history: list[tuple[int, dict[tuple[int, int, int], int]]] | None = None,
    *,
    situation: str | None = None,
) -> list[str]:
    """Short openings, strongest first, capped at ``MAX_OPPORTUNITIES``."""
    ours = [unit for unit in state.units if unit.alliance == our_alliance and _fighting(unit)]
    enemies = [unit for unit in state.units if unit.alliance != our_alliance and _fighting(unit)]
    found: list[str] = []
    found.extend(_unguarded_guns(ours, enemies))
    found.extend(_wavering(enemies, state.tick, history or []))
    found.extend(_free_cavalry(ours, enemies))
    limit = MAX_OPPORTUNITIES
    if situation is not None and len(situation) >= LONG_SITUATION_CHARS:
        limit = MAX_WHEN_SITUATION_LONG
    return [_clip(item) for item in found[:limit]]


def enemy_men_snapshot(state: BattleState, our_alliance: int) -> dict[tuple[int, int, int], int]:
    """Living enemy men by unit key, for the wavering check."""
    return {
        (unit.alliance, unit.army, unit.index): unit.men
        for unit in state.units
        if unit.alliance != our_alliance and _fighting(unit)
    }


def _unguarded_guns(ours: list[Unit], enemies: list[Unit]) -> list[str]:
    """Name a gun only when it is alone and not far off on a flank."""
    infantry = [unit for unit in enemies if unit.type is UnitType.inf]
    guards = [unit for unit in enemies if unit.type in (UnitType.inf, UnitType.cav)]
    centre = _line_centre(ours)
    if centre is None:
        return []
    nearest_inf = _nearest_m(centre, infantry)
    lines: list[str] = []
    guns = [unit for unit in enemies if unit.type is UnitType.art]
    guns.sort(key=lambda unit: (unit.alliance, unit.army, unit.index))
    for gun in guns:
        if _any_within(gun, guards, GUN_GUARD_M):
            continue
        gun_m = distance(centre[0], centre[1], gun.x, gun.z)
        if nearest_inf is not None and gun_m > nearest_inf + GUN_LINE_SLACK_M:
            continue
        ident = _unit_id(gun)
        lines.append(f"gun {ident} unguarded: line_attack {ident}")
    return lines


def _line_centre(ours: list[Unit]) -> tuple[float, float] | None:
    infantry = [unit for unit in ours if unit.type is UnitType.inf]
    if not infantry:
        return None
    return (
        sum(unit.x for unit in infantry) / len(infantry),
        sum(unit.z for unit in infantry) / len(infantry),
    )


def _nearest_m(centre: tuple[float, float], units: list[Unit]) -> float | None:
    if not units:
        return None
    return min(distance(centre[0], centre[1], unit.x, unit.z) for unit in units)


def _wavering(
    enemies: list[Unit],
    tick: int,
    history: list[tuple[int, dict[tuple[int, int, int], int]]],
) -> list[str]:
    past = _men_about(history, tick, WAVER_WINDOW_S)
    if past is None:
        return []
    lines: list[str] = []
    ranked = sorted(enemies, key=lambda unit: (unit.alliance, unit.army, unit.index))
    for unit in ranked:
        if unit.routing or unit.shattered:
            continue
        before = past.get((unit.alliance, unit.army, unit.index))
        if before is None or before <= 0:
            continue
        lost = (before - unit.men) / before
        if lost + 1e-12 < WAVER_FRACTION:
            continue
        ident = _unit_id(unit)
        percent = int(round(lost * 100))
        lines.append(f"{ident} wavering {percent}%: line_attack {ident}")
    return lines


def _free_cavalry(ours: list[Unit], enemies: list[Unit]) -> list[str]:
    enemy_cav = [unit for unit in enemies if unit.type is UnitType.cav]
    lines: list[str] = []
    cavalry = [
        unit
        for unit in ours
        # Our battle files put the general at army 1, unit 1. He never fights.
        if unit.type is UnitType.cav and not (unit.army == 1 and unit.index == 1)
    ]
    cavalry.sort(key=lambda unit: (unit.alliance, unit.army, unit.index))
    for unit in cavalry:
        if _any_within(unit, enemy_cav, CAVALRY_FREE_M):
            continue
        lines.append(f"our cavalry {_unit_id(unit)} free")
    return lines


def _men_about(
    history: list[tuple[int, dict[tuple[int, int, int], int]]],
    tick: int,
    window_s: float,
) -> dict[tuple[int, int, int], int] | None:
    need = window_s / SCRIPT_TICK_S
    chosen: dict[tuple[int, int, int], int] | None = None
    for past_tick, men in history:
        if tick - past_tick + 1e-9 >= need:
            chosen = men
    return chosen


def _any_within(unit: Unit, others: list[Unit], limit: float) -> bool:
    return any(distance(unit.x, unit.z, other.x, other.z) <= limit for other in others)


def _fighting(unit: Unit) -> bool:
    return unit.men > 0 and not unit.gone


def _unit_id(unit: Unit) -> str:
    return f"a{unit.alliance}.{unit.army}.{unit.index}"


def _clip(text: str) -> str:
    if len(text) <= OPENING_CHARS:
        return text
    return text[: OPENING_CHARS - 1] + "…"
