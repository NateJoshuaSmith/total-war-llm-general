"""Stand and fight: contact, combat, stop-short, and the enemy front."""

from __future__ import annotations

import math
from collections.abc import Collection, Sequence

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import GroupMoveIntent, LineIntent, MoveIntent, OrderIntent
from tw_general.services.line_march import row_march_width
from tw_general.services.line_order import (
    LineFront,
    enemy_centroid,
    group_slot_at,
    is_light_infantry,
    line_facing,
    line_width,
)
from tw_general.services.report import distance
from tw_general.services.unit_abilities import AbilityBook

CONTACT_M = 120.0
REFORM_CLEAR_M = 150.0
REFORM_WAIT_S = 20.0
REFORM_SLOT_M = 30.0
STOP_SHORT_M = 150.0
FIRST_LINE_MAX_M = 250.0
FRONT_CLOSE_M = 15.0
FRONT_WINDOW_S = 15.0
FRONT_HOLD_S = 15.0
FRONT_KEEP_S = 18.0
ENEMY_CLOSING_STOP_M = 200.0
LINE_HALT_MARK = "line-halt"
LINE_CLOSE_MARK = "line-close"
LINE_FIGHTING = "the line is fighting: it stands where it is"
ENEMY_CLOSING = "the enemy is closing: the line stands and fires"


def fighting_reason(unit: int) -> str:
    return f"unit {unit} is fighting: it stays where it is"


def threat_foes(state: BattleState, our_alliance: int) -> list[Unit]:
    """Living, non-routing enemy infantry and cavalry."""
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


def unit_in_combat(
    unit: Unit,
    foes: Sequence[Unit],
    *,
    metres: float = CONTACT_M,
) -> bool:
    """True when a living threat is within ``metres`` of this unit."""
    if not _living(unit):
        return False
    return any(distance(unit.x, unit.z, foe.x, foe.z) <= metres for foe in foes)


def line_row_units(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    abilities: AbilityBook | None = None,
    squared: Collection[int] = (),
) -> list[Unit]:
    """Living line units that are not in square and not detached."""
    if not front.has_template():
        return []
    square = set(squared)
    held = set(front.detached)
    present = _our_units(state, our_alliance)
    found: list[Unit] = []
    for index in front.slots:
        if index in square or index in held:
            continue
        unit = present.get(index)
        if unit is None or not _line_body(unit, abilities):
            continue
        found.append(unit)
    return found


def line_in_contact(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    abilities: AbilityBook | None = None,
    squared: Collection[int] = (),
    metres: float = CONTACT_M,
) -> bool:
    foes = threat_foes(state, our_alliance)
    return any(
        unit_in_combat(unit, foes, metres=metres)
        for unit in line_row_units(state, our_alliance, front, abilities=abilities, squared=squared)
    )


def split_line_contact(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    abilities: AbilityBook | None = None,
    squared: Collection[int] = (),
) -> tuple[list[Unit], list[Unit]]:
    """Fighting line units, then the line units that are free to move."""
    foes = threat_foes(state, our_alliance)
    fighting: list[Unit] = []
    free: list[Unit] = []
    for unit in line_row_units(state, our_alliance, front, abilities=abilities, squared=squared):
        if unit_in_combat(unit, foes):
            fighting.append(unit)
        else:
            free.append(unit)
    return fighting, free


def units_phrase(ids: Sequence[int]) -> str:
    """``2, 3, 4`` or ``5 to 9`` for a last-result note."""
    ordered = list(ids)
    if not ordered:
        return ""
    if len(ordered) >= 3 and ordered == list(range(ordered[0], ordered[-1] + 1)):
        return f"{ordered[0]} to {ordered[-1]}"
    return ", ".join(str(unit) for unit in ordered)


def contact_facing(front: LineFront, march_angle: float | None = None) -> float:
    """Keep the line's current shared facing while any unit is fighting."""
    if march_angle is not None:
        return march_angle
    return front.angle


def full_row_slots(
    centre: tuple[float, float],
    facing: float,
    spacing: float,
    count: int,
) -> list[tuple[float, float]]:
    """Full-row slots around ``centre``, in slot order."""
    width = row_march_width(spacing, count)
    return [
        group_slot_at(centre[0], centre[1], facing, width, count, index) for index in range(count)
    ]


