"""Move a formed infantry line as one group: advance, attack, shift, wheel."""

import math
from collections.abc import Sequence

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import (
    GroupMoveIntent,
    LineIntent,
    MoveIntent,
    OrderIntent,
)
from tw_general.services.line_march import group_march
from tw_general.services.line_order import (
    LineFront,
    enemy_centroid,
    line_facing,
    line_width,
    row_slot_at,
)
from tw_general.services.report import distance

LINE_ADVANCE_MARK = "line-advance"
LINE_ATTACK_MARK = "line-attack"
LINE_SHIFT_MARK = "line-shift"
LINE_WHEEL_MARK = "line-wheel"
DETACH_MARK = "detach"
REJOIN_MARK = "rejoin"
FORM_FIRST = "form a line first"
ATTACK_STANDOFF_M = 85.0
ATTACK_FOLLOW_M = 40.0
ATTACK_PAST_INF_M = 150.0
LINE_HOLD_ACTIONS = frozenset({"move", "attack", "halt"})


def line_command_problem(front: LineFront) -> str | None:
    if not front.has_template():
        return FORM_FIRST
    return None


def in_line_reason(unit: int) -> str:
    del unit
    return "flanking is off for now: the line fights as a group"


def advance_pose(front: LineFront, distance_m: float) -> tuple[float, float, float, float]:
    """New centre after walking ``distance_m`` along the current facing."""
    radians = math.radians(front.angle)
    x = front.x_center + distance_m * math.sin(radians)
    z = (front.z or 0.0) + distance_m * math.cos(radians)
    return (x, z, front.angle, front.axis)


def shift_pose(front: LineFront, dx: float) -> tuple[float, float, float, float]:
    """New centre after sliding ``dx`` along the left-to-right axis."""
    radians = math.radians(front.axis)
    x = front.x_center + dx * math.sin(radians)
    z = (front.z or 0.0) + dx * math.cos(radians)
    return (x, z, front.angle, front.axis)


def wheel_pose(
    front: LineFront,
    end: str,
    angle: float,
) -> tuple[float, float, float, float]:
    """New centre, facing and axis after swinging one end around the other."""
    count = len(front.slots)
    z = front.z or 0.0
    if count <= 1:
        return (front.x_center, z, _norm(front.angle + _wheel_turn(end, angle)), front.axis)
    left = row_slot_at(front.x_center, z, front.spacing, count, 0, front.axis)
    right = row_slot_at(front.x_center, z, front.spacing, count, count - 1, front.axis)
    pivot = right if end == "left" else left
    turn = _wheel_turn(end, angle)
    new_left = _rotate(left, pivot, turn)
    new_right = _rotate(right, pivot, turn)
    x = (new_left[0] + new_right[0]) / 2.0
    nz = (new_left[1] + new_right[1]) / 2.0
    return (x, nz, _norm(front.angle + turn), _norm(front.axis + turn))


def attack_pose(
    front: LineFront,
    target: Unit,
) -> tuple[float, float, float, float]:
    """Stand 85 m from the target, centre facing it."""
    z = front.z or 0.0
    dx = front.x_center - target.x
    dz = z - target.z
    gap = math.hypot(dx, dz)
    if gap == 0.0:
        facing = front.angle
        radians = math.radians(facing)
        x = target.x - ATTACK_STANDOFF_M * math.sin(radians)
        nz = target.z - ATTACK_STANDOFF_M * math.cos(radians)
        return (x, nz, facing, front.axis)
    scale = ATTACK_STANDOFF_M / gap
    x = target.x + dx * scale
    nz = target.z + dz * scale
    facing = line_facing(x, nz, (target.x, target.z))
    axis = _norm(front.axis + _delta(facing, front.angle))
    return (x, nz, facing, axis)


def pose_line(front: LineFront, pose: tuple[float, float, float, float]) -> LineIntent:
    x, z, _angle, _axis = pose
    return LineIntent(z=z, x_center=x, spacing=front.spacing)


def group_for_pose(
    units: Sequence[int],
    front: LineFront,
    pose: tuple[float, float, float, float],
    *,
    run: bool = False,
) -> GroupMoveIntent | MoveIntent | None:
    """One group_move for the row, or one move when only one unit remains."""
    x, z, angle, _axis = pose
    ordered = list(units)
    if len(ordered) >= 2:
        return group_march(ordered, pose_line(front, pose), angle, run=run)
    if len(ordered) == 1:
        return MoveIntent(
            unit=ordered[0],
            x=x,
            z=z,
            run=run,
            angle=angle,
            width=line_width(front.spacing),
        )
    return None


def enemy_target(state: BattleState, our_alliance: int, target: int) -> Unit | None:
    found: Unit | None = None
    for unit in state.units:
        if unit.alliance == our_alliance or unit.army != 1 or unit.index != target:
            continue
        if found is None:
            found = unit
    return found


def attack_target_problem(target: Unit | None, target_id: int) -> str | None:
    if target is None:
        return f"target {target_id}: no such unit"
    if target.gone:
        return f"target {target_id} is gone"
    if target.men <= 0:
        return f"target {target_id} is dead"
    if target.shattered:
        return f"target {target_id} is shattered"
    if target.routing:
        return f"target {target_id} is routing"
    if target.type is UnitType.cav:
        return f"target {target_id} is cavalry"
    if target.type not in (UnitType.inf, UnitType.art):
        return f"target {target_id} is not infantry or guns"
    return None


