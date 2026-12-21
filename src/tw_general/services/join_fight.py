"""Send idle line infantry into a fight that is on elsewhere on the line."""

import math
from collections.abc import Collection, MutableMapping

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import MoveIntent
from tw_general.services.auto_engage import (
    AUTO_ENGAGE_M,
    STAND_OFF_HOLD_M,
    STAND_OFF_M,
    STAND_OFF_WIDTH_M,
)
from tw_general.services.line_order import LineFront, facing_enemy, is_light_infantry
from tw_general.services.report import distance
from tw_general.services.unit_abilities import AbilityBook

JOIN_MARK = "join"
JOIN_CAP = 2
JOIN_RESEND_S = 30.0
JOIN_RELEASE_M = 250.0
JOIN_CROWD_M = 40.0
JOIN_POINT_M = 30.0
JOIN_CLEAR_M = 150.0
JOIN_SLIDE_M = 1.0


class JoinTrack:
    """Per-unit memory kept on the commander, like the gun-assault resend."""

    def __init__(self) -> None:
        self.target: int | None = None
        self.last_x: float | None = None
        self.last_z: float | None = None
        self.last_order_s: float | None = None


def join_fight_orders(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    abilities: AbilityBook | None = None,
    ordered: Collection[int] = (),
    owned: Collection[int] | None = None,
    squared: Collection[int] = (),
    memory: MutableMapping[int, JoinTrack] | None = None,
    now_s: float = 0.0,
) -> tuple[list[MoveIntent], set[int]]:
    """Run idle line infantry to a fight, and name units later steps must leave alone.

    The fight is on when one of our living infantry has a living, non-routing
    enemy infantry or cavalry unit within 150 m. A joiner is line infantry
    farther than 150 m from every living enemy. The target is the engaged
    enemy infantry nearest the mass of engaged enemy infantry. A joining unit
    already within 95 m of living, non-routing enemy infantry gets no new
    move and stays on this rule. At most two join orders go out in one
    decision. A unit stays on this rule until its target is dead, routing,
    shattered, or more than 250 m away.
    """
    tracks = {} if memory is None else memory
    _drop_finished(state, our_alliance, tracks)
    holding = _holding(state, our_alliance, tracks)
    if not _fight_on(state, our_alliance):
        return [], holding
    busy = set(ordered)
    square = set(squared)
    allowed = None if owned is None else set(owned)
    ours = _our_units(state, our_alliance)
    enemies = _living_enemies(state, our_alliance)
    engaged = _engaged_infantry(state, our_alliance)
    fire_foes = _fire_infantry(state, our_alliance)
    orders: list[MoveIntent] = []
    for unit in _joiners(state, our_alliance, front, abilities):
        if unit.index in busy or unit.index in square:
            continue
        if allowed is not None and unit.index not in allowed:
            continue
        held = unit.index in holding
        if not held and not _clear_of_enemies(unit, enemies):
            continue
        target = _pick_target(engaged)
        if target is None:
            if held:
                tracks.pop(unit.index, None)
                holding.discard(unit.index)
            continue
        if not held and len(orders) >= JOIN_CAP:
            continue
        track = tracks.setdefault(unit.index, JoinTrack())
        track.target = target.index
        holding.add(unit.index)
        if _in_fire_range(unit, fire_foes):
            continue
        point = _stand_off_point(unit, target, ours, front)
        if not _should_send(track, now_s, point):
            continue
        if len(orders) >= JOIN_CAP:
            continue
        _remember_sent(track, now_s, point)
        orders.append(_join_move(unit, target, point))
    return orders, holding


def join_holding(
    state: BattleState,
    our_alliance: int,
    memory: MutableMapping[int, JoinTrack] | None,
) -> set[int]:
    """Units still joining, after dropping finished targets."""
    tracks = {} if memory is None else memory
    _drop_finished(state, our_alliance, tracks)
    return _holding(state, our_alliance, tracks)


def join_report(
    state: BattleState,
    our_alliance: int,
    memory: MutableMapping[int, JoinTrack] | None,
) -> str | None:
    """The text after ``join:``, or nothing when no unit is joining."""
    if not memory:
        return None
    holding = _holding(state, our_alliance, memory)
    if not holding:
        return None
    parts: list[str] = []
    for index in sorted(holding):
        track = memory.get(index)
        if track is None or track.target is None:
            continue
        enemy = _enemy_alliance(state, our_alliance)
        parts.append(f"a{our_alliance}.1.{index} to a{enemy}.1.{track.target}")
    if not parts:
        return None
    return "; ".join(parts)