def anchored_row_centre(
    fighting: Sequence[Unit],
    row: Sequence[Unit],
    facing: float,
    spacing: float,
) -> tuple[float, float] | None:
    """Centre that puts the fighting units' slots on where they stand."""
    if not fighting or not row:
        return None
    width = row_march_width(spacing, len(row))
    index_of = {unit.index: index for index, unit in enumerate(row)}
    offsets: list[tuple[float, float]] = []
    for unit in fighting:
        index = index_of.get(unit.index)
        if index is None:
            continue
        offsets.append(group_slot_at(0.0, 0.0, facing, width, len(row), index))
    if not offsets:
        return None
    mean_pos = row_centre(fighting)
    if mean_pos is None:
        return None
    mean_off = (
        sum(spot[0] for spot in offsets) / len(offsets),
        sum(spot[1] for spot in offsets) / len(offsets),
    )
    return (mean_pos[0] - mean_off[0], mean_pos[1] - mean_off[1])


def orders_to_row_slots(
    movers: Sequence[int],
    row: Sequence[int],
    centre: tuple[float, float],
    facing: float,
    spacing: float,
    *,
    run: bool = False,
) -> list[OrderIntent]:
    """Send each mover to its own slot in the full row."""
    if not movers or not row:
        return []
    slots = {
        unit: spot
        for unit, spot in zip(row, full_row_slots(centre, facing, spacing, len(row)), strict=True)
    }
    ordered = [unit for unit in row if unit in set(movers) and unit in slots]
    if not ordered:
        return []
    width = row_march_width(spacing, len(row))
    share = width / len(row)
    orders: list[OrderIntent] = []
    for run_ids in _consecutive_runs(ordered, list(row)):
        if len(run_ids) == 1:
            slot = slots[run_ids[0]]
            orders.append(
                MoveIntent(
                    unit=run_ids[0],
                    x=slot[0],
                    z=slot[1],
                    run=run,
                    angle=facing,
                    width=line_width(spacing),
                )
            )
            continue
        dests = [slots[unit] for unit in run_ids]
        orders.append(
            GroupMoveIntent(
                units=run_ids,
                x=sum(spot[0] for spot in dests) / len(dests),
                z=sum(spot[1] for spot in dests) / len(dests),
                angle=facing,
                width=share * len(run_ids),
                run=run,
            )
        )
    return orders


def free_reform_orders(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    *,
    abilities: AbilityBook | None = None,
    squared: Collection[int] = (),
    skip: Collection[int] = (),
    facing: float | None = None,
) -> list[OrderIntent]:
    """Walk free line units onto a row anchored on the fighting units' own slots."""
    fighting, free = split_line_contact(
        state, our_alliance, front, abilities=abilities, squared=squared
    )
    held = set(skip)
    free = [unit for unit in free if unit.index not in held]
    if not fighting or not free:
        return []
    row = line_row_units(state, our_alliance, front, abilities=abilities, squared=squared)
    angle = contact_facing(front, facing)
    centre = anchored_row_centre(fighting, row, angle, front.spacing)
    if centre is None:
        return []
    slots = {
        unit: spot
        for unit, spot in zip(
            [item.index for item in row],
            full_row_slots(centre, angle, front.spacing, len(row)),
            strict=True,
        )
    }
    movers = [unit for unit in free if distance(unit.x, unit.z, *slots[unit.index]) > REFORM_SLOT_M]
    if not movers:
        return []
    ids = [unit.index for unit in row if unit.index in {item.index for item in movers}]
    return orders_to_row_slots(ids, [unit.index for unit in row], centre, angle, front.spacing)


def along_facing(from_x: float, from_z: float, to_x: float, to_z: float, angle: float) -> float:
    """Metres from ``from`` to ``to`` along ``angle`` (0 = +z, clockwise)."""
    radians = math.radians(angle)
    return (to_x - from_x) * math.sin(radians) + (to_z - from_z) * math.cos(radians)


def nearest_enemy_infantry(
    state: BattleState,
    our_alliance: int,
    x: float,
    z: float,
) -> Unit | None:
    foes = _living_enemy_infantry(state, our_alliance)
    if not foes:
        return None
    return min(foes, key=lambda unit: (distance(x, z, unit.x, unit.z), unit.index))


