"""Send spare cavalry to counter, flank, cycle-charge, clean up, or wait."""

import math
from collections.abc import Collection, Mapping, MutableMapping

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import AttackIntent, MoveIntent, OrderIntent
from tw_general.services.line_order import (
    LineFront,
    ahead_sign,
    enemy_centroid,
    facing_enemy,
)
from tw_general.services.report import distance, facing_side

CAVALRY_MARK = "cavalry"
RECOVER_FRACTION = 0.40
MELEE_M = 35.0
MELEE_S = 20.0
PULL_BACK_M = 100.0
RECHARGE_S = 15.0
COUNTER_M = 250.0
COUNTER_SAFE_M = 150.0
FLANK_ENGAGE_M = 150.0
FLANK_SAFE_M = 100.0
REAR_M = 60.0
CLEANUP_ROUTING_M = 400.0
WAIT_COOLDOWN_S = 60.0
WAIT_DRIFT_M = 30.0
WAIT_BEHIND_M = 80.0
CAVALRY_WIDTH_M = 40.0
RESEND_S = 30.0
_CHARGE_RULES = frozenset({"counter", "flank", "cleanup"})


class CavalryTrack:
    """Per-unit memory kept on the commander, like regroup cooldowns."""

    def __init__(self) -> None:
        self.rule = "waiting"
        self.target: int | None = None
        self.melee_start_s: float | None = None
        self.charge_after_s = 0.0
        self.wait_until_s = 0.0
        self.deploy: tuple[float, float] | None = None
        self.note = "waiting"
        self.last_rule: str | None = None
        self.last_target: int | None = None
        self.last_order_s: float | None = None


def cavalry_orders(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    ordered: Collection[int] = (),
    owned: Collection[int] | None = None,
    memory: MutableMapping[int, CavalryTrack] | None = None,
    now_s: float = 0.0,
) -> list[OrderIntent]:
    """Order each spare cavalry unit by the first rule that applies."""
    tracks = {} if memory is None else memory
    busy = set(ordered)
    allowed = None if owned is None else set(owned)
    orders: list[OrderIntent] = []
    for unit in _spare_cavalry(state, our_alliance):
        track = tracks.setdefault(unit.index, CavalryTrack())
        if track.deploy is None:
            track.deploy = (unit.x, unit.z)
        if not _available(unit, busy, allowed):
            continue
        order = _decide(unit, state, our_alliance, front, track, now_s)
        if order is not None and _should_send(track, now_s):
            _remember_sent(track, now_s)
            orders.append(order)
    return orders


def cavalry_report(
    state: BattleState,
    our_alliance: int,
    memory: Mapping[int, CavalryTrack] | None = None,
) -> str:
    """The text after ``cavalry:`` for the commander report."""
    tracks = {} if memory is None else memory
    parts: list[str] = []
    for unit in _spare_cavalry(state, our_alliance):
        tag = f"a{our_alliance}.1.{unit.index}"
        track = tracks.get(unit.index)
        note = "waiting" if track is None else track.note
        parts.append(f"{tag} {note}")
    if not parts:
        return "none"
    return "; ".join(parts)


def waiting_spot(
    unit: Unit,
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    deploy: tuple[float, float] | None,
) -> tuple[float, float] | None:
    """80 m behind the nearer line end, or the deploy spot when there is no line."""
    if front.z is not None and front.slots:
        ends = [front.slot_of(front.slots[0]), front.slot_of(front.slots[-1])]
        spots = [spot for spot in ends if spot is not None]
        if spots:
            nearest = min(spots, key=lambda spot: distance(unit.x, unit.z, spot[0], spot[1]))
            enemy = enemy_centroid(state, our_alliance)
            z = nearest[1] - WAIT_BEHIND_M * ahead_sign(front.z, enemy)
            return (nearest[0], z)
    return deploy


