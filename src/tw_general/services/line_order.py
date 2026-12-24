"""Turn one line order into a walk for each infantry unit in the row."""

import math
from collections.abc import Collection

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import (
    LINE_SPACING_DEFAULT,
    AbilityIntent,
    LineIntent,
    MoveIntent,
    ToggleIntent,
)
from tw_general.models.order import AbilityName
from tw_general.services.unit_abilities import AbilityBook

LINE_MARK = "line"
LINE_WIDTH_M = 90.0
LINE_WIDTH_MIN_M = 30.0
LINE_GAP_M = 12.0
LINE_SLOT_M = 15.0
LIGHT_PREFIX = "Inf_Light_"
SKIRMISH_AHEAD_M = 8.0
SKIRMISH_WIDTH_M = 80.0
LIGHT_MODE: AbilityName = "light_infantry_behaviour"
GAP_HOLD_DECISIONS = 2


def line_width(spacing: float) -> float:
    """Formation width for a row move: spacing minus the gap, 30 to 90 m."""
    return max(LINE_WIDTH_MIN_M, min(spacing - LINE_GAP_M, LINE_WIDTH_M))


class LineFront:
    """Last line the general formed, its fixed row template, and fallen-back skirmishers."""

    def __init__(self) -> None:
        self.z: float | None = None
        self.x_center: float = 0.0
        self.spacing: float = LINE_SPACING_DEFAULT
        self.slots: list[int] = []
        self.withdrawn: set[int] = set()
        self._gaps: dict[int, int] = {}
        self.angle: float = 0.0
        self.axis: float = 90.0
        self.detached: set[int] = set()
        self.attack_target: int | None = None
        self.attack_x: float | None = None
        self.attack_z: float | None = None

    def clear(self) -> None:
        self.z = None
        self.x_center = 0.0
        self.spacing = LINE_SPACING_DEFAULT
        self.slots = []
        self.withdrawn = set()
        self._gaps = {}
        self.angle = 0.0
        self.axis = 90.0
        self.detached = set()
        self.clear_attack()

    def form(
        self,
        z: float,
        x_center: float,
        spacing: float = LINE_SPACING_DEFAULT,
        slots: list[int] | None = None,
    ) -> None:
        self.z = z
        self.x_center = x_center
        self.spacing = spacing
        self.slots = [] if slots is None else list(slots)
        self.withdrawn = set()
        self._gaps = {}
        self.angle = 0.0
        self.axis = 90.0
        self.detached = set()
        self.clear_attack()

    def clear_attack(self) -> None:
        self.attack_target = None
        self.attack_x = None
        self.attack_z = None

    def set_pose(self, x_center: float, z: float, angle: float, axis: float) -> None:
        self.x_center = x_center
        self.z = z
        self.angle = angle
        self.axis = axis

    def in_line(self, unit: int) -> bool:
        return unit in self.slots and unit not in self.detached

    def remember_line(
        self,
        state: BattleState,
        our_alliance: int,
        line: LineIntent,
        abilities: AbilityBook | None = None,
    ) -> None:
        """Store the row from this accepted line order. A later line replaces it."""
        row = [
            unit
            for unit in _line_units(state, our_alliance)
            if not is_light_infantry(unit, abilities)
        ]
        ordered = slot_units(row)
        self.form(line.z, line.x_center, line.spacing, [unit.index for unit in ordered])
        enemy = _enemy_centroid(state, our_alliance)
        self.angle = line_facing(line.x_center, line.z, enemy)
        self.axis = 90.0

    def has_template(self) -> bool:
        return self.z is not None and bool(self.slots)

    def slot_of(self, unit: int) -> tuple[float, float] | None:
        """Fixed slot for this unit, or None when it is not on the template."""
        if self.z is None or unit not in self.slots:
            return None
        index = self.slots.index(unit)
        return row_slot_at(self.x_center, self.z, self.spacing, len(self.slots), index, self.axis)

    def slot_xs(self) -> list[float]:
        """Left-to-right x of each row slot, or the line centre when the row is empty."""
        if not self.slots or self.z is None:
            return [self.x_center]
        return [
            row_slot_at(self.x_center, self.z, self.spacing, len(self.slots), index, self.axis)[0]
            for index in range(len(self.slots))
        ]

    def upkeep(
        self,
        state: BattleState,
        our_alliance: int,
        squared: Collection[int] = (),
    ) -> None:
        """Keep a gap for 2 decisions, then re-space the units still in the row."""
        if not self.slots or self.z is None:
            return
        square = set(squared)
        present = {
            unit.index: unit
            for unit in state.units
            if unit.alliance == our_alliance and unit.army == 1
        }
        drop: list[int] = []
        for index in self.slots:
            unit = present.get(index)
            gone = _left_the_row(unit)
            absent = gone or index in square
            if absent:
                self._gaps[index] = self._gaps.get(index, 0) + 1
            else:
                self._gaps.pop(index, None)
            if gone and self._gaps.get(index, 0) > GAP_HOLD_DECISIONS:
                drop.append(index)
        if not drop:
            return
        dropped = set(drop)
        self.slots = [index for index in self.slots if index not in dropped]
        for index in drop:
            self._gaps.pop(index, None)