def clamp_line_short(
    state: BattleState,
    our_alliance: int,
    line: LineIntent,
    *,
    angle: float | None = None,
    current: tuple[float, float] | None = None,
) -> tuple[LineIntent, str | None]:
    """Pull a line or advance spot back so it stops 150 m short of enemy infantry."""
    here = current if current is not None else _infantry_centre(state, our_alliance)
    if here is None:
        here = (line.x_center, line.z)
    facing = (
        line_facing(here[0], here[1], enemy_centroid(state, our_alliance))
        if angle is None
        else angle
    )
    enemy = _nearest_ahead_infantry(state, our_alliance, here[0], here[1], facing)
    if enemy is None:
        return line, None
    gap = along_facing(line.x_center, line.z, enemy.x, enemy.z, facing)
    if gap >= STOP_SHORT_M:
        return line, None
    back = STOP_SHORT_M - gap
    radians = math.radians(facing)
    pulled = LineIntent(
        z=line.z - back * math.cos(radians),
        x_center=line.x_center - back * math.sin(radians),
        spacing=line.spacing,
    )
    note = f"line stops at z {_num(pulled.z)}: enemy infantry 150 m beyond"
    return pulled, note


def clamp_first_line_ahead(
    state: BattleState,
    our_alliance: int,
    line: LineIntent,
    *,
    angle: float | None = None,
    current: tuple[float, float] | None = None,
) -> tuple[LineIntent, str | None]:
    """Keep the first line at most 250 m ahead of our current infantry centre."""
    here = current if current is not None else _infantry_centre(state, our_alliance)
    if here is None:
        here = (line.x_center, line.z)
    facing = (
        line_facing(here[0], here[1], enemy_centroid(state, our_alliance))
        if angle is None
        else angle
    )
    ahead = along_facing(here[0], here[1], line.x_center, line.z, facing)
    if ahead <= FIRST_LINE_MAX_M:
        return line, None
    back = ahead - FIRST_LINE_MAX_M
    radians = math.radians(facing)
    pulled = LineIntent(
        z=line.z - back * math.cos(radians),
        x_center=line.x_center - back * math.sin(radians),
        spacing=line.spacing,
    )
    note = f"line stops at z {_num(pulled.z)}: at most 250 m ahead"
    return pulled, note


def clamp_pose_short(
    state: BattleState,
    our_alliance: int,
    pose: tuple[float, float, float, float],
    *,
    spacing: float,
    current: tuple[float, float] | None = None,
) -> tuple[tuple[float, float, float, float], str | None]:
    x, z, angle, axis = pose
    line = LineIntent(z=z, x_center=x, spacing=spacing)
    pulled, note = clamp_line_short(state, our_alliance, line, angle=angle, current=current)
    return (pulled.x_center, pulled.z, angle, axis), note


def row_centre(units: Sequence[Unit]) -> tuple[float, float] | None:
    if not units:
        return None
    return (
        sum(unit.x for unit in units) / len(units),
        sum(unit.z for unit in units) / len(units),
    )


def our_front_point(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
) -> tuple[float, float]:
    if front.z is not None:
        return front.x_center, front.z
    ours = [
        unit
        for unit in _our_units(state, our_alliance).values()
        if unit.type is UnitType.inf and _living(unit)
    ]
    if not ours:
        return 0.0, 0.0
    return (
        sum(unit.x for unit in ours) / len(ours),
        sum(unit.z for unit in ours) / len(ours),
    )


def line_front_facing(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
) -> float:
    x, z = our_front_point(state, our_alliance, front)
    if front.has_template():
        return front.angle
    return line_facing(x, z, enemy_centroid(state, our_alliance))


def nearest_ahead_enemy_infantry(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
) -> Unit | None:
    """Nearest living enemy infantry ahead of our line along the facing."""
    x, z = our_front_point(state, our_alliance, front)
    return _nearest_ahead_infantry(
        state, our_alliance, x, z, line_front_facing(state, our_alliance, front)
    )


def enemy_front_gap(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
) -> tuple[Unit, float, float] | None:
    """Nearest-ahead living enemy infantry, its z, and metres ahead along our facing."""
    x, z = our_front_point(state, our_alliance, front)
    facing = line_front_facing(state, our_alliance, front)
    enemy = _nearest_ahead_infantry(state, our_alliance, x, z, facing)
    if enemy is None:
        enemy = nearest_enemy_infantry(state, our_alliance, x, z)
        if enemy is None:
            return None
    gap = along_facing(x, z, enemy.x, enemy.z, facing)
    return enemy, enemy.z, gap


