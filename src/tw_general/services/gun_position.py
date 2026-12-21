"""Move our guns into range and start them firing."""

import json
import math
from collections.abc import Collection, Mapping, MutableMapping
from functools import lru_cache
from pathlib import Path

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import AbilityIntent, MoveIntent, OrderIntent, ToggleIntent
from tw_general.services.line_order import LineFront, ahead_sign, facing_enemy
from tw_general.services.report import distance
from tw_general.services.unit_abilities import AbilityBook

GUNS_MARK = "guns"
GUN_RANGE_M = 350.0
RANGE_INSET_M = 50.0
BEHIND_M = 80.0
ARRIVE_M = 15.0
SPOT_SHIFT_M = 30.0
RESEND_S = 30.0
THREAT_M = 100.0
GUN_WIDTH_M = 30.0

_CATALOGUE_PATH = Path(__file__).resolve().parents[1] / "data" / "napoleon_units.json"


class GunPositionTrack:
    """Per-gun memory kept on the commander: last spot, last move, unlimbered."""

    def __init__(self) -> None:
        self.last_spot: tuple[float, float] | None = None
        self.last_order_s: float | None = None
        self.unlimbered = False
        self.note = ""


def gun_position_orders(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    ordered: Collection[int] = (),
    displaced: Collection[int] = (),
    opened: Collection[int] = (),
    owned: Collection[int] | None = None,
    memory: MutableMapping[int, GunPositionTrack] | None = None,
    abilities: AbilityBook | None = None,
    ranges: Mapping[str, float] | None = None,
    now_s: float = 0.0,
) -> list[OrderIntent]:
    """Walk each free gun into range, then unlimber it and turn fire at will on.

    A gun the general already gave a move, attack, halt, release or ability is
    left alone. One the general moved or sent into an attack forgets its spot,
    so the next decision can unlimber it again. Range is the unit type's
    ``range`` when the catalogue has one, otherwise 350 m. The aim point is
    50 m inside that range. It stays at least 80 m behind the infantry line.
    The move is sent again only when the point shifts by more than 30 m, or
    30 s have passed and the gun has not unlimbered there yet.
    """
    tracks = {} if memory is None else memory
    busy = set(ordered)
    moved = set(displaced)
    held_open = set(opened)
    allowed = None if owned is None else set(owned)
    active: set[int] = set()
    orders: list[OrderIntent] = []
    for unit in _our_guns(state, our_alliance):
        if unit.index in moved:
            _reset(tracks, unit.index)
        elif unit.index in held_open:
            _remember_unlimber(tracks, unit.index)
        if unit.index in busy or (allowed is not None and unit.index not in allowed):
            continue
        active.add(unit.index)
        track = tracks.setdefault(unit.index, GunPositionTrack())
        orders.extend(
            _orders_for(
                unit,
                state,
                our_alliance,
                front,
                track,
                abilities,
                ranges,
                now_s,
            )
        )
    for index, track in tracks.items():
        if index not in active:
            track.note = ""
    return orders


def gun_position_report(
    state: BattleState,
    our_alliance: int,
    memory: Mapping[int, GunPositionTrack] | None = None,
) -> str | None:
    """``a2.1.7 firing`` / ``moving up`` / ``unlimbering``, or nothing."""
    tracks = {} if memory is None else memory
    parts: list[str] = []
    for unit in _our_guns(state, our_alliance):
        track = tracks.get(unit.index)
        if track is None or not track.note:
            continue
        parts.append(f"a{our_alliance}.1.{unit.index} {track.note}")
    if not parts:
        return None
    return "; ".join(parts)


def guns_line(position: str | None, assault: str | None) -> str | None:
    """One ``guns:`` line. Position text first, then the assault text."""
    parts = [part for part in (position, assault) if part]
    if not parts:
        return None
    return "; ".join(parts)


def gun_range_m(type_name: str | None, ranges: Mapping[str, float] | None = None) -> float:
    """The type's own range, or 350 m when the catalogue has none."""
    if not type_name:
        return GUN_RANGE_M
    if ranges is not None:
        value = ranges.get(type_name)
        if _positive(value):
            return float(value)
        return GUN_RANGE_M
    entry = _catalogue().get(type_name)
    if isinstance(entry, dict) and _positive(entry.get("range")):
        return float(entry["range"])
    return GUN_RANGE_M


def _orders_for(
    unit: Unit,
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: GunPositionTrack,
    abilities: AbilityBook | None,
    ranges: Mapping[str, float] | None,
    now_s: float,
) -> list[OrderIntent]:
    enemy = _nearest_enemy(unit, state, our_alliance)
    if enemy is None:
        track.note = ""
        return []
    type_name = None if abilities is None else abilities.type_name(unit.index)
    range_m = gun_range_m(type_name, ranges)
    if distance(unit.x, unit.z, enemy.x, enemy.z) <= range_m:
        return _open_fire(unit, track)
    spot = _firing_spot(unit, enemy, front, max(range_m - RANGE_INSET_M, 0.0))
    if distance(unit.x, unit.z, spot[0], spot[1]) <= ARRIVE_M:
        return _open_fire(unit, track)
    if _threatened(unit, state, our_alliance):
        track.note = _held_note(track)
        return []
    if not _should_move(track, spot, now_s):
        track.note = "moving up"
        return []
    _remember_move(track, spot, now_s)
    track.note = "moving up"
    return [_move(unit, spot, enemy)]


