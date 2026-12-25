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
SIDE_STEP_M = 50.0
SIDE_CLEAR_M = 45.0
SIDE_REACH_M = 150.0
SIDE_SLOT_M = 30.0
SIDE_RESEND_S = 15.0
SIDE_STEPS = 8
FLANKING_OFF = "flanking is off for now: the line fights as a group"


@dataclass
class SideTrack:
    """Last side spot sent to one unit."""

    last_x: float | None = None
    last_z: float | None = None
    last_order_s: float | None = None
    side: str | None = None


@dataclass(frozen=True)
class SidePick:
    """One free unit's side spot, or a hold when none is free."""

    unit: int
    side: str | None
    spot: tuple[float, float] | None
    holding: bool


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
    such spot it holds where it is.
    """
    tracks = {} if memory is None else memory
    fighting, free = split_line_contact(
        state, our_alliance, front, abilities=abilities, squared=squared
    )
    busy = set(ordered)
    free = [unit for unit in free if unit.index not in busy]
    if not fighting or not free:
        return [], []
    angle = contact_facing(front, facing)
    picks = pick_side_spots(
        state,
        our_alliance,
        fighting,
        free,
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


def side_report(picks: Sequence[SidePick]) -> str | None:
    """``unit 2 → left of the fight, unit 9 holding (no free spot)``."""
    if not picks:
        return None
    parts: list[str] = []
    for pick in picks:
        if pick.holding or pick.spot is None or pick.side is None:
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
