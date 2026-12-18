from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from tw_general.models.battle_state import BattleState, Unit
from tw_general.models.decision import (
    AbilityIntent,
    AttackIntent,
    CameraIntent,
    HaltIntent,
    MoveIntent,
    OrderIntent,
    ReleaseIntent,
)

# Same cap as Lua's MAX_ORDERS. Orders past this are not written.
MAX_ORDERS = 30
MIN_WIDTH_M = 10.0
MAX_WIDTH_M = 400.0
DEFAULT_MAX_COORD_M = 1500.0

ReasonKind = Literal[
    "no_such_unit",
    "dead",
    "shattered",
    "routing",
    "no_such_target",
    "target_dead",
    "target_shattered",
    "off_map",
    "bad_width",
    "second_movement",
    "too_many",
]

# One of these per unit per batch. Toggles, abilities and camera are not movement.
_MOVEMENT = (MoveIntent, HaltIntent, AttackIntent, ReleaseIntent)


@dataclass(frozen=True)
class RejectedOrder:
    """One order turned down, with a reason the general can be shown."""

    intent: OrderIntent
    reason: str
    kind: ReasonKind


@dataclass(frozen=True)
class OrderValidation:
    accepted: tuple[OrderIntent, ...]
    rejected: tuple[RejectedOrder, ...]


class OrderValidator:
    """Decide which orders make sense in this battle, and why the rest do not."""

    def __init__(self, max_coord: float = DEFAULT_MAX_COORD_M) -> None:
        self._max_coord = max_coord

    def validate(
        self,
        state: BattleState,
        our_alliance: int,
        intents: Sequence[OrderIntent],
    ) -> OrderValidation:
        ours = _our_first_army(state, our_alliance)
        enemies = _enemy_first_army(state, our_alliance)
        accepted: list[OrderIntent] = []
        rejected: list[RejectedOrder] = []
        moved: set[int] = set()

        for position, intent in enumerate(intents):
            if position >= MAX_ORDERS:
                rejected.append(RejectedOrder(intent, f"more than {MAX_ORDERS} orders", "too_many"))
                continue
            problem = self._problem(intent, ours, enemies)
            if problem is None and _is_movement(intent) and intent.unit in moved:
                problem = RejectedOrder(
                    intent,
                    f"unit {intent.unit}: already has a movement order",
                    "second_movement",
                )
            if problem is not None:
                rejected.append(problem)
                continue
            accepted.append(intent)
            if _is_movement(intent):
                moved.add(intent.unit)

        return OrderValidation(tuple(accepted), tuple(rejected))

    def _problem(
        self,
        intent: OrderIntent,
        ours: dict[int, Unit],
        enemies: dict[int, Unit],
    ) -> RejectedOrder | None:
        unit = ours.get(intent.unit)
        if unit is None:
            reason = f"unit {intent.unit}: no such unit (we have {len(ours)})"
            return RejectedOrder(intent, reason, "no_such_unit")
        if unit.men <= 0:
            return RejectedOrder(intent, f"unit {intent.unit}: dead", "dead")
        if unit.shattered:
            return RejectedOrder(intent, f"unit {intent.unit}: shattered", "shattered")
        if unit.routing and not _allowed_while_routing(intent):
            reason = f"unit {intent.unit}: routing (only release, camera, or rally)"
            return RejectedOrder(intent, reason, "routing")
        if isinstance(intent, AttackIntent):
            target_problem = _target_problem(intent, enemies)
            if target_problem is not None:
                return target_problem
        if isinstance(intent, MoveIntent):
            return self._move_problem(intent)
        return None

    def _move_problem(self, intent: MoveIntent) -> RejectedOrder | None:
        limit = self._max_coord
        x_out = abs(intent.x) > limit
        z_out = abs(intent.z) > limit
        if x_out or z_out:
            reason = _off_map_reason(intent, limit, x_out, z_out)
            return RejectedOrder(intent, reason, "off_map")
        if intent.width is not None and not MIN_WIDTH_M <= intent.width <= MAX_WIDTH_M:
            reason = f"unit {intent.unit}: width {_num(intent.width)} is outside 10 to 400 m"
            return RejectedOrder(intent, reason, "bad_width")
        return None


def _our_first_army(state: BattleState, our_alliance: int) -> dict[int, Unit]:
    """Our alliance, army 1, keyed by the index Lua uses. The first copy of an index wins."""
    return _by_index(
        unit for unit in state.units if unit.alliance == our_alliance and unit.army == 1
    )


def _enemy_first_army(state: BattleState, our_alliance: int) -> dict[int, Unit]:
    return _by_index(
        unit for unit in state.units if unit.alliance != our_alliance and unit.army == 1
    )


def _by_index(units: Iterable[Unit]) -> dict[int, Unit]:
    found: dict[int, Unit] = {}
    for unit in units:
        if unit.index not in found:
            found[unit.index] = unit
    return found


def _is_movement(intent: OrderIntent) -> bool:
    return isinstance(intent, _MOVEMENT)


def _allowed_while_routing(intent: OrderIntent) -> bool:
    if isinstance(intent, (ReleaseIntent, CameraIntent)):
        return True
    return isinstance(intent, AbilityIntent) and intent.name == "rally"


def _target_problem(intent: AttackIntent, enemies: dict[int, Unit]) -> RejectedOrder | None:
    target = enemies.get(intent.target)
    if target is None:
        reason = (
            f"unit {intent.unit}: target {intent.target} does not exist (enemy has {len(enemies)})"
        )
        return RejectedOrder(intent, reason, "no_such_target")
    if target.men <= 0:
        reason = f"unit {intent.unit}: target {intent.target} is dead"
        return RejectedOrder(intent, reason, "target_dead")
    if target.shattered:
        reason = f"unit {intent.unit}: target {intent.target} is shattered"
        return RejectedOrder(intent, reason, "target_shattered")
    return None


def _off_map_reason(intent: MoveIntent, limit: float, x_out: bool, z_out: bool) -> str:
    limit_text = _num(limit)
    if x_out and z_out:
        where = f"({_num(intent.x)}, {_num(intent.z)})"
    elif x_out:
        where = f"x {_num(intent.x)}"
    else:
        where = f"z {_num(intent.z)}"
    return f"unit {intent.unit}: {where} is more than {limit_text} m from the map centre"


def _num(value: float) -> str:
    whole = int(value)
    if value == whole:
        return str(whole)
    return f"{value:g}"