def line_moves(
    state: BattleState,
    our_alliance: int,
    line: LineIntent,
    abilities: AbilityBook | None = None,
    squared: Collection[int] | None = None,
    skip: Collection[int] | None = None,
) -> list[MoveIntent]:
    """Walk each living infantry unit to its slot on the row.

    Cavalry and guns stay out. Routing, shattered, dead and gone units are
    skipped. Light infantry leave the row and skirmish ahead of it. The
    row is filled in current left-to-right order by x. Ties keep the lower
    unit index first. A unit already in square, or already within 15 m of
    its slot, is left where it is. Units in ``skip`` keep their current job
    and are not walked back to a slot.
    """
    units = _line_units(state, our_alliance)
    if not units:
        return []
    lights = [unit for unit in units if is_light_infantry(unit, abilities)]
    light_ids = {unit.index for unit in lights}
    row = [unit for unit in units if unit.index not in light_ids]
    enemy = _enemy_centroid(state, our_alliance)
    square = set() if squared is None else set(squared)
    held = set() if skip is None else set(skip)
    square.update(held)
    moves = _row_moves(row, line, enemy, square)
    slot_xs = row_slot_xs(line.x_center, line.spacing, len(slot_units(row)))
    moves.extend(_skirmish_moves(lights, line, enemy, square, slot_xs))
    return moves


def skirmish_on_orders(
    state: BattleState,
    our_alliance: int,
    abilities: AbilityBook | None = None,
    skip: Collection[int] | None = None,
) -> list[ToggleIntent]:
    """Turn skirmish on for each light infantry unit the line is placing."""
    named = set() if skip is None else set(skip)
    return [
        ToggleIntent(action="skirmish", unit=unit.index, on=True)
        for unit in skirmishers(state, our_alliance, abilities)
        if unit.index not in named
    ]


def light_mode_orders(
    state: BattleState,
    our_alliance: int,
    abilities: AbilityBook | None = None,
    skip: Collection[int] | None = None,
) -> list[AbilityIntent]:
    """Turn Light Infantry Mode on for each living light infantry unit."""
    named = set() if skip is None else set(skip)
    return [
        AbilityIntent(unit=unit.index, name=LIGHT_MODE)
        for unit in skirmishers(state, our_alliance, abilities)
        if unit.index not in named
    ]


def skirmishers(
    state: BattleState,
    our_alliance: int,
    abilities: AbilityBook | None = None,
) -> list[Unit]:
    """Living light infantry that the line keeps out of the row."""
    return [unit for unit in _line_units(state, our_alliance) if is_light_infantry(unit, abilities)]


def is_light_infantry(unit: Unit, abilities: AbilityBook | None) -> bool:
    """True when the battle file names this unit as light infantry."""
    if abilities is None or unit.type is not UnitType.inf:
        return False
    name = abilities.type_name(unit.index)
    return name is not None and name.startswith(LIGHT_PREFIX)


def slot_units(units: list[Unit]) -> list[Unit]:
    """Left-to-right slot order for one line: current x, then unit index."""
    return sorted(units, key=lambda unit: (unit.x, unit.index))


def line_problem(line: LineIntent, max_coord: float) -> str | None:
    """Plain reason when the row itself sits off the map."""
    if abs(line.z) > max_coord:
        return f"z {_num(line.z)} is more than {_num(max_coord)} m from the map centre"
    if abs(line.x_center) > max_coord:
        return (
            f"x_center {_num(line.x_center)} is more than {_num(max_coord)} m from the map centre"
        )
    return None


