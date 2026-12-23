"""Opportunity lines for the commander: at most three short openings."""

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.services.report import distance, facing_side

GUN_GUARD_M = 120.0
WAVER_FRACTION = 0.30
WAVER_WINDOW_S = 60.0
FLANK_OPEN_M = 200.0
CAVALRY_FREE_M = 300.0
MAX_OPPORTUNITIES = 3
SCRIPT_TICK_S = 3.0


def opportunities_line(
    state: BattleState,
    our_alliance: int,
    history: list[tuple[int, dict[tuple[int, int, int], int]]] | None = None,
) -> str | None:
    """``opportunities: ...`` with at most 3 items, or None when there are none."""
    found = opportunities(state, our_alliance, history)
    if not found:
        return None
    return "opportunities: " + "; ".join(found)


def opportunities(
    state: BattleState,
    our_alliance: int,
    history: list[tuple[int, dict[tuple[int, int, int], int]]] | None = None,
) -> list[str]:
    """Short openings, strongest first, capped at ``MAX_OPPORTUNITIES``."""
    ours = [unit for unit in state.units if unit.alliance == our_alliance and _fighting(unit)]
    enemies = [unit for unit in state.units if unit.alliance != our_alliance and _fighting(unit)]
    found: list[str] = []
    found.extend(_unguarded_guns(enemies))
    found.extend(_wavering(enemies, state.tick, history or []))
    flank = _open_flank(ours, enemies)
    if flank is not None:
        found.append(flank)
    found.extend(_free_cavalry(ours, enemies))
    return found[:MAX_OPPORTUNITIES]


def enemy_men_snapshot(state: BattleState, our_alliance: int) -> dict[tuple[int, int, int], int]:
    """Living enemy men by unit key, for the wavering check."""
    return {
        (unit.alliance, unit.army, unit.index): unit.men
        for unit in state.units
        if unit.alliance != our_alliance and _fighting(unit)
    }


def _unguarded_guns(enemies: list[Unit]) -> list[str]:
    infantry = [unit for unit in enemies if unit.type is UnitType.inf]
    lines: list[str] = []
    guns = [unit for unit in enemies if unit.type is UnitType.art]
    guns.sort(key=lambda unit: (unit.alliance, unit.army, unit.index))
    for gun in guns:
        if _any_within(gun, infantry, GUN_GUARD_M):
            continue
        ident = _unit_id(gun)
        lines.append(f"enemy gun {ident} unguarded: line_attack {ident}")
    return lines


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
        lines.append(f"enemy {ident} wavering (lost {percent}% in 60 s): line_attack {ident}")
    return lines


def _open_flank(ours: list[Unit], enemies: list[Unit]) -> str | None:
    infantry = [unit for unit in enemies if unit.type is UnitType.inf and unit.bearing is not None]
    infantry.sort(key=lambda unit: (unit.alliance, unit.army, unit.index))
    for unit in infantry:
        for side in ("right", "left"):
            if _flank_open(unit, side, ours):
                ident = _unit_id(unit)
                return (
                    f"enemy {side} flank open (nothing within 200 m of {ident}'s {side}): "
                    f"line_shift or detach"
                )
    return None


def _flank_open(unit: Unit, side: str, ours: list[Unit]) -> bool:
    assert unit.bearing is not None
    for other in ours:
        gap = distance(unit.x, unit.z, other.x, other.z)
        if gap > FLANK_OPEN_M:
            continue
        if facing_side(unit.bearing, other.x - unit.x, other.z - unit.z) == side:
            return False
    return True


def _free_cavalry(ours: list[Unit], enemies: list[Unit]) -> list[str]:
    enemy_cav = [unit for unit in enemies if unit.type is UnitType.cav]
    lines: list[str] = []
    cavalry = [
        unit
        for unit in ours
        if unit.type is UnitType.cav and not (unit.army == 1 and unit.index == 1)
    ]
    cavalry.sort(key=lambda unit: (unit.alliance, unit.army, unit.index))
    for unit in cavalry:
        if _any_within(unit, enemy_cav, CAVALRY_FREE_M):
            continue
        lines.append(f"our cavalry {_unit_id(unit)} free (no enemy cavalry within 300 m)")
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
