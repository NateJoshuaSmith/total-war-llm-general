"""March the infantry row as one group, then hand each unit its slot."""

from collections.abc import Collection, Sequence

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import GroupMoveIntent, LineIntent, MoveIntent
from tw_general.services.line_order import (
    LINE_GAP_M,
    LineFront,
    enemy_centroid,
    line_facing,
    line_width,
)
from tw_general.services.report import distance

LINE_MARCH_MARK = "line-march"
LINE_PLACE_MARK = "line-place"
MARCH_ARRIVE_M = 30.0
MARCH_TIMEOUT_S = 90.0
MARCH_ENEMY_M = 180.0
MARCH_LONG_M = 60.0
GROUP_MOVE_MAX_UNITS = 8
GROUP_MOVE_MAX_WIDTH_M = 400.0
GROUP_MOVE_MIN_UNITS = 2


def row_march_width(spacing: float, count: int) -> float:
    """Group width for a marching row: spacing times n, minus the gap, at most 400 m."""
    if count <= 0:
        return GROUP_MOVE_MAX_WIDTH_M
    return min(spacing * count - LINE_GAP_M, GROUP_MOVE_MAX_WIDTH_M)


class LineMarch:
    """One group march of the row, waiting for hand-off."""

    def __init__(self) -> None:
        self.units: list[int] = []
        self.started_s: float = 0.0
        self.x_center: float = 0.0
        self.z: float = 0.0
        self.spacing: float = 0.0
        self.angle: float = 0.0

    def clear(self) -> None:
        self.units = []
        self.started_s = 0.0
        self.x_center = 0.0
        self.z = 0.0
        self.spacing = 0.0
        self.angle = 0.0

    def active(self) -> bool:
        return len(self.units) >= GROUP_MOVE_MIN_UNITS

    def start(
        self,
        units: Sequence[int],
        *,
        started_s: float,
        x_center: float,
        z: float,
        spacing: float,
        angle: float,
    ) -> None:
        self.units = list(units)
        self.started_s = started_s
        self.x_center = x_center
        self.z = z
        self.spacing = spacing
        self.angle = angle

    def report(self) -> str | None:
        """``marching`` while a group march is on, otherwise no line text."""
        if self.active():
            return "marching"
        return None


def group_march(
    units: Sequence[int],
    line: LineIntent,
    angle: float,
) -> GroupMoveIntent | None:
    """One walk for 2 to 8 row units, or nothing when a group cannot form."""
    ordered = list(units)
    if not GROUP_MOVE_MIN_UNITS <= len(ordered) <= GROUP_MOVE_MAX_UNITS:
        return None
    return GroupMoveIntent(
        units=ordered,
        x=line.x_center,
        z=line.z,
        angle=angle,
        width=row_march_width(line.spacing, len(ordered)),
        run=False,
    )


def place_moves(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    units: Sequence[int],
    *,
    squared: Collection[int] = (),
) -> list[MoveIntent]:
    """Walk each named unit to its exact slot, shared facing, line width."""
    if front.z is None:
        return []
    square = set(squared)
    present = _our_units(state, our_alliance)
    enemy = enemy_centroid(state, our_alliance)
    angle = line_facing(front.x_center, front.z, enemy)
    width = line_width(front.spacing)
    moves: list[MoveIntent] = []
    for index in units:
        if index in square:
            continue
        unit = present.get(index)
        if unit is None or not _still_in_the_row(unit):
            continue
        slot = front.slot_of(index)
        if slot is None:
            continue
        moves.append(
            MoveIntent(
                unit=index,
                x=slot[0],
                z=slot[1],
                run=False,
                angle=angle,
                width=width,
            )
        )
    return moves


def arrived(state: BattleState, our_alliance: int, front: LineFront, units: Sequence[int]) -> bool:
    """True when every living grouped unit is within 30 m of its slot."""
    present = _our_units(state, our_alliance)
    living = 0
    for index in units:
        unit = present.get(index)
        if unit is None or not _still_in_the_row(unit):
            continue
        slot = front.slot_of(index)
        if slot is None:
            return False
        living += 1
        if distance(unit.x, unit.z, slot[0], slot[1]) > MARCH_ARRIVE_M:
            return False
    return living > 0


def enemy_close(state: BattleState, our_alliance: int, units: Sequence[int]) -> bool:
    """True when living, non-routing enemy infantry or cavalry is within 180 m."""
    present = _our_units(state, our_alliance)
    grouped = [present[index] for index in units if index in present]
    if not grouped:
        return False
    for foe in state.units:
        if foe.alliance == our_alliance or foe.army != 1:
            continue
        if foe.gone or foe.men <= 0 or foe.routing:
            continue
        if foe.type not in (UnitType.inf, UnitType.cav):
            continue
        if any(distance(friend.x, friend.z, foe.x, foe.z) <= MARCH_ENEMY_M for friend in grouped):
            return True
    return False


def timed_out(started_s: float, now_s: float) -> bool:
    return now_s - started_s >= MARCH_TIMEOUT_S


def should_hand_off(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    march: LineMarch,
    now_s: float,
) -> bool:
    if not march.active():
        return False
    if arrived(state, our_alliance, front, march.units):
        return True
    if timed_out(march.started_s, now_s):
        return True
    return enemy_close(state, our_alliance, march.units)


def dropouts(
    state: BattleState,
    our_alliance: int,
    units: Sequence[int],
    *,
    squared: Collection[int] = (),
    ordered: Collection[int] = (),
) -> list[int]:
    """Grouped units that must leave the march this decision."""
    square = set(squared)
    busy = set(ordered)
    present = _our_units(state, our_alliance)
    dropped: list[int] = []
    for index in units:
        unit = present.get(index)
        if index in square or index in busy or unit is None or not _still_in_the_row(unit):
            dropped.append(index)
    return dropped


def far_row_units(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    moves: Sequence[MoveIntent],
    *,
    far_m: float,
) -> list[int]:
    """Slot-order ids of row units whose walk is longer than ``far_m``."""
    present = _our_units(state, our_alliance)
    wanted = {move.unit for move in moves}
    far: list[int] = []
    for index in front.slots:
        if index not in wanted:
            continue
        unit = present.get(index)
        slot = front.slot_of(index)
        if unit is None or slot is None:
            continue
        if distance(unit.x, unit.z, slot[0], slot[1]) > far_m:
            far.append(index)
    return far


def moving_row_units(front: LineFront, moves: Sequence[MoveIntent]) -> list[int]:
    """Slot-order ids of row units that still have a walk."""
    wanted = {move.unit for move in moves}
    return [index for index in front.slots if index in wanted]


def line_needs_march(far_units: Sequence[int]) -> bool:
    return len(far_units) >= GROUP_MOVE_MIN_UNITS


def row_moves_of(moves: Sequence[MoveIntent], front: LineFront) -> list[MoveIntent]:
    slots = set(front.slots)
    return [move for move in moves if move.unit in slots]


def line_from_front(front: LineFront) -> LineIntent | None:
    if front.z is None:
        return None
    return LineIntent(z=front.z, x_center=front.x_center, spacing=front.spacing)


def _our_units(state: BattleState, our_alliance: int) -> dict[int, Unit]:
    found: dict[int, Unit] = {}
    for unit in state.units:
        if unit.alliance != our_alliance or unit.army != 1:
            continue
        if unit.index in found:
            continue
        found[unit.index] = unit
    return found


def _still_in_the_row(unit: Unit) -> bool:
    if unit.type is not UnitType.inf:
        return False
    return not (unit.gone or unit.men <= 0 or unit.shattered or unit.routing)