def ahead_sign(line_z: float, enemy: tuple[float, float] | None) -> float:
    """+1 when the enemy is on the +z side of the line, else -1."""
    if enemy is None or enemy[1] >= line_z:
        return 1.0
    return -1.0


def enemy_centroid(state: BattleState, our_alliance: int) -> tuple[float, float] | None:
    return _enemy_centroid(state, our_alliance)


def facing_enemy(x: float, z: float, enemy: tuple[float, float] | None) -> float:
    return _facing(x, z, enemy)


def row_slot_xs(x_center: float, spacing: float, count: int) -> list[float]:
    """Left-to-right x of each slot on a row of ``count`` units.

    The step is the unit front, ``line_width(spacing)``, so the slots match
    the share centres a grouped row uses in the game.
    """
    if count <= 0:
        return []
    step = line_width(spacing)
    return [x_center + (index - (count - 1) / 2) * step for index in range(count)]


def row_slot_at(
    x_center: float,
    z: float,
    spacing: float,
    count: int,
    index: int,
    axis: float = 90.0,
) -> tuple[float, float]:
    """Slot ``index`` on a row whose left-to-right axis is a bearing."""
    if count <= 0:
        return (x_center, z)
    step = line_width(spacing)
    offset = (index - (count - 1) / 2) * step
    turned = axis % 360.0
    if abs(turned - 90.0) < 1e-9:
        return (x_center + offset, z)
    if abs(turned - 270.0) < 1e-9:
        return (x_center - offset, z)
    if abs(turned) < 1e-9:
        return (x_center, z + offset)
    if abs(turned - 180.0) < 1e-9:
        return (x_center, z - offset)
    radians = math.radians(axis)
    return (x_center + offset * math.sin(radians), z + offset * math.cos(radians))


def line_axis_for_facing(facing: float) -> float:
    """Left-to-right axis for a group facing ``facing``.

    Slot 0 stays on the left of a north-facing line, and on map-left when the
    line faces south, matching ``goto_location_angle_width`` in Napoleon.
    """
    turned = facing % 360.0
    if 90.0 < turned < 270.0:
        return (turned - 90.0) % 360.0
    return (turned + 90.0) % 360.0


def group_slot_at(
    x_center: float,
    z: float,
    facing: float,
    width: float,
    count: int,
    index: int,
) -> tuple[float, float]:
    """Centre of share ``index`` on a group line facing ``facing``."""
    if count <= 0:
        return (x_center, z)
    share = width / count
    offset = (index - (count - 1) / 2) * share
    axis = line_axis_for_facing(facing)
    radians = math.radians(axis)
    return (x_center + offset * math.sin(radians), z + offset * math.cos(radians))


def skirmish_gap_x(
    slot_xs: list[float],
    spacing: float,
    skirmisher_x: float,
    taken: Collection[float] = (),
) -> float:
    """X of a skirmish or withdraw point: a free gap, or beside a lone row unit.

    The gap is midway between two neighbouring slot centres, nearest the
    skirmisher. A tie keeps the left gap. With one row unit, the point is
    half a spacing beside it on the skirmisher's side. Spots already in
    ``taken`` are skipped. When every gap is taken, the point sits half a
    spacing outside an end slot.
    """
    busy = set(taken)
    xs = slot_xs if slot_xs else [0.0]
    if len(xs) == 1:
        side = -1.0 if skirmisher_x < xs[0] else 1.0
        preferred = xs[0] + side * (spacing / 2.0)
        if preferred not in busy:
            return preferred
        other = xs[0] - side * (spacing / 2.0)
        if other not in busy:
            return other
        return _outer_skirmish_x(xs, spacing, skirmisher_x, busy)
    gaps = [(xs[index] + xs[index + 1]) / 2.0 for index in range(len(xs) - 1)]
    free = [gap for gap in gaps if gap not in busy]
    if free:
        return min(free, key=lambda gap: (abs(gap - skirmisher_x), gap))
    return _outer_skirmish_x(xs, spacing, skirmisher_x, busy)


def assign_skirmish_xs(
    units: list[Unit],
    slot_xs: list[float],
    spacing: float,
    x_center: float,
) -> dict[int, float]:
    """Give each skirmisher a gap x, nearest first, without sharing a spot."""
    xs = slot_xs if slot_xs else [x_center]
    ordered = sorted(units, key=lambda unit: (unit.x, unit.index))
    taken: set[float] = set()
    assigned: dict[int, float] = {}
    for unit in ordered:
        spot = skirmish_gap_x(xs, spacing, unit.x, taken)
        assigned[unit.index] = spot
        taken.add(spot)
    return assigned


