"""March the infantry row as one group and keep it held together."""

from collections.abc import Collection, Sequence

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import GroupMoveIntent, LineIntent, MoveIntent
from tw_general.services.line_order import LineFront, group_slot_at, line_width
from tw_general.services.report import distance

LINE_MARCH_MARK = "line-march"
MARCH_ARRIVE_M = 30.0
MARCH_LONG_M = 60.0
GROUP_MOVE_MAX_UNITS = 8
GROUP_MOVE_MAX_WIDTH_M = 400.0
GROUP_MOVE_MIN_UNITS = 2


def row_march_width(spacing: float, count: int) -> float:
    """Group width for a marching row: n times the unit front, at most 400 m."""
    if count <= 0:
        return GROUP_MOVE_MAX_WIDTH_M
    return min(line_width(spacing) * count, GROUP_MOVE_MAX_WIDTH_M)


class LineMarch:
    """One held group of the row."""

    def __init__(self) -> None:
        self.units: list[int] = []
        self.started_s: float = 0.0
        self.x_center: float = 0.0
        self.z: float = 0.0
        self.spacing: float = 0.0
        self.angle: float = 0.0
        self.left: set[int] = set()

    def clear(self) -> None:
        self.units = []
        self.started_s = 0.0
        self.x_center = 0.0
        self.z = 0.0
        self.spacing = 0.0
        self.angle = 0.0
        self.left = set()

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
        self.left -= set(units)

    def drop(self, units: Sequence[int]) -> None:
        gone = set(units) & set(self.units)
        self.units = [unit for unit in self.units if unit not in gone]
        self.left.update(gone)

    def report(self, formed: bool) -> str | None:
        """``marching`` until the row is in place, then ``formed``."""
        if not self.active():
            return None
        return "formed" if formed else "marching"


def group_march(
    units: Sequence[int],
    line: LineIntent,
    angle: float,
    *,
    run: bool = False,
) -> GroupMoveIntent | None:
    """One group move for 2 to 8 row units, or nothing when a group cannot form."""
    ordered = list(units)
    if not GROUP_MOVE_MIN_UNITS <= len(ordered) <= GROUP_MOVE_MAX_UNITS:
        return None
    return GroupMoveIntent(
        units=ordered,
        x=line.x_center,
        z=line.z,
        angle=angle,
        width=row_march_width(line.spacing, len(ordered)),
        run=run,
    )


def arrived(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    units: Sequence[int],
    *,
    facing: float | None = None,
) -> bool:
    """True when every living grouped unit is within 30 m of its turned slot."""
    if front.z is None:
        return False
    present = _our_units(state, our_alliance)
    ordered = list(units)
    width = row_march_width(front.spacing, len(ordered))
    angle = front.angle if facing is None else facing
    living = 0
    for slot_index, index in enumerate(ordered):
        unit = present.get(index)
        if unit is None or not _still_in_the_row(unit):
            continue
        if index not in front.slots:
            return False
        slot = group_slot_at(
            front.x_center,
            front.z,
            angle,
            width,
            len(ordered),
            slot_index,
        )
        living += 1
        if distance(unit.x, unit.z, slot[0], slot[1]) > MARCH_ARRIVE_M:
            return False
    return living > 0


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


def eligible_row_units(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    squared: Collection[int] = (),
    skip: Collection[int] = (),
) -> list[int]:
    """Slot-order ids of living row units that can stay in the group."""
    square = set(squared)
    held = set(skip) | set(front.detached)
    present = _our_units(state, our_alliance)
    found: list[int] = []
    for index in front.slots:
        if index in square or index in held:
            continue
        unit = present.get(index)
        if unit is None or not _still_in_the_row(unit):
            continue
        found.append(index)
    return found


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