def _open_fire(unit: Unit, track: GunPositionTrack) -> list[OrderIntent]:
    if track.unlimbered:
        track.note = "firing"
        return []
    track.unlimbered = True
    track.note = "unlimbering"
    return [
        AbilityIntent(unit=unit.index, name="unlimber"),
        ToggleIntent(action="fire_at_will", unit=unit.index, on=True),
    ]


def _move(unit: Unit, spot: tuple[float, float], enemy: Unit) -> MoveIntent:
    return MoveIntent(
        unit=unit.index,
        x=spot[0],
        z=spot[1],
        run=True,
        angle=facing_enemy(spot[0], spot[1], (enemy.x, enemy.z)),
        width=GUN_WIDTH_M,
    )


def _firing_spot(
    gun: Unit,
    enemy: Unit,
    front: LineFront,
    aim_m: float,
) -> tuple[float, float]:
    """A point aim_m from the enemy, at least 80 m behind the infantry line."""
    if front.z is None:
        return _along((gun.x, gun.z), enemy, aim_m)
    origin = (front.x_center, front.z)
    point = _along(origin, enemy, aim_m)
    sign = ahead_sign(front.z, (enemy.x, enemy.z))
    if (point[1] - front.z) * sign <= -BEHIND_M:
        return point
    return _at_z(origin, enemy, front.z - BEHIND_M * sign)


def _along(origin: tuple[float, float], enemy: Unit, aim_m: float) -> tuple[float, float]:
    """The point on the line from origin to the enemy, aim_m metres from the enemy."""
    dx = origin[0] - enemy.x
    dz = origin[1] - enemy.z
    dist = math.hypot(dx, dz)
    if dist == 0.0:
        return origin
    scale = aim_m / dist
    return (enemy.x + dx * scale, enemy.z + dz * scale)


def _at_z(origin: tuple[float, float], enemy: Unit, z: float) -> tuple[float, float]:
    dz = enemy.z - origin[1]
    if dz == 0.0:
        return (origin[0], z)
    t = (z - origin[1]) / dz
    return (origin[0] + t * (enemy.x - origin[0]), z)


def _should_move(track: GunPositionTrack, spot: tuple[float, float], now_s: float) -> bool:
    if track.last_spot is None or track.last_order_s is None:
        return True
    shifted = distance(track.last_spot[0], track.last_spot[1], spot[0], spot[1])
    if shifted > SPOT_SHIFT_M:
        return True
    if track.unlimbered:
        return False
    return now_s - track.last_order_s > RESEND_S


def _remember_move(track: GunPositionTrack, spot: tuple[float, float], now_s: float) -> None:
    track.last_spot = spot
    track.last_order_s = now_s
    track.unlimbered = False


def _held_note(track: GunPositionTrack) -> str:
    if track.unlimbered:
        return "firing"
    if track.last_spot is not None:
        return "moving up"
    return ""


def _reset(tracks: MutableMapping[int, GunPositionTrack], index: int) -> None:
    track = tracks.get(index)
    if track is None:
        return
    track.last_spot = None
    track.last_order_s = None
    track.unlimbered = False
    track.note = ""


def _remember_unlimber(tracks: MutableMapping[int, GunPositionTrack], index: int) -> None:
    track = tracks.setdefault(index, GunPositionTrack())
    track.unlimbered = True
    track.note = ""


def _our_guns(state: BattleState, our_alliance: int) -> list[Unit]:
    found: dict[int, Unit] = {}
    for unit in state.units:
        if unit.alliance != our_alliance or unit.army != 1:
            continue
        if unit.index in found or not _controllable(unit):
            continue
        found[unit.index] = unit
    return [found[index] for index in sorted(found)]


def _controllable(unit: Unit) -> bool:
    return (
        unit.type is UnitType.art
        and unit.men > 0
        and not unit.gone
        and unit.routing is not True
        and unit.shattered is not True
    )


def _nearest_enemy(unit: Unit, state: BattleState, our_alliance: int) -> Unit | None:
    enemies = [enemy for enemy in state.units if _aim_enemy(enemy, our_alliance)]
    if not enemies:
        return None
    return min(
        enemies,
        key=lambda enemy: (distance(unit.x, unit.z, enemy.x, enemy.z), enemy.index),
    )


def _aim_enemy(unit: Unit, our_alliance: int) -> bool:
    return (
        unit.alliance != our_alliance
        and unit.army == 1
        and unit.men > 0
        and not unit.gone
        and unit.routing is not True
        and unit.shattered is not True
    )


def _threatened(unit: Unit, state: BattleState, our_alliance: int) -> bool:
    for enemy in state.units:
        if enemy.alliance == our_alliance or enemy.army != 1:
            continue
        if enemy.type not in (UnitType.inf, UnitType.cav):
            continue
        if enemy.men <= 0 or enemy.gone or enemy.shattered is True:
            continue
        if distance(unit.x, unit.z, enemy.x, enemy.z) <= THREAT_M:
            return True
    return False


def _positive(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


@lru_cache(maxsize=1)
def _catalogue() -> Mapping[str, object]:
    loaded = json.loads(_CATALOGUE_PATH.read_text(encoding="utf-8"))
    if isinstance(loaded, dict):
        return loaded
    return {}