def _drop_finished(
    state: BattleState,
    our_alliance: int,
    tracks: MutableMapping[int, JoinTrack],
) -> None:
    present = {
        unit.index: unit for unit in state.units if unit.alliance == our_alliance and unit.army == 1
    }
    drop: list[int] = []
    for index, track in tracks.items():
        unit = present.get(index)
        if unit is None or not _living_fighter(unit):
            drop.append(index)
            continue
        if track.target is None or not _target_still_on(state, our_alliance, unit, track.target):
            drop.append(index)
    for index in drop:
        tracks.pop(index, None)


def _holding(
    state: BattleState,
    our_alliance: int,
    tracks: MutableMapping[int, JoinTrack],
) -> set[int]:
    held: set[int] = set()
    for index, track in tracks.items():
        unit = _our_unit(state, our_alliance, index)
        if unit is None or track.target is None:
            continue
        if _target_still_on(state, our_alliance, unit, track.target):
            held.add(index)
    return held


def _fight_on(state: BattleState, our_alliance: int) -> bool:
    foes = _threats(state, our_alliance)
    for unit in _our_infantry(state, our_alliance):
        if any(distance(unit.x, unit.z, foe.x, foe.z) <= AUTO_ENGAGE_M for foe in foes):
            return True
    return False


def _joiners(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    abilities: AbilityBook | None,
) -> list[Unit]:
    found: dict[int, Unit] = {}
    for unit in state.units:
        if unit.alliance != our_alliance or unit.army != 1:
            continue
        if unit.index in found or not _line_joiner(unit, front, abilities):
            continue
        found[unit.index] = unit
    return [found[index] for index in sorted(found)]


def _line_joiner(unit: Unit, front: LineFront, abilities: AbilityBook | None) -> bool:
    if unit.index == 1 or unit.type is not UnitType.inf:
        return False
    if not _living_fighter(unit):
        return False
    if front.reserve is not None and unit.index == front.reserve:
        return False
    return not is_light_infantry(unit, abilities)


def _clear_of_enemies(unit: Unit, enemies: list[Unit]) -> bool:
    return all(distance(unit.x, unit.z, foe.x, foe.z) > JOIN_CLEAR_M for foe in enemies)


def _pick_target(engaged: list[tuple[Unit, Unit]]) -> Unit | None:
    if not engaged:
        return None
    enemies = [pair[0] for pair in engaged]
    cx = sum(enemy.x for enemy in enemies) / len(enemies)
    cz = sum(enemy.z for enemy in enemies) / len(enemies)
    ranked = sorted(
        enemies,
        key=lambda enemy: (distance(cx, cz, enemy.x, enemy.z), enemy.index),
    )
    return ranked[0]


def _engaged_infantry(state: BattleState, our_alliance: int) -> list[tuple[Unit, Unit]]:
    """Enemy infantry within 150 m of one of our infantry, with that engaged unit."""
    ours = _our_infantry(state, our_alliance)
    found: dict[int, tuple[Unit, Unit]] = {}
    for enemy in state.units:
        if not _target_infantry(enemy, our_alliance):
            continue
        near = [
            unit for unit in ours if distance(unit.x, unit.z, enemy.x, enemy.z) <= AUTO_ENGAGE_M
        ]
        if not near:
            continue
        engaged = min(
            near, key=lambda unit: (distance(unit.x, unit.z, enemy.x, enemy.z), unit.index)
        )
        found[enemy.index] = (enemy, engaged)
    return [found[index] for index in sorted(found)]


def _join_move(unit: Unit, target: Unit, point: tuple[float, float]) -> MoveIntent:
    x, z = point
    return MoveIntent(
        unit=unit.index,
        x=x,
        z=z,
        run=True,
        angle=facing_enemy(x, z, (target.x, target.z)),
        width=STAND_OFF_WIDTH_M,
    )


def _stand_off_point(
    unit: Unit,
    target: Unit,
    ours: list[Unit],
    front: LineFront,
) -> tuple[float, float]:
    aim_x, aim_z = _aim_point(unit, front)
    dx = aim_x - target.x
    dz = aim_z - target.z
    gap = math.hypot(dx, dz)
    if gap == 0.0:
        dx, dz, gap = 0.0, 1.0, 1.0
    x = target.x + STAND_OFF_M * dx / gap
    z = target.z + STAND_OFF_M * dz / gap
    return _slide_clear(x, z, unit, ours)


def _aim_point(unit: Unit, front: LineFront) -> tuple[float, float]:
    if front.z is not None:
        return (front.x_center, front.z)
    return (unit.x, unit.z)


