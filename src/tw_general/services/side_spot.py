"""Move free line units up beside a fight, without bunching or going behind it."""

from __future__ import annotations

import math
from collections.abc import Collection, MutableMapping, Sequence
from dataclasses import dataclass

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import MoveIntent
from tw_general.services.auto_engage import STAND_OFF_M
from tw_general.services.contact import (
    CONTACT_M,
    contact_facing,
    line_row_units,
    split_line_contact,
    threat_foes,
    unit_in_combat,
)
from tw_general.services.line_order import LineFront, line_width
from tw_general.services.report import distance
from tw_general.services.unit_abilities import AbilityBook

SIDE_MARK = "side"
FORWARD_MARK = "forward"
SIDE_STEP_M = 50.0
SIDE_CLEAR_M = 45.0
SIDE_REACH_M = 150.0
SIDE_SLOT_M = 30.0
SIDE_RESEND_S = 15.0
SIDE_STEPS = 8
LANE_M = 45.0
FORWARD_MAX_M = 100.0
FLANKING_OFF = "flanking is off for now: the line fights as a group"
NO_FREE_MOVE = "the line is fighting: no free unit can move up"


@dataclass
class SideTrack:
    """Last side spot sent to one unit."""

    last_x: float | None = None
    last_z: float | None = None
    last_order_s: float | None = None
    side: str | None = None


@dataclass(frozen=True)
class SidePick:
    """One free unit's side spot, forward walk, or a hold when none is free."""

    unit: int
    side: str | None
    spot: tuple[float, float] | None
    holding: bool
    kind: str = "side"


def across_facing(x: float, z: float, facing: float) -> float:
    """Metres to the right of ``facing`` (0 = +z, clockwise). Smaller is further left."""
    radians = math.radians(facing)
    return x * math.cos(radians) - z * math.sin(radians)


def along_facing(x: float, z: float, facing: float) -> float:
    """Metres along ``facing`` from the map centre."""
    radians = math.radians(facing)
    return x * math.sin(radians) + z * math.cos(radians)


def point_at(across: float, along: float, facing: float) -> tuple[float, float]:
    """World point from a sideways offset and a distance along the facing."""
    radians = math.radians(facing)
    x = along * math.sin(radians) + across * math.cos(radians)
    z = along * math.cos(radians) - across * math.sin(radians)
    return x, z


def side_spot_orders(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    abilities: AbilityBook | None = None,
    squared: Collection[int] = (),
    ordered: Collection[int] = (),
    destinations: Sequence[tuple[float, float]] = (),
    memory: MutableMapping[int, SideTrack] | None = None,
    now_s: float = 0.0,
    facing: float | None = None,
) -> tuple[list[MoveIntent], list[SidePick]]:
    """Send each free line unit to its own spot beside the fight.

    Fighting units are never moved. A free unit takes the nearest free spot on
    its own side of the fight first, and only within 150 m of where it stands.
    The other side is allowed only when that spot is also within 150 m. With no
    such spot it walks forward in its own lane to musket range, but only when a
    living enemy infantry unit is within 45 m sideways of that lane. A walk
    longer than 100 m is not sent. With no forward spot either it holds where
    it is.
    """
    tracks = {} if memory is None else memory
    fighting, free = split_line_contact(
        state, our_alliance, front, abilities=abilities, squared=squared
    )
    busy = set(ordered)
    free = [unit for unit in free if unit.index not in busy]
    if not free:
        return [], []
    angle = contact_facing(front, facing)
    if fighting:
        picks = pick_side_spots(
            state,
            our_alliance,
            fighting,
            free,
            angle,
            reserved=list(destinations),
            memory=tracks,
        )
    else:
        picks = [SidePick(unit.index, None, None, True) for unit in free]
    picks = fill_forward_picks(
        state,
        our_alliance,
        fighting,
        free,
        picks,
        angle,
        reserved=list(destinations),
        memory=tracks,
    )
    width = line_width(front.spacing)
    orders: list[MoveIntent] = []
    for pick in picks:
        track = tracks.setdefault(pick.unit, SideTrack())
        track.side = pick.side
        if pick.spot is None:
            track.last_x = None
            track.last_z = None
            continue
        unit = next(item for item in free if item.index == pick.unit)
        if not _should_send(unit, track, pick.spot, now_s):
            continue
        track.last_x = pick.spot[0]
        track.last_z = pick.spot[1]
        track.last_order_s = now_s
        orders.append(
            MoveIntent(
                unit=pick.unit,
                x=pick.spot[0],
                z=pick.spot[1],
                run=False,
                angle=angle,
                width=width,
            )
        )
    return orders, picks


