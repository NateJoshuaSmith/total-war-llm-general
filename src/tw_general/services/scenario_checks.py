import math

from tw_general.models.battle_state import BattleState, ReflexKind, Unit
from tw_general.models.scenario import (
    ArrivedTogetherCheck,
    Check,
    CloserCheck,
    CountCheck,
    FacingCheck,
    LineOrderCheck,
    LineSlotsCheck,
    MinGapCheck,
    MovedCheck,
    PaceCheck,
    ReflexCheck,
    parse_unit_id,
)


def find_unit(state: BattleState, unit_id: str) -> Unit | None:
    alliance, army, index = parse_unit_id(unit_id)
    for unit in state.units:
        if (unit.alliance, unit.army, unit.index) == (alliance, army, index):
            return unit
    return None


def evaluate(check: Check, now: BattleState, before: BattleState) -> tuple[bool, str]:
    """(passed, what was seen). Pure: the same states always give the same answer."""
    unit_now = find_unit(now, check.unit)
    unit_then = find_unit(before, check.unit)
    if unit_now is None or unit_then is None:
        return False, f"{check.unit} not in the state file"

    if isinstance(check, MovedCheck):
        moved = math.hypot(unit_now.x - unit_then.x, unit_now.z - unit_then.z)
        ok = (check.min_m is None or moved >= check.min_m) and (
            check.max_m is None or moved <= check.max_m
        )
        return ok, f"{check.unit} moved {moved:.1f} m since {check.since}"

    if isinstance(check, CloserCheck):
        other_now = find_unit(now, check.to)
        other_then = find_unit(before, check.to)
        if other_now is None or other_then is None:
            return False, f"{check.to} not in the state file"
        then = math.hypot(unit_then.x - other_then.x, unit_then.z - other_then.z)
        gap = math.hypot(unit_now.x - other_now.x, unit_now.z - other_now.z)
        closed = then - gap
        return closed >= check.min_m, (
            f"{check.unit} to {check.to}: {then:.0f} m -> {gap:.0f} m (closed {closed:.0f} m)"
        )

    if isinstance(check, FacingCheck):
        if unit_now.bearing is None:
            return False, f"{check.unit} has no bearing"
        off = abs((unit_now.bearing - check.degrees + 180.0) % 360.0 - 180.0)
        return off <= check.tolerance, (
            f"{check.unit} faces {unit_now.bearing:.0f} deg, wanted {check.degrees:.0f} "
            f"(off by {off:.0f}, tolerance {check.tolerance:.0f})"
        )

    assert isinstance(check, CountCheck)
    if check.check == "ammo":
        return _ammo_per_man(check, unit_now, unit_then)
    field = "men"
    value_now = getattr(unit_now, field)
    value_then = getattr(unit_then, field)
    if value_now is None or value_then is None:
        return False, f"{check.unit} has no {field} value"
    ok = value_now < value_then if check.expect == "dropped" else value_now == value_then
    return ok, f"{check.unit} {field} {value_then} -> {value_now}"


def line_right(angle: float) -> tuple[float, float]:
    """Unit vector to the right of `angle`. 0 faces +z, clockwise, as bearing."""
    radians = math.radians(angle)
    return math.cos(radians), -math.sin(radians)


def units_left_to_right(state: BattleState, unit_ids: list[str], angle: float) -> list[str] | str:
    """Unit ids sorted left to right across a line facing `angle`, or a reason."""
    right_x, right_z = line_right(angle)
    ranked: list[tuple[float, int, str]] = []
    for unit_id in unit_ids:
        unit = find_unit(state, unit_id)
        if unit is None:
            return f"{unit_id} not in the state file"
        ranked.append((unit.x * right_x + unit.z * right_z, unit.index, unit_id))
    ranked.sort()
    return [unit_id for _proj, _index, unit_id in ranked]


def expected_slots(
    ordered_ids: list[str], x: float, z: float, angle: float, width: float
) -> list[tuple[str, float, float]]:
    """Slots along the line. Slot i sits at the centre of its share of the width."""
    count = len(ordered_ids)
    share = 0.0 if count == 0 else width / count
    right_x, right_z = line_right(angle)
    slots: list[tuple[str, float, float]] = []
    for index, unit_id in enumerate(ordered_ids):
        offset = (index - (count - 1) / 2) * share
        slots.append((unit_id, x + offset * right_x, z + offset * right_z))
    return slots


