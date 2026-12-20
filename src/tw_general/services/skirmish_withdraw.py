"""Pull skirmishers behind the line when the enemy gets too close."""

from collections.abc import Collection

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import MoveIntent
from tw_general.services.line_order import (
    SKIRMISH_WIDTH_M,
    LineFront,
    ahead_sign,
    enemy_centroid,
    facing_enemy,
    skirmishers,
)
from tw_general.services.report import distance
from tw_general.services.unit_abilities import AbilityBook

WITHDRAW_MARK = "withdraw"
WITHDRAW_INF_M = 120.0
WITHDRAW_CAV_M = 250.0
WITHDRAW_BEHIND_M = 15.0
WITHDRAW_SLOT_M = 15.0


def withdraw_orders(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    moved: Collection[int],
    abilities: AbilityBook | None = None,
    *,
    owned: Collection[int] | None = None,
) -> list[MoveIntent]:
    """Run each threatened skirmisher to 15 m behind the last line.

    A skirmisher is light infantry kept out of the row. Living enemy infantry
    within 120 m, or cavalry within 250 m, triggers the fall-back. A unit the
    model already moved this decision is left alone. After falling back the
    unit stays behind the line until the next line order.
    """
    if front.z is None:
        return []
    busy = set(moved)
    allowed = None if owned is None else set(owned)
    enemy = enemy_centroid(state, our_alliance)
    sign = ahead_sign(front.z, enemy)
    dest_z = front.z - WITHDRAW_BEHIND_M * sign
    foes = [
        unit
        for unit in state.units
        if unit.alliance != our_alliance
        and unit.army == 1
        and unit.men > 0
        and not unit.gone
        and not unit.shattered
        and unit.type in (UnitType.inf, UnitType.cav)
    ]
    orders: list[MoveIntent] = []
    for unit in skirmishers(state, our_alliance, abilities):
        if unit.index in busy:
            continue
        if allowed is not None and unit.index not in allowed:
            continue
        if unit.index in front.withdrawn and _behind(unit, front.z, sign):
            continue
        if not threatened(unit, foes):
            continue
        if distance(unit.x, unit.z, unit.x, dest_z) <= WITHDRAW_SLOT_M and _behind(
            unit, front.z, sign
        ):
            front.withdrawn.add(unit.index)
            continue
        orders.append(
            MoveIntent(
                unit=unit.index,
                x=unit.x,
                z=dest_z,
                run=True,
                angle=facing_enemy(unit.x, dest_z, enemy),
                width=SKIRMISH_WIDTH_M,
            )
        )
    return orders


def threatened(unit: Unit, foes: list[Unit]) -> bool:
    """True when living enemy infantry is within 120 m or cavalry within 250 m."""
    for foe in foes:
        gap = distance(unit.x, unit.z, foe.x, foe.z)
        if foe.type is UnitType.inf and gap <= WITHDRAW_INF_M:
            return True
        if foe.type is UnitType.cav and gap <= WITHDRAW_CAV_M:
            return True
    return False


def _behind(unit: Unit, line_z: float, sign: float) -> bool:
    return (line_z - unit.z) * sign > 0.0