def _decide(
    unit: Unit,
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: CavalryTrack,
    now_s: float,
) -> OrderIntent | None:
    if _recovering(unit):
        return _recover(unit, state, our_alliance, front, track)
    unsafe = _leave_unsafe_counter(unit, state, our_alliance, front, track)
    if unsafe is not None:
        return unsafe
    pulled = _pull_back(unit, state, our_alliance, front, track, now_s)
    if pulled is not None:
        return pulled
    if now_s < track.charge_after_s:
        _note_rule(track, "waiting", None)
        track.note = "pulling back"
        return None
    counter = _counter(unit, state, our_alliance)
    if counter is not None:
        return _charge(unit, counter, state, our_alliance, track, "counter", now_s)
    flank = _flank_target(unit, state, our_alliance)
    if flank is not None:
        return _flank(unit, flank, state, our_alliance, track, now_s)
    cleanup = _cleanup_target(unit, state, our_alliance)
    if cleanup is not None:
        return _charge(unit, cleanup, state, our_alliance, track, "cleanup", now_s)
    return _wait(unit, state, our_alliance, front, track, now_s)


def _recover(
    unit: Unit,
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: CavalryTrack,
) -> MoveIntent | None:
    _note_rule(track, "recover", None)
    track.note = "recovering"
    return _walk_to_spot(unit, state, our_alliance, front, track, force=True)


def _pull_back(
    unit: Unit,
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: CavalryTrack,
    now_s: float,
) -> MoveIntent | None:
    if track.rule not in _CHARGE_RULES or track.target is None:
        _refresh_melee(unit, state, our_alliance, track, now_s)
        return None
    target = _enemy_by_index(state, our_alliance, track.target)
    if target is None or target.gone or target.men <= 0:
        _note_rule(track, "waiting", None)
        return None
    gap = distance(unit.x, unit.z, target.x, target.z)
    if gap > MELEE_M:
        track.melee_start_s = None
        return None
    if track.melee_start_s is None:
        track.melee_start_s = now_s
        return None
    if now_s - track.melee_start_s < MELEE_S:
        return None
    dest = _pull_back_point(unit, target, state, our_alliance, front, track)
    _note_rule(track, "pull_back", target.index)
    track.charge_after_s = now_s + RECHARGE_S
    track.note = "pulling back"
    enemy = enemy_centroid(state, our_alliance)
    return MoveIntent(
        unit=unit.index,
        x=dest[0],
        z=dest[1],
        run=True,
        angle=facing_enemy(dest[0], dest[1], enemy),
        width=CAVALRY_WIDTH_M,
    )


def _charge(
    unit: Unit,
    target: Unit,
    state: BattleState,
    our_alliance: int,
    track: CavalryTrack,
    rule: str,
    now_s: float,
) -> AttackIntent:
    _note_rule(track, rule, target.index)
    if rule == "counter":
        track.note = f"countering a{target.alliance}.1.{target.index}"
    elif rule == "flank":
        track.note = f"charging a{target.alliance}.1.{target.index} (flank)"
    else:
        track.note = f"charging a{target.alliance}.1.{target.index}"
    _refresh_melee(unit, state, our_alliance, track, now_s)
    return AttackIntent(unit=unit.index, target=target.index, run=True)


def _flank(
    unit: Unit,
    target: Unit,
    state: BattleState,
    our_alliance: int,
    track: CavalryTrack,
    now_s: float,
) -> OrderIntent:
    side = _side_of(unit, target)
    if side != "front":
        return _charge(unit, target, state, our_alliance, track, "flank", now_s)
    dest = _rear_point(target)
    _note_rule(track, "flank_move", target.index)
    track.note = f"charging a{target.alliance}.1.{target.index} (flank)"
    enemy = enemy_centroid(state, our_alliance)
    return MoveIntent(
        unit=unit.index,
        x=dest[0],
        z=dest[1],
        run=True,
        angle=facing_enemy(dest[0], dest[1], enemy),
        width=CAVALRY_WIDTH_M,
    )


def _wait(
    unit: Unit,
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: CavalryTrack,
    now_s: float,
) -> MoveIntent | None:
    _note_rule(track, "waiting", None)
    track.note = "waiting"
    if front.z is None or not front.slots:
        return None
    if now_s < track.wait_until_s:
        return None
    move = _walk_to_spot(unit, state, our_alliance, front, track, force=False)
    if move is not None:
        track.wait_until_s = now_s + WAIT_COOLDOWN_S
    return move


def _leave_unsafe_counter(
    unit: Unit,
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: CavalryTrack,
) -> MoveIntent | None:
    if track.rule != "counter" or track.target is None:
        return None
    target = _enemy_by_index(state, our_alliance, track.target)
    if target is None or target.gone or target.men <= 0:
        return None
    if not _infantry_covers(target, state, our_alliance, COUNTER_SAFE_M):
        return None
    _note_rule(track, "waiting", None)
    track.note = "waiting"
    return _walk_to_spot(unit, state, our_alliance, front, track, force=True, run=True)


