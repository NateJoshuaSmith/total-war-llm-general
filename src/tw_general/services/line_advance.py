"""Advance the infantry line when we must attack and the enemy is still far."""

from collections.abc import Collection

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import AttackIntent, LineIntent, MoveIntent, OrderIntent
from tw_general.services.line_order import LineFront, ahead_sign, enemy_centroid
from tw_general.services.report import distance

ADVANCE_MARK = "advance"
ADVANCE_STEP_M = 60.0
ADVANCE_CLEAR_M = 250.0
ADVANCE_CLOSE_M = 20.0
ADVANCE_CAV_M = 250.0
ADVANCE_STOP_M = 160.0
ADVANCE_HALT_M = 200.0
ADVANCE_COOLDOWN_S = 60.0


class AdvanceTrack:
    """Memory for one battle: last step, last gap, and whether a halt is due."""

    def __init__(self) -> None:
        self.last_step_s: float | None = None
        self.last_gap_m: float | None = None
        self.last_line_z: float | None = None
        self.watching_halt = False
        self.note = "off"

    def clear(self) -> None:
        self.last_step_s = None
        self.last_gap_m = None
        self.last_line_z = None
        self.watching_halt = False
        self.note = "off"


def enemy_wins_on_time(timeout_winner: int | None, our_side: int | None) -> bool:
    """True when the battle file gives the clock to the other XML alliance.

    ``timeout_winner`` and ``our_side`` are XML ids 0 or 1, not Lua alliances.
    Unknown values leave the advance rule off.
    """
    if timeout_winner not in (0, 1) or our_side not in (0, 1):
        return False
    return timeout_winner != our_side


def plan_advance(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: AdvanceTrack,
    *,
    enabled: bool,
    squared: Collection[int] = (),
    general_holds: bool = False,
    now_s: float = 0.0,
) -> LineIntent | None:
    """A line to walk, or nothing. Updates ``track.note`` for the report."""
    if not enabled:
        track.note = "off"
        _remember_gap(state, our_alliance, front, track)
        return None
    if front.z is None:
        track.note = "off"
        _remember_gap(state, our_alliance, front, track)
        return None

    halt = _halt_line(state, our_alliance, front, track)
    if halt is not None:
        track.note = "in contact"
        track.watching_halt = False
        _remember_gap(state, our_alliance, front, track, line_z=halt.z)
        return halt

    reason = _hold_reason(
        state,
        our_alliance,
        front,
        track,
        squared=squared,
        general_holds=general_holds,
        now_s=now_s,
    )
    if reason is not None:
        track.note = reason
        _remember_gap(state, our_alliance, front, track)
        return None

    stepped = _step_line(state, our_alliance, front)
    if stepped is None:
        track.note = "in contact"
        _remember_gap(state, our_alliance, front, track)
        return None
    track.note = f"stepping to z={_num(stepped.z)}"
    track.last_step_s = now_s
    track.watching_halt = True
    _remember_gap(state, our_alliance, front, track, line_z=stepped.z)
    return stepped


def general_holds_infantry(
    orders: Collection[OrderIntent],
    line_orders: Collection[LineIntent],
    state: BattleState,
    our_alliance: int,
) -> bool:
    """True when the general sent line, or a move or attack, to any infantry."""
    if line_orders:
        return True
    infantry = {
        unit.index
        for unit in state.units
        if unit.alliance == our_alliance and unit.army == 1 and unit.type is UnitType.inf
    }
    return any(
        isinstance(order, (MoveIntent, AttackIntent)) and order.unit in infantry for order in orders
    )


def _halt_line(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: AdvanceTrack,
) -> LineIntent | None:
    if not track.watching_halt or front.z is None:
        return None
    if not _enemy_near_line(state, our_alliance, front, ADVANCE_HALT_M):
        return None
    average = _average_infantry_z(state, our_alliance)
    if average is None:
        return None
    return LineIntent(z=average, x_center=front.x_center, spacing=front.spacing)


def _hold_reason(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: AdvanceTrack,
    *,
    squared: Collection[int],
    general_holds: bool,
    now_s: float,
) -> str | None:
    if _infantry_squared(state, our_alliance, squared):
        return "holding (square)"
    if _cavalry_near_line(state, our_alliance, front):
        return "holding (cavalry near)"
    if _enemy_closing(state, our_alliance, front, track):
        return "holding (enemy closing)"
    if _contact(state, our_alliance, front):
        return "in contact"
    if general_holds:
        return track.note if track.note != "off" else "in contact"
    if track.last_step_s is not None and now_s - track.last_step_s < ADVANCE_COOLDOWN_S:
        if track.note.startswith("stepping"):
            return track.note
        return "in contact"
    return None


