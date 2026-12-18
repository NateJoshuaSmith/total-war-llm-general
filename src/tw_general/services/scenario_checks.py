import math

from tw_general.models.battle_state import BattleState, Unit
from tw_general.models.scenario import Check, CloserCheck, CountCheck, MovedCheck, parse_unit_id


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

    assert isinstance(check, CountCheck)
    field = "men" if check.check == "men" else "ammo"
    value_now = getattr(unit_now, field)
    value_then = getattr(unit_then, field)
    if value_now is None or value_then is None:
        return False, f"{check.unit} has no {field} value"
    ok = value_now < value_then if check.expect == "dropped" else value_now == value_then
    return ok, f"{check.unit} {field} {value_then} -> {value_now}"