def pick_side_spots(
    state: BattleState,
    our_alliance: int,
    fighting: Sequence[Unit],
    free: Sequence[Unit],
    facing: float,
    *,
    reserved: Sequence[tuple[float, float]] = (),
    memory: MutableMapping[int, SideTrack] | None = None,
) -> list[SidePick]:
    """Choose a side spot for each free unit, nearest first on its own side.

    A spot farther than 150 m from the unit is skipped, including on the other
    side of the fight.
    """
    if not fighting or not free:
        return []
    spots = candidate_spots(state, our_alliance, fighting, facing)
    tracks = {} if memory is None else memory
    taken = list(reserved)
    friends = _friendly_points(state, our_alliance)
    fight_across = [across_facing(unit.x, unit.z, facing) for unit in fighting]
    centre = sum(fight_across) / len(fight_across)
    ranked = sorted(
        free,
        key=lambda unit: (
            min(distance(unit.x, unit.z, fighter.x, fighter.z) for fighter in fighting),
            unit.index,
        ),
    )
    chosen: dict[int, SidePick] = {}
    for unit in ranked:
        own = "left" if across_facing(unit.x, unit.z, facing) <= centre else "right"
        other = "right" if own == "left" else "left"
        held = taken + _walking_to(tracks, free, skip=unit.index)
        spot, side = _nearest_free(
            unit,
            spots,
            own,
            friends,
            held,
            fighting,
            facing,
            state,
            our_alliance,
        )
        if spot is None:
            spot, side = _nearest_free(
                unit,
                spots,
                other,
                friends,
                held,
                fighting,
                facing,
                state,
                our_alliance,
            )
        if spot is None:
            chosen[unit.index] = SidePick(unit.index, None, None, True)
            continue
        taken.append(spot)
        chosen[unit.index] = SidePick(unit.index, side, spot, False)
    return [chosen[unit.index] for unit in sorted(free, key=lambda item: item.index)]


def candidate_spots(
    state: BattleState,
    our_alliance: int,
    fighting: Sequence[Unit],
    facing: float,
) -> dict[str, list[tuple[float, float]]]:
    """Side spots 50 m apart, each 85 m short of the enemy in front."""
    if not fighting:
        return {"left": [], "right": []}
    acrosses = [across_facing(unit.x, unit.z, facing) for unit in fighting]
    left_edge = min(acrosses)
    right_edge = max(acrosses)
    probe_along = sum(along_facing(unit.x, unit.z, facing) for unit in fighting) / len(fighting)
    found: dict[str, list[tuple[float, float]]] = {"left": [], "right": []}
    for step in range(1, SIDE_STEPS + 1):
        left = _spot_at(
            state,
            our_alliance,
            left_edge - step * SIDE_STEP_M,
            probe_along,
            facing,
        )
        if left is not None:
            found["left"].append(left)
        right = _spot_at(
            state,
            our_alliance,
            right_edge + step * SIDE_STEP_M,
            probe_along,
            facing,
        )
        if right is not None:
            found["right"].append(right)
    return found


def spot_is_free(
    spot: tuple[float, float],
    *,
    friends: Sequence[tuple[float, float]],
    reserved: Sequence[tuple[float, float]],
    fighting: Sequence[Unit],
    facing: float,
    enemies: Sequence[Unit],
) -> bool:
    """True when the spot is clear, not behind a fighter, and in musket range."""
    if any(distance(spot[0], spot[1], x, z) < SIDE_CLEAR_M for x, z in friends):
        return False
    if any(distance(spot[0], spot[1], x, z) < SIDE_CLEAR_M for x, z in reserved):
        return False
    spot_across = across_facing(spot[0], spot[1], facing)
    for unit in fighting:
        if abs(spot_across - across_facing(unit.x, unit.z, facing)) < SIDE_CLEAR_M:
            return False
    return any(distance(spot[0], spot[1], foe.x, foe.z) <= CONTACT_M for foe in enemies)