def line_facing(x_center: float, z: float, enemy: tuple[float, float] | None) -> float:
    """Shared row facing: from the line centre to the enemy, or straight ahead.

    When no enemy is known, face the enemy's side of the map: south when the
    line sits on +z, north otherwise.
    """
    if enemy is None:
        return 180.0 if z > 0.0 else 0.0
    return _facing(x_center, z, enemy)


def _row_moves(
    units: list[Unit],
    line: LineIntent,
    enemy: tuple[float, float] | None,
    square: set[int],
) -> list[MoveIntent]:
    if not units:
        return []
    ordered = slot_units(units)
    moves: list[MoveIntent] = []
    count = len(ordered)
    angle = line_facing(line.x_center, line.z, enemy)
    for index, unit in enumerate(ordered):
        x = line.x_center + (index - (count - 1) / 2) * line_width(line.spacing)
        if unit.index in square:
            continue
        if math.hypot(unit.x - x, unit.z - line.z) <= LINE_SLOT_M:
            continue
        moves.append(
            MoveIntent(
                unit=unit.index,
                x=x,
                z=line.z,
                run=False,
                angle=angle,
                width=line_width(line.spacing),
            )
        )
    return moves


def _skirmish_moves(
    units: list[Unit],
    line: LineIntent,
    enemy: tuple[float, float] | None,
    square: set[int],
    slot_xs: list[float],
) -> list[MoveIntent]:
    if not units:
        return []
    z = line.z + SKIRMISH_AHEAD_M * ahead_sign(line.z, enemy)
    spots = assign_skirmish_xs(units, slot_xs, line.spacing, line.x_center)
    moves: list[MoveIntent] = []
    for unit in sorted(units, key=lambda item: (item.x, item.index)):
        if unit.index in square:
            continue
        x = spots[unit.index]
        if math.hypot(unit.x - x, unit.z - z) <= LINE_SLOT_M:
            continue
        moves.append(
            MoveIntent(
                unit=unit.index,
                x=x,
                z=z,
                run=False,
                angle=_facing(x, z, enemy),
                width=SKIRMISH_WIDTH_M,
            )
        )
    return moves


def _outer_skirmish_x(
    slot_xs: list[float],
    spacing: float,
    skirmisher_x: float,
    taken: set[float],
) -> float:
    """Half a spacing outside an end slot, stepping further out when needed."""
    half = spacing / 2.0
    step = 1
    while True:
        left = slot_xs[0] - step * half
        right = slot_xs[-1] + step * half
        free = [spot for spot in (left, right) if spot not in taken]
        if free:
            return min(free, key=lambda spot: (abs(spot - skirmisher_x), spot))
        step += 1


def _line_units(state: BattleState, our_alliance: int) -> list[Unit]:
    found: dict[int, Unit] = {}
    for unit in state.units:
        if unit.alliance != our_alliance or unit.army != 1:
            continue
        if unit.index in found:
            continue
        if not _controllable(unit):
            continue
        found[unit.index] = unit
    return list(found.values())


def _controllable(unit: Unit) -> bool:
    if unit.type is not UnitType.inf:
        return False
    if unit.gone or unit.men <= 0 or unit.shattered or unit.routing:
        return False
    return True


def _left_the_row(unit: Unit | None) -> bool:
    if unit is None:
        return True
    return bool(unit.gone or unit.men <= 0 or unit.shattered or unit.routing)


def _enemy_centroid(state: BattleState, our_alliance: int) -> tuple[float, float] | None:
    enemies = [
        unit
        for unit in state.units
        if unit.alliance != our_alliance and unit.army == 1 and unit.men > 0 and not unit.gone
    ]
    if not enemies:
        return None
    return (
        sum(unit.x for unit in enemies) / len(enemies),
        sum(unit.z for unit in enemies) / len(enemies),
    )


def _facing(x: float, z: float, enemy: tuple[float, float] | None) -> float:
    if enemy is None:
        return 0.0
    dx = enemy[0] - x
    dz = enemy[1] - z
    if dx == 0.0 and dz == 0.0:
        return 0.0
    degrees = math.degrees(math.atan2(dx, dz))
    if degrees < 0.0:
        degrees += 360.0
    return degrees


def _num(value: float) -> str:
    whole = int(value)
    if value == whole:
        return str(whole)
    return f"{value:g}"