def evaluate_line_slots(
    check: LineSlotsCheck, now: BattleState, before: BattleState
) -> tuple[bool, str]:
    for unit_id in check.units:
        if find_unit(before, unit_id) is None:
            return False, f"{unit_id} not in the state file"
    misses: list[str] = []
    for unit_id, slot_x, slot_z in expected_slots(
        check.units, check.x, check.z, check.angle, check.width
    ):
        unit = find_unit(now, unit_id)
        if unit is None:
            return False, f"{unit_id} not in the state file"
        gap = math.hypot(unit.x - slot_x, unit.z - slot_z)
        if gap > check.max_m:
            misses.append(f"{unit_id} is {gap:.1f} m from ({slot_x:.1f}, {slot_z:.1f})")
    if misses:
        return False, "; ".join(misses)
    return True, f"each unit within {check.max_m:g} m of its slot"


def _line_axis(points: list[tuple[float, float]]) -> tuple[float, float]:
    """Unit vector along the line: the direction of the farthest pair of centres."""
    best = 0.0
    axis_x, axis_z = 1.0, 0.0
    for index, (x1, z1) in enumerate(points):
        for x2, z2 in points[index + 1 :]:
            dx, dz = x2 - x1, z2 - z1
            dist2 = dx * dx + dz * dz
            if dist2 > best:
                best = dist2
                axis_x, axis_z = dx, dz
    length = math.hypot(axis_x, axis_z)
    if length == 0:
        return 1.0, 0.0
    return axis_x / length, axis_z / length


def neighbour_gaps(state: BattleState, unit_ids: list[str]) -> list[tuple[str, str, float]] | str:
    """Consecutive centre gaps after sorting the units along the line they form."""
    placed: list[tuple[str, float, float]] = []
    for unit_id in unit_ids:
        unit = find_unit(state, unit_id)
        if unit is None:
            return f"{unit_id} not in the state file"
        placed.append((unit_id, unit.x, unit.z))
    axis_x, axis_z = _line_axis([(x, z) for _unit_id, x, z in placed])
    placed.sort(key=lambda item: (item[1] * axis_x + item[2] * axis_z, item[0]))
    gaps: list[tuple[str, str, float]] = []
    for left, right in zip(placed, placed[1:], strict=False):
        gap = math.hypot(right[1] - left[1], right[2] - left[2])
        gaps.append((left[0], right[0], gap))
    return gaps


def evaluate_min_gap(check: MinGapCheck, now: BattleState, before: BattleState) -> tuple[bool, str]:
    """True when every neighbouring pair is at least min_m apart. Detail has the smallest gap."""
    for unit_id in check.units:
        if find_unit(before, unit_id) is None:
            return False, f"{unit_id} not in the state file"
    gaps = neighbour_gaps(now, check.units)
    if isinstance(gaps, str):
        return False, gaps
    left, right, smallest = min(gaps, key=lambda item: item[2])
    detail = f"smallest gap {smallest:.1f} m between {left} and {right} (min {check.min_m:g} m)"
    if smallest < check.min_m:
        return False, detail
    return True, detail


def evaluate_line_order(
    check: LineOrderCheck, now: BattleState, before: BattleState
) -> tuple[bool, str]:
    before_order = units_left_to_right(before, check.units, check.angle)
    now_order = units_left_to_right(now, check.units, check.angle)
    if isinstance(before_order, str):
        return False, before_order
    if isinstance(now_order, str):
        return False, now_order
    if now_order != before_order and now_order != check.units:
        return False, f"order {now_order} (was {before_order})"
    return True, f"left-to-right order {now_order}"


def slot_gaps(
    check: LineSlotsCheck | ArrivedTogetherCheck, now: BattleState, before: BattleState
) -> dict[str, float] | str:
    for unit_id in check.units:
        if find_unit(before, unit_id) is None:
            return f"{unit_id} not in the state file"
    gaps: dict[str, float] = {}
    for unit_id, slot_x, slot_z in expected_slots(
        check.units, check.x, check.z, check.angle, check.width
    ):
        unit = find_unit(now, unit_id)
        if unit is None:
            return f"{unit_id} not in the state file"
        gaps[unit_id] = math.hypot(unit.x - slot_x, unit.z - slot_z)
    return gaps