def fill_forward_picks(
    state: BattleState,
    our_alliance: int,
    fighting: Sequence[Unit],
    free: Sequence[Unit],
    picks: Sequence[SidePick],
    facing: float,
    *,
    reserved: Sequence[tuple[float, float]] = (),
    memory: MutableMapping[int, SideTrack] | None = None,
    target: Unit | None = None,
    advance_m: float | None = None,
) -> list[SidePick]:
    """Give a holding free unit a forward walk in its own lane."""
    if not free:
        return list(picks)
    by_unit = {pick.unit: pick for pick in picks}
    tracks = {} if memory is None else memory
    taken = list(reserved)
    for pick in picks:
        if pick.spot is not None:
            taken.append(pick.spot)
    friends = _friendly_points(state, our_alliance)
    enemies = _living_enemy_infantry(state, our_alliance)
    filled: list[SidePick] = []
    for unit in sorted(free, key=lambda item: item.index):
        current = by_unit.get(unit.index, SidePick(unit.index, None, None, True))
        if current.spot is not None:
            filled.append(current)
            continue
        held = taken + _walking_to(tracks, free, skip=unit.index)
        spot = forward_spot(
            unit,
            enemies,
            facing,
            friends=friends,
            reserved=held,
            fighting=fighting,
            target=target,
            advance_m=advance_m,
        )
        if spot is None:
            filled.append(SidePick(unit.index, None, None, True, "side"))
            continue
        taken.append(spot)
        filled.append(SidePick(unit.index, None, spot, False, "forward"))
    return filled


def forward_spot(
    unit: Unit,
    enemies: Sequence[Unit],
    facing: float,
    *,
    friends: Sequence[tuple[float, float]],
    reserved: Sequence[tuple[float, float]],
    fighting: Sequence[Unit],
    target: Unit | None = None,
    advance_m: float | None = None,
) -> tuple[float, float] | None:
    """A spot ahead in this unit's lane, or None when it cannot walk up."""
    enemy = lane_enemy(unit, enemies, facing, target=target)
    if enemy is None and advance_m is None:
        return None
    across = across_facing(unit.x, unit.z, facing)
    along = along_facing(unit.x, unit.z, facing)
    if advance_m is not None:
        dest_along = along + advance_m
        if enemy is not None:
            stand = along_facing(enemy.x, enemy.z, facing) - STAND_OFF_M
            if dest_along > stand:
                dest_along = stand
        if dest_along <= along + 1.0:
            return None
    else:
        if enemy is None:
            return None
        dest_along = along_facing(enemy.x, enemy.z, facing) - STAND_OFF_M
        if dest_along <= along + 1.0:
            return None
    spot = point_at(across, dest_along, facing)
    if distance(unit.x, unit.z, spot[0], spot[1]) > FORWARD_MAX_M:
        return None
    own_friends = [point for point in friends if distance(unit.x, unit.z, point[0], point[1]) > 0.1]
    if not forward_spot_is_free(
        spot,
        friends=own_friends,
        reserved=reserved,
        fighting=fighting,
        facing=facing,
    ):
        return None
    return spot


def lane_enemy(
    unit: Unit,
    enemies: Sequence[Unit],
    facing: float,
    *,
    target: Unit | None = None,
) -> Unit | None:
    """Living enemy infantry in this lane, within 45 m sideways. None if the lane is empty."""
    unit_across = across_facing(unit.x, unit.z, facing)
    ahead = [
        enemy for enemy in enemies if _along_from(unit.x, unit.z, enemy.x, enemy.z, facing) > 0.0
    ]
    if not ahead:
        return None
    in_lane = [
        enemy
        for enemy in ahead
        if abs(across_facing(enemy.x, enemy.z, facing) - unit_across) <= LANE_M
    ]
    if target is not None and any(enemy.index == target.index for enemy in in_lane):
        return target
    if not in_lane:
        return None
    closing = [
        enemy
        for enemy in in_lane
        if _along_from(unit.x, unit.z, enemy.x, enemy.z, facing) > STAND_OFF_M
    ]
    chosen = closing or in_lane
    return min(
        chosen,
        key=lambda enemy: (
            _along_from(unit.x, unit.z, enemy.x, enemy.z, facing),
            enemy.index,
        ),
    )


