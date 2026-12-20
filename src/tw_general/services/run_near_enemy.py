"""Make accepted moves and attacks run when a living enemy is close."""

from collections.abc import Sequence

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import AttackIntent, MoveIntent, OrderIntent
from tw_general.services.report import distance

RUN_NEAR_ENEMY_M = 150.0


def run_near_enemy(
    state: BattleState,
    our_alliance: int,
    orders: Sequence[OrderIntent],
) -> list[OrderIntent]:
    """Set run true on a move or attack whose unit has a close living enemy.

    A living enemy is infantry or cavalry that is not gone and not shattered,
    within 150 m. Artillery and the general keep the run they were given.
    Units with no such enemy keep their run as given.
    """
    ours = {
        unit.index: unit for unit in state.units if unit.alliance == our_alliance and unit.army == 1
    }
    enemies = [
        unit
        for unit in state.units
        if unit.alliance != our_alliance and unit.army == 1 and _counts_as_near_enemy(unit)
    ]
    updated: list[OrderIntent] = []
    for order in orders:
        if not isinstance(order, (MoveIntent, AttackIntent)) or order.run:
            updated.append(order)
            continue
        unit = ours.get(order.unit)
        if unit is None or _keeps_given_run(unit) or not _enemy_within(unit, enemies):
            updated.append(order)
            continue
        updated.append(order.model_copy(update={"run": True}))
    return updated


def _counts_as_near_enemy(unit: Unit) -> bool:
    return (
        unit.men > 0
        and not unit.gone
        and not unit.shattered
        and unit.type in (UnitType.inf, UnitType.cav)
    )


def _keeps_given_run(unit: Unit) -> bool:
    if unit.type is UnitType.art:
        return True
    return unit.index == 1 and unit.type is UnitType.cav


def _enemy_within(unit: Unit, enemies: Sequence[Unit]) -> bool:
    return any(distance(unit.x, unit.z, enemy.x, enemy.z) <= RUN_NEAR_ENEMY_M for enemy in enemies)