def _step_line(state: BattleState, our_alliance: int, front: LineFront) -> LineIntent | None:
    if front.z is None:
        return None
    enemy = enemy_centroid(state, our_alliance)
    if enemy is None:
        return None
    sign = ahead_sign(front.z, enemy)
    target = front.z + ADVANCE_STEP_M * sign
    nearest = _nearest_enemy_infantry(state, our_alliance)
    if nearest is not None:
        gap = distance(nearest.x, nearest.z, front.x_center, target)
        if gap < ADVANCE_STOP_M:
            room = distance(nearest.x, nearest.z, front.x_center, front.z) - ADVANCE_STOP_M
            if room <= 0:
                return None
            step = min(ADVANCE_STEP_M, room)
            target = front.z + step * sign
            if distance(nearest.x, nearest.z, front.x_center, target) < ADVANCE_STOP_M:
                target = nearest.z - ADVANCE_STOP_M * sign
    if target == front.z:
        return None
    return LineIntent(z=target, x_center=front.x_center, spacing=front.spacing)


def _contact(state: BattleState, our_alliance: int, front: LineFront) -> bool:
    if _enemy_near_infantry(state, our_alliance, ADVANCE_CLEAR_M):
        return True
    nearest = _nearest_enemy_infantry(state, our_alliance)
    if nearest is None or front.z is None:
        return False
    return distance(nearest.x, nearest.z, front.x_center, front.z) <= ADVANCE_STOP_M


def _enemy_closing(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: AdvanceTrack,
) -> bool:
    if track.last_gap_m is None or track.last_line_z is None:
        return False
    gap = _infantry_gap(state, our_alliance, front, track.last_line_z)
    if gap is None:
        return False
    return track.last_gap_m - gap >= ADVANCE_CLOSE_M


def _remember_gap(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    track: AdvanceTrack,
    *,
    line_z: float | None = None,
) -> None:
    z = front.z if line_z is None else line_z
    track.last_line_z = z
    track.last_gap_m = None if z is None else _infantry_gap(state, our_alliance, front, z)


def _infantry_gap(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    line_z: float,
) -> float | None:
    nearest = _nearest_enemy_infantry(state, our_alliance)
    if nearest is None:
        return None
    return distance(nearest.x, nearest.z, front.x_center, line_z)


def _enemy_near_infantry(state: BattleState, our_alliance: int, metres: float) -> bool:
    ours = _our_infantry(state, our_alliance)
    foes = _threats(state, our_alliance)
    return any(
        distance(friend.x, friend.z, foe.x, foe.z) <= metres for friend in ours for foe in foes
    )


def _enemy_near_line(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    metres: float,
) -> bool:
    if front.z is None:
        return False
    for foe in _threats(state, our_alliance):
        if distance(foe.x, foe.z, front.x_center, front.z) <= metres:
            return True
        if any(
            distance(foe.x, foe.z, friend.x, friend.z) <= metres
            for friend in _our_infantry(state, our_alliance)
        ):
            return True
    return False


def _cavalry_near_line(state: BattleState, our_alliance: int, front: LineFront) -> bool:
    if front.z is None:
        return False
    cavalry = [unit for unit in _threats(state, our_alliance) if unit.type is UnitType.cav]
    return any(
        distance(unit.x, unit.z, front.x_center, front.z) <= ADVANCE_CAV_M
        or any(
            distance(unit.x, unit.z, friend.x, friend.z) <= ADVANCE_CAV_M
            for friend in _our_infantry(state, our_alliance)
        )
        for unit in cavalry
    )


def _infantry_squared(
    state: BattleState,
    our_alliance: int,
    squared: Collection[int],
) -> bool:
    square = set(squared)
    return any(unit.index in square for unit in _our_infantry(state, our_alliance))


def _average_infantry_z(state: BattleState, our_alliance: int) -> float | None:
    ours = _our_infantry(state, our_alliance)
    if not ours:
        return None
    return sum(unit.z for unit in ours) / len(ours)


def _nearest_enemy_infantry(state: BattleState, our_alliance: int) -> Unit | None:
    foes = [unit for unit in _threats(state, our_alliance) if unit.type is UnitType.inf]
    if not foes:
        return None
    ours = _our_infantry(state, our_alliance)
    if not ours:
        return foes[0]
    return min(
        foes,
        key=lambda foe: (
            min(distance(foe.x, foe.z, friend.x, friend.z) for friend in ours),
            foe.index,
        ),
    )


def _our_infantry(state: BattleState, our_alliance: int) -> list[Unit]:
    found: dict[int, Unit] = {}
    for unit in state.units:
        if unit.alliance != our_alliance or unit.army != 1:
            continue
        if unit.index in found or not _living(unit) or unit.type is not UnitType.inf:
            continue
        found[unit.index] = unit
    return list(found.values())


def _threats(state: BattleState, our_alliance: int) -> list[Unit]:
    found: list[Unit] = []
    seen: set[tuple[int, int]] = set()
    for unit in state.units:
        if unit.alliance == our_alliance or unit.army != 1:
            continue
        key = (unit.alliance, unit.index)
        if key in seen or not _living(unit) or unit.routing is True:
            continue
        if unit.type not in (UnitType.inf, UnitType.cav):
            continue
        seen.add(key)
        found.append(unit)
    return found


def _living(unit: Unit) -> bool:
    return not unit.gone and unit.men > 0


def _num(value: float) -> str:
    whole = int(value)
    if value == whole:
        return str(whole)
    return f"{value:g}"
