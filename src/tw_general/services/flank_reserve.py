"""Keep one infantry unit behind the line and send it to a threatened flank."""

import math
from collections.abc import Collection, Mapping

from tw_general.models.battle_state import BattleState, Unit
from tw_general.models.decision import MoveIntent
from tw_general.services.line_order import (
    LineFront,
    ahead_sign,
    enemy_centroid,
    facing_enemy,
)
from tw_general.services.report import distance, flank_threat

RESERVE_MARK = "reserve"
RESERVE_BEHIND_M = 40.0
RESERVE_WIDTH_M = 70.0
RESERVE_DRIFT_M = 20.0
RESERVE_PLUG_M = 30.0
RESERVE_HOLD_M = 80.0
RESERVE_CLEAR_DECISIONS = 2
RESERVE_COOLDOWN_S = 60.0


def reserve_orders(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    squared: Collection[int] = (),
    ordered: Collection[int] = (),
    owned: Collection[int] | None = None,
    cooldown_until: Mapping[int, float] | None = None,
    now_s: float = 0.0,
) -> list[MoveIntent]:
    """Move the reserve to wait, plug a flank, or walk back.

    A waiting reserve more than 20 m from its spot walks back, on the same
    60 s cooldown as regroup. A flank threat on a row unit sends the reserve
    running to a point 30 m from that unit toward the enemy. While it is
    covering, a new move goes out only when the threatened unit or the enemy
    changes. After two decisions with no row threat, it walks back, unless a
    living enemy is still within 80 m of the reserve.
    """
    unit = _reserve_unit(state, our_alliance, front)
    if unit is None:
        return []
    if not _available(unit, squared, ordered, owned):
        return []
    enemies = _fighting_enemies(state, our_alliance)
    threat = _row_threat(state, our_alliance, front, unit, _threat_enemies(enemies))
    if threat is not None:
        target, enemy, side = threat
        front.reserve_clear = 0
        same = front.covering_unit == target.index and front.covering_enemy == enemy.index
        front.covering_unit = target.index
        front.covering_enemy = enemy.index
        front.covering_side = side
        if same:
            return []
        return [_plug(unit.index, target, enemy)]
    if front.covering_unit is not None:
        if _enemy_near_reserve(unit, enemies):
            front.reserve_clear = 0
            return []
        front.reserve_clear += 1
        if front.reserve_clear < RESERVE_CLEAR_DECISIONS:
            return []
        front.covering_unit = None
        front.covering_enemy = None
        front.covering_side = None
        front.reserve_clear = 0
        return _walk_back(unit, state, our_alliance, front, cooldown_until, now_s, force=True)
    return _walk_back(unit, state, our_alliance, front, cooldown_until, now_s, force=False)


def reserve_report(front: LineFront, state: BattleState, our_alliance: int) -> str:
    """The text after ``reserve:`` for the commander report."""
    unit = _reserve_unit(state, our_alliance, front)
    if unit is None:
        return "none"
    tag = f"a{our_alliance}.1.{unit.index}"
    if front.covering_unit is None or front.covering_enemy is None:
        return f"{tag} waiting"
    side = front.covering_side or "flank"
    enemy = _unit_by_index(state, front.covering_enemy, ours=False, our_alliance=our_alliance)
    enemy_tag = (
        f"a{enemy.alliance}.1.{enemy.index}"
        if enemy is not None
        else f"a?.1.{front.covering_enemy}"
    )
    return f"{tag} covering a{our_alliance}.1.{front.covering_unit} ({side}) vs {enemy_tag}"


def waiting_spot(
    front: LineFront,
    state: BattleState,
    our_alliance: int,
) -> tuple[float, float] | None:
    """40 m behind the line centre, away from the enemy."""
    if front.z is None:
        return None
    enemy = enemy_centroid(state, our_alliance)
    z = front.z - RESERVE_BEHIND_M * ahead_sign(front.z, enemy)
    return (front.x_center, z)


