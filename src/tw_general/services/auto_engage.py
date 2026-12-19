import os
from collections.abc import Collection

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import AttackIntent
from tw_general.services.report import distance

AUTO_ENGAGE_ENV = "TWLLM_AUTO_ENGAGE"
AUTO_ENGAGE_MARK = "auto-engage"
AUTO_ENGAGE_M = 400.0
AUTO_ENGAGE_CAP = 3
AUTO_ENGAGE_PER_TARGET = 2
GUN_GUARD_M = 60.0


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
) -> list[AttackIntent]:
    """Attack orders for idle infantry the general left standing.

    Each unit gets the nearest living enemy infantry or cavalry within 400 m.
    Guns, cavalry, squared units, gun guards, and units already given a
    movement order this decision are left alone. At most two auto-engaged
    units share a target, and at most three orders are returned.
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
    orders: list[AttackIntent] = []
    for unit in candidates:
        if len(orders) >= AUTO_ENGAGE_CAP:
            break
        target = _pick_target(unit, enemies, taken)
        if target is None:
            continue
        orders.append(AttackIntent(unit=unit.index, target=target.index, run=True))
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


def _guards_gun(unit: Unit, guns: list[Unit]) -> bool:
    return any(distance(unit.x, unit.z, gun.x, gun.z) <= GUN_GUARD_M for gun in guns)


def _living(unit: Unit) -> bool:
    return unit.men > 0 and not unit.gone


def _unit_id(unit: Unit) -> str:
    return f"a{unit.alliance}.{unit.army}.{unit.index}"
