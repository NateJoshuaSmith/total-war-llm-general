"""Pull a broken infantry line back into a facing-the-enemy row."""

from collections.abc import Collection, Mapping

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import MoveIntent
from tw_general.services.line_order import (
    LineFront,
    enemy_centroid,
    is_light_infantry,
    line_width,
)
from tw_general.services.line_orders import line_row_facing
from tw_general.services.report import distance
from tw_general.services.unit_abilities import AbilityBook

REGROUP_MARK = "regroup"
REGROUP_FACE_DEG = 40.0
REGROUP_SLOT_M = 30.0
REGROUP_ENGAGE_M = 120.0
REGROUP_COOLDOWN_S = 60.0
REGROUP_BACK_M = 15.0
REGROUP_ENEMY_INF_M = 85.0
REGROUP_MIN_LINE = 3


def regroup_orders(
    state: BattleState,
    our_alliance: int,
    *,
    abilities: AbilityBook | None = None,
    squared: Collection[int] = (),
    ordered: Collection[int] = (),
    owned: Collection[int] | None = None,
    cooldown_until: Mapping[int, float] | None = None,
    lost_men: Collection[int] = (),
    now_s: float = 0.0,
    front: LineFront | None = None,
) -> list[MoveIntent]:
    """Turn or close up idle line infantry when the row has broken.

    A unit is left alone when it is not line infantry, is fighting, already
    has an order, is still on cooldown, or the line has fewer than three
    living units. A unit more than 30 m from its slot walks to that slot.
    Only a unit already at its slot is turned in place. A close-up never
    walks more than 15 m away from the enemy, and never to a point within
    85 m of enemy infantry. Without a saved line template, regroup does
    nothing.
    """
    if front is None or not front.has_template():
        return []
    front.upkeep(state, our_alliance, squared)
    if not front.has_template():
        return []
    line = _line_infantry(state, our_alliance, abilities)
    if len(line) < REGROUP_MIN_LINE:
        return []
    square = set(squared)
    busy = set(ordered)
    allowed = None if owned is None else set(owned)
    cooling = {} if cooldown_until is None else cooldown_until
    hurt = set(lost_men)
    enemy = enemy_centroid(state, our_alliance)
    foes = _living_enemies(state, our_alliance)
    enemy_inf = [unit for unit in foes if unit.type is UnitType.inf]
    width = line_width(front.spacing)
    if front.z is None:
        return []
    angle = line_row_facing(state, our_alliance, front)
    orders: list[MoveIntent] = []
    for unit in sorted(line, key=lambda item: item.index):
        if not _eligible(unit, square, busy, allowed, cooling, hurt, foes, now_s):
            continue
        slot = front.slot_of(unit.index)
        if slot is None:
            continue
        move = _fix(unit, slot, enemy, enemy_inf, width, angle)
        if move is not None:
            orders.append(move)
    return orders


def _eligible(
    unit: Unit,
    square: set[int],
    busy: set[int],
    allowed: set[int] | None,
    cooling: Mapping[int, float],
    hurt: set[int],
    foes: list[Unit],
    now_s: float,
) -> bool:
    if unit.index in square or unit.index in busy or unit.index in hurt:
        return False
    if allowed is not None and unit.index not in allowed:
        return False
    until = cooling.get(unit.index)
    if until is not None and now_s < until:
        return False
    return not _engaged(unit, foes)


def _fix(
    unit: Unit,
    slot: tuple[float, float],
    enemy: tuple[float, float] | None,
    enemy_inf: list[Unit],
    width: float,
    angle: float,
) -> MoveIntent | None:
    slot_x, slot_z = slot
    if distance(unit.x, unit.z, slot_x, slot_z) <= REGROUP_SLOT_M:
        if unit.bearing is None or _off_by(unit.bearing, angle) <= REGROUP_FACE_DEG:
            return None
        if _too_close(unit.x, unit.z, enemy_inf):
            return None
        return _walk(unit.index, unit.x, unit.z, angle, width)
    if _too_close(slot_x, slot_z, enemy_inf):
        return None
    if _backs_up(unit, slot_x, slot_z, enemy):
        return None
    return _walk(unit.index, slot_x, slot_z, angle, width)


def _walk(unit: int, x: float, z: float, angle: float, width: float) -> MoveIntent:
    return MoveIntent(unit=unit, x=x, z=z, run=False, angle=angle, width=width)


def _line_infantry(
    state: BattleState,
    our_alliance: int,
    abilities: AbilityBook | None,
) -> list[Unit]:
    found: dict[int, Unit] = {}
    for unit in state.units:
        if unit.alliance != our_alliance or unit.army != 1:
            continue
        if unit.index in found:
            continue
        if not _line_unit(unit, abilities):
            continue
        found[unit.index] = unit
    return list(found.values())


def _line_unit(unit: Unit, abilities: AbilityBook | None) -> bool:
    if unit.type is not UnitType.inf:
        return False
    if unit.gone or unit.men <= 0 or unit.shattered or unit.routing:
        return False
    if _is_general(unit) or is_light_infantry(unit, abilities):
        return False
    return True


def _living_enemies(state: BattleState, our_alliance: int) -> list[Unit]:
    return [
        unit
        for unit in state.units
        if unit.alliance != our_alliance and unit.army == 1 and unit.men > 0 and not unit.gone
    ]


def _engaged(unit: Unit, foes: list[Unit]) -> bool:
    return any(distance(unit.x, unit.z, foe.x, foe.z) <= REGROUP_ENGAGE_M for foe in foes)


def _too_close(x: float, z: float, enemy_inf: list[Unit]) -> bool:
    return any(distance(x, z, foe.x, foe.z) <= REGROUP_ENEMY_INF_M for foe in enemy_inf)


def _backs_up(
    unit: Unit,
    slot_x: float,
    slot_z: float,
    enemy: tuple[float, float] | None,
) -> bool:
    if enemy is None:
        return False
    now = distance(unit.x, unit.z, enemy[0], enemy[1])
    dest = distance(slot_x, slot_z, enemy[0], enemy[1])
    return dest > now + REGROUP_BACK_M


def _off_by(bearing: float, wanted: float) -> float:
    delta = abs(bearing - wanted) % 360.0
    return min(delta, 360.0 - delta)


def _is_general(unit: Unit) -> bool:
    return unit.index == 1 and unit.type is UnitType.cav
