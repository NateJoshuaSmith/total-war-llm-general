import math
import os
from collections.abc import Collection

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import MoveIntent
from tw_general.services.report import distance

AUTO_ENGAGE_ENV = "TWLLM_AUTO_ENGAGE"
AUTO_ENGAGE_MARK = "auto-engage"
AUTO_ENGAGE_M = 150.0
AUTO_ENGAGE_CAP = 3
AUTO_ENGAGE_PER_TARGET = 2
GUN_GUARD_M = 60.0
STAND_OFF_M = 85.0
STAND_OFF_HOLD_M = 95.0
STAND_OFF_WIDTH_M = 90.0


def auto_engage_enabled() -> bool:
    """On unless TWLLM_AUTO_ENGAGE is 0."""
    return os.environ.get(AUTO_ENGAGE_ENV, "1") != "0"


def auto_engage_orders(
    state: BattleState,
    our_alliance: int,
    idle: Collection[str],
    squared: Collection[int],
    moved: Collection[int],
    *,
    owned: Collection[int] | None = None,
) -> list[MoveIntent]:
    """Walk idle infantry to musket range of the nearest enemy.

    Each unit gets the nearest living enemy infantry or cavalry within 150 m.
    The walk stops 85 m from that target, facing it, width 90. A unit already
    within 95 m stands and fires, so it gets no order. Units farther from every
    enemy stay where they are. Guns, cavalry, squared units, gun guards, and
    units already given a movement order this decision are left alone. At most
    two auto-engaged units share a target, and at most three orders are returned.
    """
    if not idle:
        return []
    idle_ids = set(idle)
    square = set(squared)
    busy = set(moved)
    allowed = None if owned is None else set(owned)
    ours = [
        unit
        for unit in state.units
        if unit.alliance == our_alliance and unit.army == 1 and _living(unit)
    ]
    guns = [unit for unit in ours if unit.type is UnitType.art]
    enemies = [
        unit
        for unit in state.units
        if unit.alliance != our_alliance
        and unit.army == 1
        and _living(unit)
        and not unit.shattered
        and unit.type in (UnitType.inf, UnitType.cav)
    ]
    candidates = [
        unit
        for unit in ours
        if _unit_id(unit) in idle_ids
        and unit.type is UnitType.inf
        and not unit.shattered
        and unit.index not in square
        and unit.index not in busy
        and (allowed is None or unit.index in allowed)
        and not _guards_gun(unit, guns)
    ]
    candidates.sort(key=lambda unit: unit.index)
    taken: dict[int, int] = {}
    orders: list[MoveIntent] = []
    for unit in candidates:
        if len(orders) >= AUTO_ENGAGE_CAP:
            break
        target = _pick_target(unit, enemies, taken)
        if target is None:
            continue
        move = _stand_off(unit, target)
        if move is None:
            continue
        orders.append(move)
        taken[target.index] = taken.get(target.index, 0) + 1
    return orders


def _pick_target(unit: Unit, enemies: list[Unit], taken: dict[int, int]) -> Unit | None:
    ranked = sorted(
        enemies,
        key=lambda enemy: (distance(unit.x, unit.z, enemy.x, enemy.z), enemy.index),
    )
    for enemy in ranked:
        gap = distance(unit.x, unit.z, enemy.x, enemy.z)
        if gap > AUTO_ENGAGE_M:
            break
        if taken.get(enemy.index, 0) >= AUTO_ENGAGE_PER_TARGET:
            continue
        return enemy
    return None


def _stand_off(unit: Unit, target: Unit) -> MoveIntent | None:
    """A walk to 85 m from the target, on the line from the target to the unit."""
    gap = distance(unit.x, unit.z, target.x, target.z)
    if gap <= STAND_OFF_HOLD_M:
        return None
    x = target.x + STAND_OFF_M * (unit.x - target.x) / gap
    z = target.z + STAND_OFF_M * (unit.z - target.z) / gap
    return MoveIntent(
        unit=unit.index,
        x=x,
        z=z,
        run=False,
        angle=_facing(x, z, target.x, target.z),
        width=STAND_OFF_WIDTH_M,
    )


def _facing(x: float, z: float, target_x: float, target_z: float) -> float:
    dx = target_x - x
    dz = target_z - z
    if dx == 0.0 and dz == 0.0:
        return 0.0
    degrees = math.degrees(math.atan2(dx, dz))
    if degrees < 0.0:
        degrees += 360.0
    return degrees


def _guards_gun(unit: Unit, guns: list[Unit]) -> bool:
    return any(distance(unit.x, unit.z, gun.x, gun.z) <= GUN_GUARD_M for gun in guns)


def _living(unit: Unit) -> bool:
    return unit.men > 0 and not unit.gone


def _unit_id(unit: Unit) -> str:
    return f"a{unit.alliance}.{unit.army}.{unit.index}"