def _slide_clear(
    x: float,
    z: float,
    unit: Unit,
    ours: list[Unit],
) -> tuple[float, float]:
    if not _crowded(x, z, ours, unit.index):
        return x, z
    if unit.x == x:
        return x, z
    step = JOIN_SLIDE_M if unit.x > x else -JOIN_SLIDE_M
    cx = x
    while (step > 0.0 and cx < unit.x) or (step < 0.0 and cx > unit.x):
        cx += step
        if step > 0.0:
            cx = min(cx, unit.x)
        else:
            cx = max(cx, unit.x)
        if not _crowded(cx, z, ours, unit.index):
            return cx, z
    return unit.x, z


def _crowded(x: float, z: float, ours: list[Unit], skip: int) -> bool:
    return any(
        unit.index != skip and distance(x, z, unit.x, unit.z) <= JOIN_CROWD_M for unit in ours
    )


def _in_fire_range(unit: Unit, foes: list[Unit]) -> bool:
    return any(distance(unit.x, unit.z, foe.x, foe.z) <= STAND_OFF_HOLD_M for foe in foes)


def _should_send(track: JoinTrack, now_s: float, point: tuple[float, float]) -> bool:
    if track.last_order_s is None or track.last_x is None or track.last_z is None:
        return True
    if distance(point[0], point[1], track.last_x, track.last_z) > JOIN_POINT_M:
        return True
    return now_s - track.last_order_s > JOIN_RESEND_S


def _remember_sent(track: JoinTrack, now_s: float, point: tuple[float, float]) -> None:
    track.last_x = point[0]
    track.last_z = point[1]
    track.last_order_s = now_s


def _target_still_on(
    state: BattleState,
    our_alliance: int,
    unit: Unit,
    target: int,
) -> bool:
    enemy = _enemy_unit(state, our_alliance, target)
    if enemy is None or not _target_infantry(enemy, our_alliance):
        return False
    return distance(unit.x, unit.z, enemy.x, enemy.z) <= JOIN_RELEASE_M


def _target_infantry(unit: Unit, our_alliance: int) -> bool:
    return (
        unit.alliance != our_alliance
        and unit.army == 1
        and unit.type is UnitType.inf
        and unit.men > 0
        and not unit.gone
        and unit.routing is not True
        and unit.shattered is not True
    )


def _fire_infantry(state: BattleState, our_alliance: int) -> list[Unit]:
    return [
        unit
        for unit in state.units
        if unit.alliance != our_alliance
        and unit.army == 1
        and unit.type is UnitType.inf
        and unit.men > 0
        and not unit.gone
        and unit.routing is not True
    ]


def _threats(state: BattleState, our_alliance: int) -> list[Unit]:
    return [
        unit
        for unit in state.units
        if unit.alliance != our_alliance
        and unit.army == 1
        and unit.men > 0
        and not unit.gone
        and unit.routing is not True
        and unit.type in (UnitType.inf, UnitType.cav)
    ]


def _living_enemies(state: BattleState, our_alliance: int) -> list[Unit]:
    return [
        unit
        for unit in state.units
        if unit.alliance != our_alliance and unit.army == 1 and unit.men > 0 and not unit.gone
    ]


def _our_infantry(state: BattleState, our_alliance: int) -> list[Unit]:
    return [
        unit
        for unit in _our_units(state, our_alliance)
        if unit.type is UnitType.inf and _living_fighter(unit)
    ]


def _our_units(state: BattleState, our_alliance: int) -> list[Unit]:
    found: dict[int, Unit] = {}
    for unit in state.units:
        if unit.alliance != our_alliance or unit.army != 1:
            continue
        if unit.index in found or unit.men <= 0 or unit.gone:
            continue
        found[unit.index] = unit
    return [found[index] for index in sorted(found)]


def _our_unit(state: BattleState, our_alliance: int, index: int) -> Unit | None:
    for unit in state.units:
        if unit.alliance == our_alliance and unit.army == 1 and unit.index == index:
            return unit
    return None


def _enemy_unit(state: BattleState, our_alliance: int, index: int) -> Unit | None:
    for unit in state.units:
        if unit.alliance != our_alliance and unit.army == 1 and unit.index == index:
            return unit
    return None


def _enemy_alliance(state: BattleState, our_alliance: int) -> int:
    for unit in state.units:
        if unit.alliance != our_alliance:
            return unit.alliance
    return 1 if our_alliance != 1 else 2


def _living_fighter(unit: Unit) -> bool:
    return (
        unit.men > 0 and not unit.gone and unit.routing is not True and unit.shattered is not True
    )