def _walk_to_spot(
    unit: Unit,
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: CavalryTrack,
    *,
    force: bool,
    run: bool = False,
) -> MoveIntent | None:
    spot = waiting_spot(unit, state, our_alliance, front, track.deploy)
    if spot is None:
        return None
    if not force and distance(unit.x, unit.z, spot[0], spot[1]) <= WAIT_DRIFT_M:
        return None
    if force and distance(unit.x, unit.z, spot[0], spot[1]) <= WAIT_DRIFT_M:
        return None
    enemy = enemy_centroid(state, our_alliance)
    return MoveIntent(
        unit=unit.index,
        x=spot[0],
        z=spot[1],
        run=run,
        angle=facing_enemy(spot[0], spot[1], enemy),
        width=CAVALRY_WIDTH_M,
    )


def _counter(unit: Unit, state: BattleState, our_alliance: int) -> Unit | None:
    threatened = [
        foe
        for foe in _threatened_cavalry(state, our_alliance)
        if not _infantry_covers(foe, state, our_alliance, COUNTER_SAFE_M)
    ]
    if not threatened:
        return None
    return min(
        threatened,
        key=lambda foe: (distance(unit.x, unit.z, foe.x, foe.z), foe.index),
    )


def _flank_target(unit: Unit, state: BattleState, our_alliance: int) -> Unit | None:
    engaged = [
        foe
        for foe in _engaged_infantry(state, our_alliance)
        if not _infantry_covers(foe, state, our_alliance, FLANK_SAFE_M, ignore=foe.index)
    ]
    if not engaged:
        return None
    facing = [foe for foe in engaged if foe.bearing is not None]
    if not facing:
        return None
    return min(
        facing,
        key=lambda foe: (distance(unit.x, unit.z, foe.x, foe.z), foe.index),
    )


def _cleanup_target(unit: Unit, state: BattleState, our_alliance: int) -> Unit | None:
    found: list[Unit] = []
    for foe in _living_enemies(state, our_alliance):
        if foe.routing is not True:
            continue
        if distance(unit.x, unit.z, foe.x, foe.z) > CLEANUP_ROUTING_M:
            continue
        if _infantry_covers(foe, state, our_alliance, FLANK_SAFE_M, ignore=foe.index):
            continue
        found.append(foe)
    if not found:
        return None
    return min(found, key=lambda foe: (distance(unit.x, unit.z, foe.x, foe.z), foe.index))


def _infantry_covers(
    target: Unit,
    state: BattleState,
    our_alliance: int,
    radius: float,
    *,
    ignore: int | None = None,
) -> bool:
    for foe in _living_enemies(state, our_alliance):
        if foe.type is not UnitType.inf or foe.routing is True or foe.shattered:
            continue
        if ignore is not None and foe.index == ignore:
            continue
        if distance(target.x, target.z, foe.x, foe.z) <= radius:
            return True
    return False


def _threatened_cavalry(state: BattleState, our_alliance: int) -> list[Unit]:
    screens = [
        unit
        for unit in state.units
        if unit.alliance == our_alliance
        and unit.army == 1
        and unit.men > 0
        and not unit.gone
        and unit.type in (UnitType.inf, UnitType.art)
    ]
    found: list[Unit] = []
    for foe in _living_enemies(state, our_alliance):
        if foe.type is not UnitType.cav or foe.routing is True or foe.shattered:
            continue
        if any(distance(foe.x, foe.z, screen.x, screen.z) <= COUNTER_M for screen in screens):
            found.append(foe)
    return found


def _engaged_infantry(state: BattleState, our_alliance: int) -> list[Unit]:
    ours = [
        unit
        for unit in state.units
        if unit.alliance == our_alliance
        and unit.army == 1
        and unit.men > 0
        and not unit.gone
        and unit.type is UnitType.inf
    ]
    found: list[Unit] = []
    for foe in _living_enemies(state, our_alliance):
        if foe.type is not UnitType.inf or foe.routing is True or foe.shattered:
            continue
        if any(distance(foe.x, foe.z, friend.x, friend.z) <= FLANK_ENGAGE_M for friend in ours):
            found.append(foe)
    return found