def attack_past_infantry_problem(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    target: Unit,
) -> str | None:
    """Refuse a line_attack that would march past living enemy infantry."""
    if front.z is None:
        return None
    infantry = [
        unit
        for unit in state.units
        if unit.alliance != our_alliance
        and unit.army == 1
        and unit.type is UnitType.inf
        and unit.men > 0
        and not unit.gone
    ]
    if not infantry:
        return None
    centre_x, centre_z = front.x_center, front.z
    nearest = min(infantry, key=lambda unit: distance(centre_x, centre_z, unit.x, unit.z))
    target_m = distance(centre_x, centre_z, target.x, target.z)
    nearest_m = distance(centre_x, centre_z, nearest.x, nearest.z)
    if target_m <= nearest_m + ATTACK_PAST_INF_M:
        return None
    target_id = f"a{target.alliance}.{target.army}.{target.index}"
    nearest_id = f"a{nearest.alliance}.{nearest.army}.{nearest.index}"
    return (
        f"{target_id} is past their infantry: line_attack the nearest infantry ({nearest_id}) first"
    )


def line_row_facing(state: BattleState, our_alliance: int, front: LineFront) -> float:
    """Row facing: the attack target while a line_attack is on, else the enemy."""
    z = front.z or 0.0
    if front.attack_target is not None:
        target = enemy_target(state, our_alliance, front.attack_target)
        if target is not None and attack_target_problem(target, front.attack_target) is None:
            return line_facing(front.x_center, z, (target.x, target.z))
    return line_facing(front.x_center, z, enemy_centroid(state, our_alliance))


def target_moved(front: LineFront, target: Unit) -> bool:
    if front.attack_x is None or front.attack_z is None:
        return True
    return distance(target.x, target.z, front.attack_x, front.attack_z) > ATTACK_FOLLOW_M


def follow_attack(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
) -> tuple[tuple[float, float, float, float], Unit] | None:
    """A new attack pose when the target has moved more than 40 m."""
    if front.attack_target is None:
        return None
    target = enemy_target(state, our_alliance, front.attack_target)
    problem = attack_target_problem(target, front.attack_target)
    if problem is not None or target is None:
        front.clear_attack()
        return None
    if not target_moved(front, target):
        return None
    return (attack_pose(front, target), target)


def line_report(
    state: BattleState,
    our_alliance: int,
    front: LineFront,
    formed: bool,
    marching: bool,
    contact: str | None = None,
    side: str | None = None,
) -> str | None:
    """Short ``line:`` text once a template exists."""
    if not front.has_template():
        return None
    parts: list[str] = []
    if contact in {"in contact", "re-forming"}:
        parts.append(contact)
    elif front.attack_target is not None:
        target = enemy_target(state, our_alliance, front.attack_target)
        if target is not None and target.men > 0 and not target.gone and not target.routing:
            gap = distance(front.x_center, front.z or 0.0, target.x, target.z)
            label = f"a{target.alliance}.{target.army}.{target.index}"
            parts.append(f"attacking {label} ({_num(gap)} m)")
        elif marching:
            parts.append("marching")
        elif formed or front.has_template():
            parts.append("formed")
    elif marching:
        parts.append("marching")
    elif formed or front.has_template():
        parts.append("formed")
    if front.detached:
        listed = ", ".join(str(unit) for unit in sorted(front.detached))
        parts.append(f"detached: {listed}")
    if side:
        parts.append("side: " + side)
    if not parts:
        return None
    return ", ".join(parts)


def held_line_units(front: LineFront, orders: Sequence[OrderIntent]) -> list[OrderIntent]:
    """Single-unit move, attack or halt aimed at a unit still in the line."""
    held: list[OrderIntent] = []
    for order in orders:
        action = getattr(order, "action", "")
        unit = getattr(order, "unit", None)
        if action in LINE_HOLD_ACTIONS and isinstance(unit, int) and front.in_line(unit):
            held.append(order)
    return held


def _wheel_turn(end: str, angle: float) -> float:
    """Clockwise turn that swings ``end`` forward when ``angle`` is positive."""
    if end == "left":
        return angle
    return -angle


def _rotate(
    point: tuple[float, float],
    pivot: tuple[float, float],
    clockwise: float,
) -> tuple[float, float]:
    dx = point[0] - pivot[0]
    dz = point[1] - pivot[1]
    radians = math.radians(clockwise)
    cos_a = math.cos(radians)
    sin_a = math.sin(radians)
    return (
        pivot[0] + dx * cos_a + dz * sin_a,
        pivot[1] - dx * sin_a + dz * cos_a,
    )


def _norm(degrees: float) -> float:
    turned = degrees % 360.0
    if turned < 0.0:
        turned += 360.0
    return turned


def _delta(new: float, old: float) -> float:
    return (new - old + 180.0) % 360.0 - 180.0


def _num(value: float) -> str:
    whole = int(round(value))
    if abs(value - whole) < 0.05:
        return str(whole)
    return f"{value:.0f}"
