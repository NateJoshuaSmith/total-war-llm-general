"""Walk a skirmisher back to its spot ahead of the line."""

from collections.abc import Collection, Mapping

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import MoveIntent
from tw_general.services.line_order import (
    SKIRMISH_AHEAD_M,
    SKIRMISH_SPACING_M,
    SKIRMISH_WIDTH_M,
    LineFront,
    ahead_sign,
    enemy_centroid,
    facing_enemy,
    skirmishers,
)
from tw_general.services.report import distance
from tw_general.services.skirmish_withdraw import threatened
from tw_general.services.unit_abilities import AbilityBook

SKIRMISH_SPOT_MARK = "skirmish-spot"
SKIRMISH_SPOT_M = 30.0


def skirmish_spot_orders(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    abilities: AbilityBook | None = None,
    squared: Collection[int] = (),
    moved: Collection[int] = (),
    owned: Collection[int] | None = None,
    cooldown_until: Mapping[int, float] | None = None,
    now_s: float = 0.0,
) -> list[MoveIntent]:
    """Walk each idle skirmisher back to its spot ahead of the last line.

    Spots match the line order: 8 m ahead of the template z toward the enemy,
    80 m apart around x_center, width 80, facing the enemy. Skirmishers are
    ordered by unit index so the spots stay put between decisions. A unit is
    left alone when it is within 30 m of its spot, withdrawn, in square,
    already given a move, attack, halt or release, owned by a wing, under the
    regroup cooldown, or when living enemy infantry is within 120 m or cavalry
    within 250 m. Without a saved line template, nothing is sent.
    """
    if not front.has_template() or front.z is None:
        return []
    lights = skirmishers(state, our_alliance, abilities)
    if not lights:
        return []
    ordered = sorted(lights, key=lambda unit: unit.index)
    spots = _spots(ordered, front.z, front.x_center, enemy_centroid(state, our_alliance))
    square = set(squared)
    busy = set(moved)
    allowed = None if owned is None else set(owned)
    cooling = {} if cooldown_until is None else cooldown_until
    foes = _living_foes(state, our_alliance)
    orders: list[MoveIntent] = []
    for unit in ordered:
        if not _eligible(unit, front, square, busy, allowed, cooling, foes, now_s):
            continue
        x, z, angle = spots[unit.index]
        if distance(unit.x, unit.z, x, z) <= SKIRMISH_SPOT_M:
            continue
        orders.append(
            MoveIntent(
                unit=unit.index,
                x=x,
                z=z,
                run=False,
                angle=angle,
                width=SKIRMISH_WIDTH_M,
            )
        )
    return orders


def _spots(
    ordered: list[Unit],
    line_z: float,
    x_center: float,
    enemy: tuple[float, float] | None,
) -> dict[int, tuple[float, float, float]]:
    z = line_z + SKIRMISH_AHEAD_M * ahead_sign(line_z, enemy)
    count = len(ordered)
    spots: dict[int, tuple[float, float, float]] = {}
    for index, unit in enumerate(ordered):
        if count == 1:
            x = x_center
        else:
            x = x_center + (index - (count - 1) / 2) * SKIRMISH_SPACING_M
        spots[unit.index] = (x, z, facing_enemy(x, z, enemy))
    return spots


def _eligible(
    unit: Unit,
    front: LineFront,
    square: set[int],
    busy: set[int],
    allowed: set[int] | None,
    cooling: Mapping[int, float],
    foes: list[Unit],
    now_s: float,
) -> bool:
    if unit.index in front.withdrawn or unit.index in square or unit.index in busy:
        return False
    if allowed is not None and unit.index not in allowed:
        return False
    until = cooling.get(unit.index)
    if until is not None and now_s < until:
        return False
    return not threatened(unit, foes)


def _living_foes(state: BattleState, our_alliance: int) -> list[Unit]:
    return [
        unit
        for unit in state.units
        if unit.alliance != our_alliance
        and unit.army == 1
        and unit.men > 0
        and not unit.gone
        and not unit.shattered
        and unit.type in (UnitType.inf, UnitType.cav)
    ]