def enemy_front_along(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    origin: tuple[float, float],
    facing: float,
) -> float | None:
    """Nearest-ahead enemy infantry position along ``facing`` from a fixed origin."""
    enemy = nearest_ahead_enemy_infantry(state, our_alliance, front)
    if enemy is None:
        seen = enemy_front_gap(state, our_alliance, front)
        if seen is None:
            return None
        enemy = seen[0]
    return along_facing(origin[0], origin[1], enemy.x, enemy.z, facing)


class ContactTrack:
    """Battle memory for contact, the 20 s re-form wait, halt, and closing."""

    def __init__(self) -> None:
        self.last_near_s: float | None = None
        self.had_contact = False
        self.halted = False
        self.closing_halted = False
        self.front_history: list[tuple[float, float]] = []
        self.front_origin: tuple[float, float] | None = None
        self.front_facing: float | None = None
        self.hold_since_s: float | None = None
        self.line_blocked = False

    def clear(self) -> None:
        self.last_near_s = None
        self.had_contact = False
        self.halted = False
        self.closing_halted = False
        self.front_history = []
        self.front_origin = None
        self.front_facing = None
        self.hold_since_s = None
        self.line_blocked = False

    def observe(
        self,
        state: BattleState,
        our_alliance: int,
        front: LineFront,
        *,
        abilities: AbilityBook | None = None,
        squared: Collection[int] = (),
        now_s: float = 0.0,
        game_s: float | None = None,
    ) -> None:
        in_contact = line_in_contact(
            state, our_alliance, front, abilities=abilities, squared=squared
        )
        if in_contact:
            self.had_contact = True
        if self.had_contact and line_in_contact(
            state,
            our_alliance,
            front,
            abilities=abilities,
            squared=squared,
            metres=REFORM_CLEAR_M,
        ):
            self.last_near_s = now_s
        if not in_contact:
            self.halted = False
        stamp = now_s if game_s is None else game_s
        self._record_front(state, our_alliance, front, stamp)
        self._note_hold(state, our_alliance, front, stamp)
        if not self.closing_within(state, our_alliance, front, stamp):
            self.closing_halted = False

    def reform_blocked(self, now_s: float) -> bool:
        if not self.had_contact or self.last_near_s is None:
            return False
        if now_s - self.last_near_s < REFORM_WAIT_S:
            return True
        self.had_contact = False
        return False

    def report_state(
        self,
        state: BattleState,
        our_alliance: int,
        front: LineFront,
        *,
        abilities: AbilityBook | None = None,
        squared: Collection[int] = (),
        now_s: float = 0.0,
    ) -> str | None:
        if not front.has_template():
            return None
        if line_in_contact(state, our_alliance, front, abilities=abilities, squared=squared):
            return "in contact"
        if self.reform_blocked(now_s):
            return "re-forming"
        return None

    def enemy_front_text(
        self,
        state: BattleState,
        our_alliance: int,
        front: LineFront,
        *,
        now_s: float = 0.0,
    ) -> str | None:
        seen = enemy_front_gap(state, our_alliance, front)
        if seen is None:
            return None
        _enemy, enemy_z, gap = seen
        pace = "closing" if self.enemy_is_closing(now_s) else "holding"
        ahead = max(gap, 0.0)
        return f"enemy front: z {_num(enemy_z)}, {_num(ahead)} m ahead, {pace}"

    def enemy_is_closing(self, now_s: float) -> bool:
        """True when the enemy front moved at least 15 m toward us in the last 15 s."""
        if len(self.front_history) < 2:
            return False
        current = self.front_history[-1]
        baseline = self._front_baseline(now_s)
        if baseline is None:
            return False
        return baseline[1] - current[1] >= FRONT_CLOSE_M

    def closing_within(
        self,
        state: BattleState,
        our_alliance: int,
        front: LineFront,
        now_s: float,
    ) -> bool:
        """True when a closing enemy front is within 200 m ahead."""
        if not self.enemy_is_closing(now_s):
            return False
        seen = enemy_front_gap(state, our_alliance, front)
        if seen is None:
            return False
        gap = seen[2]
        return 0.0 < gap <= ENEMY_CLOSING_STOP_M

    def line_orders_blocked(
        self,
        state: BattleState,
        our_alliance: int,
        front: LineFront,
        now_s: float,
    ) -> bool:
        """True while a close enemy is closing, or has held for less than 15 s."""
        if self.closing_within(state, our_alliance, front, now_s):
            return True
        if not self.line_blocked:
            return False
        if self.hold_since_s is None:
            return True
        return now_s - self.hold_since_s < FRONT_HOLD_S

    def _record_front(
        self,
        state: BattleState,
        our_alliance: int,
        front: LineFront,
        now_s: float,
    ) -> None:
        if self.front_origin is None:
            self.front_origin = our_front_point(state, our_alliance, front)
            self.front_facing = line_front_facing(state, our_alliance, front)
        origin = self.front_origin
        facing = (
            self.front_facing
            if self.front_facing is not None
            else line_front_facing(state, our_alliance, front)
        )
        along = enemy_front_along(state, our_alliance, front, origin, facing)
        if along is None:
            return
        if self.front_history and self.front_history[-1][0] == now_s:
            self.front_history[-1] = (now_s, along)
        else:
            self.front_history.append((now_s, along))
        self.front_history = [
            item for item in self.front_history if now_s - item[0] <= FRONT_KEEP_S
        ]

    def _front_baseline(self, now_s: float) -> tuple[float, float] | None:
        older = [item for item in self.front_history if now_s - item[0] >= FRONT_WINDOW_S - 0.05]
        if not older:
            return None
        return older[-1]

    def _note_hold(
        self,
        state: BattleState,
        our_alliance: int,
        front: LineFront,
        now_s: float,
    ) -> None:
        if self.closing_within(state, our_alliance, front, now_s):
            self.line_blocked = True
            self.hold_since_s = None
            return
        if not self.line_blocked:
            return
        if self.enemy_is_closing(now_s):
            self.hold_since_s = None
            return
        if self.hold_since_s is None:
            self.hold_since_s = now_s
            return
        if now_s - self.hold_since_s >= FRONT_HOLD_S:
            self.line_blocked = False
            self.hold_since_s = None