def _walk_back(
    unit: Unit,
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    cooldown_until: Mapping[int, float] | None,
    now_s: float,
    *,
    force: bool,
) -> list[MoveIntent]:
    spot = waiting_spot(front, state, our_alliance)
    if spot is None:
        return []
    if not force and distance(unit.x, unit.z, spot[0], spot[1]) <= RESERVE_DRIFT_M:
        return []
    cooling = {} if cooldown_until is None else cooldown_until
    until = cooling.get(unit.index)
    if not force and until is not None and now_s < until:
        return []
    enemy = enemy_centroid(state, our_alliance)
    return [
        MoveIntent(
            unit=unit.index,
            x=spot[0],
            z=spot[1],
            run=False,
            angle=facing_enemy(spot[0], spot[1], enemy),
            width=RESERVE_WIDTH_M,
        )
    ]


def _plug(reserve: int, target: Unit, enemy: Unit) -> MoveIntent:
    dx = enemy.x - target.x
    dz = enemy.z - target.z
    gap = math.hypot(dx, dz)
    if gap == 0.0:
        x, z = target.x, target.z
    else:
        x = target.x + RESERVE_PLUG_M * dx / gap
        z = target.z + RESERVE_PLUG_M * dz / gap
    return MoveIntent(
        unit=reserve,
        x=x,
        z=z,
        run=True,
        angle=_facing_point(x, z, enemy.x, enemy.z),
        width=RESERVE_WIDTH_M,
    )


def _row_threat(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    reserve: Unit,
    enemies: list[Unit],
) -> tuple[Unit, Unit, str] | None:
    found: list[tuple[float, int, Unit, Unit, str]] = []
    present = {
        unit.index: unit for unit in state.units if unit.alliance == our_alliance and unit.army == 1
    }
    for index in front.slots:
        unit = present.get(index)
        if unit is None or unit.gone or unit.men <= 0:
            continue
        threat = flank_threat(unit, enemies)
        if threat is None:
            continue
        enemy, side, _gap = threat
        found.append(
            (distance(reserve.x, reserve.z, unit.x, unit.z), unit.index, unit, enemy, side)
        )
    if not found:
        return None
    found.sort(key=lambda item: (item[0], item[1]))
    _gap, _index, target, enemy, side = found[0]
    return target, enemy, side


def _available(
    unit: Unit,
    squared: Collection[int],
    ordered: Collection[int],
    owned: Collection[int] | None,
) -> bool:
    if unit.routing or unit.shattered or unit.gone or unit.men <= 0:
        return False
    if unit.index in squared or unit.index in ordered:
        return False
    if owned is not None and unit.index not in owned:
        return False
    return True


def _reserve_unit(state: BattleState, our_alliance: int, front: LineFront) -> Unit | None:
    if front.reserve is None or front.z is None:
        return None
    unit = _unit_by_index(state, front.reserve, ours=True, our_alliance=our_alliance)
    if unit is None or unit.gone or unit.men <= 0 or unit.routing or unit.shattered:
        return None
    return unit


def _unit_by_index(
    state: BattleState,
    index: int,
    *,
    ours: bool,
    our_alliance: int,
) -> Unit | None:
    for unit in state.units:
        if unit.index != index or unit.army != 1:
            continue
        if (unit.alliance == our_alliance) != ours:
            continue
        return unit
    return None


def _fighting_enemies(state: BattleState, our_alliance: int) -> list[Unit]:
    return [
        unit
        for unit in state.units
        if unit.alliance != our_alliance and unit.army == 1 and unit.men > 0 and not unit.gone
    ]


def _threat_enemies(enemies: list[Unit]) -> list[Unit]:
    return [unit for unit in enemies if unit.routing is not True]


def _enemy_near_reserve(reserve: Unit, enemies: list[Unit]) -> bool:
    return any(
        distance(reserve.x, reserve.z, enemy.x, enemy.z) <= RESERVE_HOLD_M for enemy in enemies
    )


def _facing_point(x: float, z: float, target_x: float, target_z: float) -> float:
    dx = target_x - x
    dz = target_z - z
    if dx == 0.0 and dz == 0.0:
        return 0.0
    degrees = math.degrees(math.atan2(dx, dz))
    if degrees < 0.0:
        degrees += 360.0
    return degrees