def evaluate_reflex(check: ReflexCheck, state: BattleState) -> tuple[bool, str]:
    """True when this tick's state file recorded that reflex for one of our units."""
    alliance, army, index = parse_unit_id(check.unit)
    if (alliance, army) != (2, 1):
        return False, f"{check.unit} is not one of our units"
    wanted = ReflexKind(check.action)
    if any(item.unit == index and item.action is wanted for item in state.reflexes):
        verb = "formed square" if wanted is ReflexKind.square else "left square"
        return True, f"unit {index} {verb} (reflex)"
    return False, f"unit {index} has no {check.action} reflex this tick"


# A standing unit's horsemen shuffle a few metres. At most this far over the
# whole interval counts as stopped when a pace check is only recording.
_STOPPED_M = 3.0

MarkBook = dict[str, tuple[BattleState, float]]


def _interval(
    unit_id: str, marks: MarkBook, start: str, end: str
) -> tuple[float, float, float] | str:
    """(metres, real seconds, metres per second), or a reason the interval can't be read."""
    earlier = marks.get(start)
    later = marks.get(end)
    if earlier is None:
        return f"no mark named {start!r}"
    if later is None:
        return f"no mark named {end!r}"
    state_then, time_then = earlier
    state_now, time_now = later
    unit_then = find_unit(state_then, unit_id)
    unit_now = find_unit(state_now, unit_id)
    if unit_then is None or unit_now is None:
        return f"{unit_id} not in the state file"
    elapsed = time_now - time_then
    if elapsed <= 0:
        return f"no time between {start!r} and {end!r}"
    metres = math.hypot(unit_now.x - unit_then.x, unit_now.z - unit_then.z)
    return metres, elapsed, metres / elapsed


def evaluate_pace(check: PaceCheck, marks: MarkBook) -> tuple[bool, str]:
    """Pace between two marks. Real seconds are the clock stored with each mark."""
    leg = _interval(check.unit, marks, check.from_mark, check.to)
    if isinstance(leg, str):
        return False, leg
    metres, seconds, pace = leg
    if check.max_ratio is None:
        how = "stopped" if metres <= _STOPPED_M else "kept moving"
        return True, (
            f"{check.unit} pace {pace:.2f} m/s ({metres:.1f} m in {seconds:.1f} s) "
            f"from {check.from_mark} to {check.to}: {how}"
        )
    assert check.baseline_from is not None and check.baseline_to is not None
    baseline = _interval(check.unit, marks, check.baseline_from, check.baseline_to)
    if isinstance(baseline, str):
        return False, baseline
    _, _, baseline_pace = baseline
    if baseline_pace <= 0:
        return False, (
            f"{check.unit} baseline pace is 0 m/s from {check.baseline_from} to {check.baseline_to}"
        )
    ratio = pace / baseline_pace
    ok = ratio <= check.max_ratio + 1e-9
    return ok, (
        f"{check.unit} pace {pace:.2f} m/s ({metres:.1f} m in {seconds:.1f} s) "
        f"is {ratio:.2f} of {baseline_pace:.2f} m/s, max {check.max_ratio:.2f}"
    )


# Ammo is the unit's total rounds, so it falls when men die even if nobody fires
# (about 10 rounds per man lost in test1). Compare rounds per living man. In
# game, a unit under fire that doesn't shoot drifts under 0.03 per man; one that
# fires for 30 s loses 0.2-0.4 (ranks fire in turn), so 0.1 separates them.
_AMMO_PER_MAN_STEP = 0.1


def _ammo_per_man(check: CountCheck, unit_now: Unit, unit_then: Unit) -> tuple[bool, str]:
    if unit_now.ammo is None or unit_then.ammo is None:
        return False, f"{check.unit} has no ammo value"
    if not unit_now.men or not unit_then.men:
        return False, f"{check.unit} has no men left"
    then = unit_then.ammo / unit_then.men
    now = unit_now.ammo / unit_now.men
    dropped = then - now >= _AMMO_PER_MAN_STEP
    ok = dropped if check.expect == "dropped" else abs(now - then) < _AMMO_PER_MAN_STEP
    return ok, (
        f"{check.unit} ammo {unit_then.ammo} -> {unit_now.ammo} "
        f"({then:.2f} -> {now:.2f} rounds per man)"
    )