def forward_spot_is_free(
    spot: tuple[float, float],
    *,
    friends: Sequence[tuple[float, float]],
    reserved: Sequence[tuple[float, float]],
    fighting: Sequence[Unit],
    facing: float,
) -> bool:
    """True when the forward spot is clear and not behind a fighting friend."""
    if any(distance(spot[0], spot[1], x, z) < SIDE_CLEAR_M for x, z in friends):
        return False
    if any(distance(spot[0], spot[1], x, z) < SIDE_CLEAR_M for x, z in reserved):
        return False
    spot_along = along_facing(spot[0], spot[1], facing)
    spot_across = across_facing(spot[0], spot[1], facing)
    for unit in fighting:
        if abs(spot_across - across_facing(unit.x, unit.z, facing)) >= SIDE_CLEAR_M:
            continue
        if spot_along + 1.0 < along_facing(unit.x, unit.z, facing):
            return False
    return True


def lane_close_orders(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    free: Sequence[Unit],
    fighting: Sequence[Unit],
    facing: float,
    *,
    reserved: Sequence[tuple[float, float]] = (),
    target: Unit | None = None,
    advance_m: float | None = None,
) -> list[MoveIntent]:
    """Walk each free unit forward in its lane. Fighting units stay."""
    picks = fill_forward_picks(
        state,
        our_alliance,
        fighting,
        free,
        [SidePick(unit.index, None, None, True) for unit in free],
        facing,
        reserved=reserved,
        target=target,
        advance_m=advance_m,
    )
    width = line_width(front.spacing)
    orders: list[MoveIntent] = []
    by_index = {unit.index: unit for unit in free}
    for pick in picks:
        if pick.spot is None:
            continue
        unit = by_index[pick.unit]
        if distance(unit.x, unit.z, pick.spot[0], pick.spot[1]) <= 1.0:
            continue
        orders.append(
            MoveIntent(
                unit=pick.unit,
                x=pick.spot[0],
                z=pick.spot[1],
                run=False,
                angle=facing,
                width=width,
            )
        )
    return orders


def side_report(picks: Sequence[SidePick]) -> str | None:
    """``unit 2 → left of the fight, unit 3 → musket range, unit 9 holding``."""
    if not picks:
        return None
    parts: list[str] = []
    for pick in picks:
        if pick.holding or pick.spot is None:
            parts.append(f"unit {pick.unit} holding (no free spot)")
        elif pick.kind == "forward":
            parts.append(f"unit {pick.unit} → musket range")
        elif pick.side is None:
            parts.append(f"unit {pick.unit} holding (no free spot)")
        else:
            parts.append(f"unit {pick.unit} → {pick.side} of the fight")
    return ", ".join(parts)


def fighting_line_ids(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    abilities: AbilityBook | None = None,
    squared: Collection[int] = (),
) -> set[int]:
    foes = threat_foes(state, our_alliance)
    return {
        unit.index
        for unit in line_row_units(state, our_alliance, front, abilities=abilities, squared=squared)
        if unit_in_combat(unit, foes)
    }


def line_unit_ids(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    abilities: AbilityBook | None = None,
    squared: Collection[int] = (),
) -> set[int]:
    return {
        unit.index
        for unit in line_row_units(state, our_alliance, front, abilities=abilities, squared=squared)
    }


def _spot_at(
    state: BattleState,
    our_alliance: int,
    across: float,
    probe_along: float,
    facing: float,
) -> tuple[float, float] | None:
    probe = point_at(across, probe_along, facing)
    enemy = _nearest_enemy_in_front(state, our_alliance, probe[0], probe[1], facing)
    if enemy is None:
        return None
    if _past_enemy_end(state, our_alliance, across, facing):
        return None
    spot_along = along_facing(enemy.x, enemy.z, facing) - STAND_OFF_M
    return point_at(across, spot_along, facing)