def _pull_back_point(
    unit: Unit,
    target: Unit,
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: CavalryTrack,
) -> tuple[float, float]:
    anchor = _line_anchor(state, our_alliance, front, track)
    dx = anchor[0] - target.x
    dz = anchor[1] - target.z
    gap = math.hypot(dx, dz)
    if gap == 0.0:
        dx = unit.x - target.x
        dz = unit.z - target.z
        gap = math.hypot(dx, dz)
    if gap == 0.0:
        return (target.x, target.z - PULL_BACK_M)
    return (target.x + PULL_BACK_M * dx / gap, target.z + PULL_BACK_M * dz / gap)


def _rear_point(target: Unit) -> tuple[float, float]:
    """60 m behind the enemy, opposite its bearing. 0 faces +z."""
    bearing = 0.0 if target.bearing is None else target.bearing
    radians = math.radians(bearing)
    return (target.x - REAR_M * math.sin(radians), target.z - REAR_M * math.cos(radians))


def _line_anchor(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: CavalryTrack,
) -> tuple[float, float]:
    if front.z is not None:
        return (front.x_center, front.z)
    ours = [
        unit
        for unit in state.units
        if unit.alliance == our_alliance
        and unit.army == 1
        and unit.men > 0
        and not unit.gone
        and unit.type is UnitType.inf
    ]
    if ours:
        return (
            sum(unit.x for unit in ours) / len(ours),
            sum(unit.z for unit in ours) / len(ours),
        )
    if track.deploy is not None:
        return track.deploy
    return (0.0, 0.0)


def _side_of(unit: Unit, target: Unit) -> str:
    if target.bearing is None:
        return "front"
    return facing_side(target.bearing, unit.x - target.x, unit.z - target.z)


def _recovering(unit: Unit) -> bool:
    if unit.initial_men is None or unit.initial_men <= 0:
        return False
    return unit.men < RECOVER_FRACTION * unit.initial_men


def _available(unit: Unit, busy: set[int], allowed: set[int] | None) -> bool:
    if unit.index in busy:
        return False
    if allowed is not None and unit.index not in allowed:
        return False
    return True


def _spare_cavalry(state: BattleState, our_alliance: int) -> list[Unit]:
    found: dict[int, Unit] = {}
    for unit in state.units:
        if unit.alliance != our_alliance or unit.army != 1:
            continue
        if unit.index in found:
            continue
        if not _is_spare(unit):
            continue
        found[unit.index] = unit
    return [found[index] for index in sorted(found)]


def _is_spare(unit: Unit) -> bool:
    if unit.index == 1 or unit.type is not UnitType.cav:
        return False
    if unit.gone or unit.men <= 0 or unit.routing or unit.shattered:
        return False
    return True


def _living_enemies(state: BattleState, our_alliance: int) -> list[Unit]:
    return [
        unit
        for unit in state.units
        if unit.alliance != our_alliance and unit.army == 1 and unit.men > 0 and not unit.gone
    ]


def _enemy_by_index(state: BattleState, our_alliance: int, index: int) -> Unit | None:
    for unit in state.units:
        if unit.alliance != our_alliance and unit.army == 1 and unit.index == index:
            return unit
    return None


def _should_send(track: CavalryTrack, now_s: float) -> bool:
    if track.last_order_s is None:
        return True
    if track.rule != track.last_rule or track.target != track.last_target:
        return True
    return now_s - track.last_order_s > RESEND_S


def _remember_sent(track: CavalryTrack, now_s: float) -> None:
    track.last_rule = track.rule
    track.last_target = track.target
    track.last_order_s = now_s


def _note_rule(track: CavalryTrack, rule: str, target: int | None) -> None:
    if track.rule != rule or track.target != target:
        track.melee_start_s = None
    track.rule = rule
    track.target = target


def _refresh_melee(
    unit: Unit,
    state: BattleState,
    our_alliance: int,
    track: CavalryTrack,
    now_s: float,
) -> None:
    if track.target is None:
        track.melee_start_s = None
        return
    target = _enemy_by_index(state, our_alliance, track.target)
    if target is None:
        track.melee_start_s = None
        return
    if distance(unit.x, unit.z, target.x, target.z) <= MELEE_M:
        if track.melee_start_s is None:
            track.melee_start_s = now_s
        return
    track.melee_start_s = None