def _living_enemy_infantry(state: BattleState, our_alliance: int) -> list[Unit]:
    found: list[Unit] = []
    seen: set[tuple[int, int]] = set()
    for unit in state.units:
        if unit.alliance == our_alliance or unit.army != 1:
            continue
        key = (unit.alliance, unit.index)
        if key in seen or unit.type is not UnitType.inf or not _living(unit):
            continue
        seen.add(key)
        found.append(unit)
    return found


def _nearest_ahead_infantry(
    state: BattleState,
    our_alliance: int,
    x: float,
    z: float,
    facing: float,
) -> Unit | None:
    """Nearest living enemy infantry ahead of ``(x, z)`` along ``facing``."""
    ahead = [
        unit
        for unit in _living_enemy_infantry(state, our_alliance)
        if along_facing(x, z, unit.x, unit.z, facing) > 0.0
    ]
    if not ahead:
        return None
    return min(
        ahead,
        key=lambda unit: (along_facing(x, z, unit.x, unit.z, facing), unit.index),
    )


def _infantry_centre(state: BattleState, our_alliance: int) -> tuple[float, float] | None:
    ours = [
        unit
        for unit in _our_units(state, our_alliance).values()
        if unit.type is UnitType.inf and _living(unit)
    ]
    return row_centre(ours)


def _living(unit: Unit) -> bool:
    return not unit.gone and unit.men > 0


def _line_body(unit: Unit, abilities: AbilityBook | None) -> bool:
    if unit.type is not UnitType.inf:
        return False
    if not _living(unit) or unit.shattered or unit.routing:
        return False
    return not is_light_infantry(unit, abilities)


def _our_units(state: BattleState, our_alliance: int) -> dict[int, Unit]:
    found: dict[int, Unit] = {}
    for unit in state.units:
        if unit.alliance != our_alliance or unit.army != 1:
            continue
        if unit.index in found:
            continue
        found[unit.index] = unit
    return found


def _consecutive_runs(ids: Sequence[int], row: Sequence[int]) -> list[list[int]]:
    """Split movers into runs that sit next to each other in the full row."""
    place = {unit: index for index, unit in enumerate(row)}
    runs: list[list[int]] = []
    current: list[int] = []
    last: int | None = None
    for unit in ids:
        index = place[unit]
        if last is None or index == last + 1:
            current.append(unit)
        else:
            runs.append(current)
            current = [unit]
        last = index
    if current:
        runs.append(current)
    return runs


def _num(value: float) -> str:
    whole = int(round(value))
    if abs(value - whole) < 0.05:
        return str(whole)
    return f"{value:.0f}"