def _nearest_enemy_in_front(
    state: BattleState,
    our_alliance: int,
    x: float,
    z: float,
    facing: float,
) -> Unit | None:
    ahead = [
        unit
        for unit in _living_enemy_infantry(state, our_alliance)
        if _along_from(x, z, unit.x, unit.z, facing) > 0.0
    ]
    if not ahead:
        return None
    return min(ahead, key=lambda unit: (distance(x, z, unit.x, unit.z), unit.index))


def _past_enemy_end(
    state: BattleState,
    our_alliance: int,
    across: float,
    facing: float,
) -> bool:
    enemies = _living_enemy_infantry(state, our_alliance)
    if not enemies:
        return True
    spots = [across_facing(unit.x, unit.z, facing) for unit in enemies]
    return across < min(spots) - 1.0 or across > max(spots) + 1.0


def _nearest_free(
    unit: Unit,
    spots: dict[str, list[tuple[float, float]]],
    side: str,
    friends: Sequence[tuple[float, float]],
    reserved: Sequence[tuple[float, float]],
    fighting: Sequence[Unit],
    facing: float,
    state: BattleState,
    our_alliance: int,
) -> tuple[tuple[float, float] | None, str | None]:
    enemies = _living_enemy_infantry(state, our_alliance)
    own_friends = [point for point in friends if distance(unit.x, unit.z, point[0], point[1]) > 0.1]
    free_spots = [
        spot
        for spot in spots.get(side, [])
        if distance(unit.x, unit.z, spot[0], spot[1]) <= SIDE_REACH_M
        and spot_is_free(
            spot,
            friends=own_friends,
            reserved=reserved,
            fighting=fighting,
            facing=facing,
            enemies=enemies,
        )
    ]
    if not free_spots:
        return None, None
    best = min(free_spots, key=lambda spot: (distance(unit.x, unit.z, spot[0], spot[1]), spot[0]))
    return best, side


def _friendly_points(state: BattleState, our_alliance: int) -> list[tuple[float, float]]:
    found: list[tuple[float, float]] = []
    seen: set[int] = set()
    for unit in state.units:
        if unit.alliance != our_alliance or unit.army != 1:
            continue
        if unit.index in seen or unit.gone or unit.men <= 0:
            continue
        seen.add(unit.index)
        found.append((unit.x, unit.z))
    return found


def _walking_to(
    tracks: MutableMapping[int, SideTrack],
    free: Sequence[Unit],
    *,
    skip: int | None = None,
) -> list[tuple[float, float]]:
    walking: list[tuple[float, float]] = []
    live = {unit.index for unit in free}
    for index, track in tracks.items():
        if index == skip or index not in live:
            continue
        if track.last_x is None or track.last_z is None:
            continue
        walking.append((track.last_x, track.last_z))
    return walking


def _should_send(
    unit: Unit,
    track: SideTrack,
    spot: tuple[float, float],
    now_s: float,
) -> bool:
    if distance(unit.x, unit.z, spot[0], spot[1]) <= SIDE_SLOT_M:
        return False
    if track.last_order_s is not None and now_s - track.last_order_s < SIDE_RESEND_S:
        return False
    return True


def _along_from(from_x: float, from_z: float, to_x: float, to_z: float, facing: float) -> float:
    radians = math.radians(facing)
    return (to_x - from_x) * math.sin(radians) + (to_z - from_z) * math.cos(radians)


def _living_enemy_infantry(state: BattleState, our_alliance: int) -> list[Unit]:
    found: list[Unit] = []
    seen: set[tuple[int, int]] = set()
    for unit in state.units:
        if unit.alliance == our_alliance or unit.army != 1:
            continue
        key = (unit.alliance, unit.index)
        if key in seen or unit.type is not UnitType.inf:
            continue
        if unit.gone or unit.men <= 0 or unit.routing is True or unit.shattered is True:
            continue
        seen.add(key)
        found.append(unit)
    return found
