import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.commander import AssignOrder, IntentOrder
from tw_general.models.decision import (
    LINE_COMMANDS,
    AbilityIntent,
    AttackIntent,
    CameraIntent,
    GroupMoveIntent,
    HaltIntent,
    MoveIntent,
    OrderIntent,
    ReleaseIntent,
    intent_units,
)
from tw_general.models.wing import WING_NAME_ERROR, is_owner_name, is_wing_name
from tw_general.services.contact import fighting_reason, threat_foes, unit_in_combat
from tw_general.services.unit_abilities import AbilityBook

# Same cap as Lua's MAX_ORDERS. Orders past this are not written.
MAX_ORDERS = 30
MIN_WIDTH_M = 10.0
MAX_WIDTH_M = 400.0
DEFAULT_MAX_COORD_M = 1500.0
GUN_BEHIND_M = 60.0
GENERAL_BEHIND_M = 80.0
GENERAL_EXPOSED = "the general never attacks: if he dies the army routs"
SQUARE_HOLD_M = 350.0
SQUARE_MIN_CAV_MEN = 25

ReasonKind = Literal[
    "no_such_unit",
    "gone",
    "not_owner",
    "dead",
    "shattered",
    "routing",
    "no_such_target",
    "target_gone",
    "target_dead",
    "target_shattered",
    "off_map",
    "bad_width",
    "second_movement",
    "too_many",
    "no_ability",
    "gun_forward",
    "general_exposed",
    "line",
    "in_square",
    "fighting",
]

# One of these per unit per batch. Toggles, abilities and camera are not movement.
_MOVEMENT = (MoveIntent, GroupMoveIntent, HaltIntent, AttackIntent, ReleaseIntent)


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


@dataclass(frozen=True)
class RejectedCommand:
    """One assign or intent turned down, with a reason the general can be shown."""

    order: AssignOrder | IntentOrder
    reason: str


@dataclass(frozen=True)
class CommandValidation:
    accepted: tuple[AssignOrder | IntentOrder, ...]
    rejected: tuple[RejectedCommand, ...]


class OrderValidator:
    """Decide which orders make sense in this battle, and why the rest do not."""

    def __init__(
        self,
        max_coord: float = DEFAULT_MAX_COORD_M,
        abilities: AbilityBook | None = None,
    ) -> None:
        self._max_coord = max_coord
        self._abilities = abilities

    def validate(
        self,
        state: BattleState,
        our_alliance: int,
        intents: Sequence[OrderIntent],
        *,
        owner: str | None = None,
        owners: Mapping[int, str] | None = None,
        squared: Collection[int] | None = None,
        hold_fighting: bool = False,
    ) -> OrderValidation:
        ours = _our_first_army(state, our_alliance)
        enemies = _enemy_first_army(state, our_alliance)
        square = frozenset() if squared is None else frozenset(squared)
        foes = threat_foes(state, our_alliance) if hold_fighting else []
        accepted: list[OrderIntent] = []
        rejected: list[RejectedOrder] = []
        moved: set[int] = set()

        for position, intent in enumerate(intents):
            if position >= MAX_ORDERS:
                rejected.append(RejectedOrder(intent, f"more than {MAX_ORDERS} orders", "too_many"))
                continue
            problem = self._problem(intent, ours, enemies, owner, owners, square)
            if problem is None and hold_fighting:
                problem = _fighting_problem(intent, ours, foes)
            if problem is None and _is_movement(intent):
                clash = next((unit for unit in intent_units(intent) if unit in moved), None)
                if clash is not None:
                    problem = RejectedOrder(
                        intent,
                        f"unit {clash}: already has a movement order",
                        "second_movement",
                    )
            if problem is not None:
                rejected.append(problem)
                continue
            accepted.append(intent)
            if _is_movement(intent):
                moved.update(intent_units(intent))

        return OrderValidation(tuple(accepted), tuple(rejected))

    def validate_commands(
        self,
        state: BattleState,
        our_alliance: int,
        commands: Sequence[AssignOrder | IntentOrder],
        *,
        sender: str,
    ) -> CommandValidation:
        """Check assign and intent. Only the general may give them.

        An assign moves the units that exist and are alive. A dead or missing
        unit is refused on its own, and the accepted order lists the units that moved.
        """
        ours = _our_first_army(state, our_alliance)
        accepted: list[AssignOrder | IntentOrder] = []
        rejected: list[RejectedCommand] = []
        for command in commands:
            if sender != "general":
                rejected.append(RejectedCommand(command, _only_general(command)))
                continue
            if isinstance(command, IntentOrder):
                problem = _intent_problem(command)
                if problem is not None:
                    rejected.append(RejectedCommand(command, problem))
                    continue
                accepted.append(command)
                continue
            moved, refused = _assign_result(command, ours)
            rejected.extend(refused)
            if moved is not None:
                accepted.append(moved)
        return CommandValidation(tuple(accepted), tuple(rejected))

    def _problem(
        self,
        intent: OrderIntent,
        ours: dict[int, Unit],
        enemies: dict[int, Unit],
        owner: str | None = None,
        owners: Mapping[int, str] | None = None,
        squared: Collection[int] | None = None,
    ) -> RejectedOrder | None:
        if isinstance(intent, LINE_COMMANDS):
            return RejectedOrder(intent, "line is expanded into moves", "line")
        if isinstance(intent, GroupMoveIntent):
            return self._group_move_problem(intent, ours, enemies, owner, owners, squared)
        unit = ours.get(intent.unit)
        if unit is None:
            reason = f"unit {intent.unit}: no such unit (we have {len(ours)})"
            return RejectedOrder(intent, reason, "no_such_unit")
        if unit.gone:
            return RejectedOrder(intent, f"unit {intent.unit}: gone", "gone")
        if owner not in (None, "general"):
            actual = (owners or {}).get(intent.unit, "general")
            if actual != owner:
                return RejectedOrder(intent, _owned_by(intent.unit, actual), "not_owner")
        if unit.men <= 0:
            return RejectedOrder(intent, f"unit {intent.unit}: dead", "dead")
        if unit.shattered:
            return RejectedOrder(intent, f"unit {intent.unit}: shattered", "shattered")
        if unit.routing and not self._allowed_while_routing(intent):
            return RejectedOrder(intent, self._routing_reason(intent.unit), "routing")
        square = _in_square_problem(intent, unit, enemies, squared)
        if square is not None:
            return square
        if isinstance(intent, AbilityIntent):
            refused = self._ability_problem(intent)
            if refused is not None:
                return refused
        if isinstance(intent, AttackIntent):
            if _is_general(unit):
                return RejectedOrder(intent, GENERAL_EXPOSED, "general_exposed")
            target_problem = _target_problem(intent, enemies)
            if target_problem is not None:
                return target_problem
        if isinstance(intent, MoveIntent):
            problem = self._move_problem(intent)
            if problem is not None:
                return problem
            gun = _gun_forward_problem(intent, unit, ours, enemies)
            if gun is not None:
                return gun
            return _general_exposed_problem(intent, unit, ours, enemies)
        return None

    def _group_move_problem(
        self,
        intent: GroupMoveIntent,
        ours: dict[int, Unit],
        enemies: dict[int, Unit],
        owner: str | None,
        owners: Mapping[int, str] | None,
        squared: Collection[int] | None,
    ) -> RejectedOrder | None:
        if len(intent.units) != len(set(intent.units)):
            return RejectedOrder(intent, "units must be unique", "no_such_unit")
        for unit_id in intent.units:
            unit = ours.get(unit_id)
            if unit is None:
                reason = f"unit {unit_id}: no such unit (we have {len(ours)})"
                return RejectedOrder(intent, reason, "no_such_unit")
            if unit.gone:
                return RejectedOrder(intent, f"unit {unit_id}: gone", "gone")
            if owner not in (None, "general"):
                actual = (owners or {}).get(unit_id, "general")
                if actual != owner:
                    return RejectedOrder(intent, _owned_by(unit_id, actual), "not_owner")
            if unit.men <= 0:
                return RejectedOrder(intent, f"unit {unit_id}: dead", "dead")
            if unit.shattered:
                return RejectedOrder(intent, f"unit {unit_id}: shattered", "shattered")
            if unit.routing:
                return RejectedOrder(intent, self._routing_reason(unit_id), "routing")
            square = _in_square_problem(
                MoveIntent(unit=unit_id, x=intent.x, z=intent.z),
                unit,
                enemies,
                squared,
            )
            if square is not None:
                return square
            gun = _gun_forward_problem(
                MoveIntent(unit=unit_id, x=intent.x, z=intent.z),
                unit,
                ours,
                enemies,
            )
            if gun is not None:
                return gun
            exposed = _general_exposed_problem(
                MoveIntent(unit=unit_id, x=intent.x, z=intent.z),
                unit,
                ours,
                enemies,
            )
            if exposed is not None:
                return exposed
        return self._group_target_problem(intent)

    def _group_target_problem(self, intent: GroupMoveIntent) -> RejectedOrder | None:
        limit = self._max_coord
        x_out = abs(intent.x) > limit
        z_out = abs(intent.z) > limit
        if x_out or z_out:
            fake = MoveIntent(unit=intent.units[0], x=intent.x, z=intent.z)
            return RejectedOrder(intent, _off_map_reason(fake, limit, x_out, z_out), "off_map")
        if not MIN_WIDTH_M <= intent.width <= MAX_WIDTH_M:
            reason = f"width {_num(intent.width)} is outside 10 to 400 m"
            return RejectedOrder(intent, reason, "bad_width")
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

    def _allowed_while_routing(self, intent: OrderIntent) -> bool:
        if isinstance(intent, (ReleaseIntent, CameraIntent)):
            return True
        if not isinstance(intent, AbilityIntent) or intent.name != "rally":
            return False
        return self._abilities is None or self._abilities.allows(intent.unit, "rally")

    def _routing_reason(self, unit_index: int) -> str:
        if self._abilities is None or self._abilities.allows(unit_index, "rally"):
            return f"unit {unit_index}: routing (only release, camera, or rally)"
        return f"unit {unit_index}: routing (only release or camera)"

    def _ability_problem(self, intent: AbilityIntent) -> RejectedOrder | None:
        if self._abilities is None or self._abilities.allows(intent.unit, intent.name):
            return None
        return RejectedOrder(
            intent,
            f"unit {intent.unit}: no {intent.name} ability",
            "no_ability",
        )


def _only_general(command: AssignOrder | IntentOrder) -> str:
    if isinstance(command, AssignOrder):
        return "only the general can assign units"
    return "only the general can set a wing's intent"


def _intent_problem(command: IntentOrder) -> str | None:
    if command.wing == "general":
        return "intent is for a wing, not the general"
    if not is_wing_name(command.wing):
        return WING_NAME_ERROR
    return None


def _assign_result(
    command: AssignOrder,
    ours: dict[int, Unit],
) -> tuple[AssignOrder | None, list[RejectedCommand]]:
    if not is_owner_name(command.wing):
        return None, [RejectedCommand(command, WING_NAME_ERROR)]
    moved: list[int] = []
    refused: list[RejectedCommand] = []
    for unit in command.units:
        found = ours.get(unit)
        if found is None:
            reason = f"unit {unit}: no such unit (we have {len(ours)})"
            refused.append(RejectedCommand(AssignOrder(wing=command.wing, units=[unit]), reason))
            continue
        if found.gone:
            refused.append(
                RejectedCommand(
                    AssignOrder(wing=command.wing, units=[unit]),
                    f"unit {unit}: gone",
                )
            )
            continue
        if found.men <= 0:
            refused.append(
                RejectedCommand(
                    AssignOrder(wing=command.wing, units=[unit]),
                    f"unit {unit}: dead",
                )
            )
            continue
        moved.append(unit)
    if not moved:
        return None, refused
    return command.model_copy(update={"units": moved}), refused


def _owned_by(unit: int, owner: str) -> str:
    if owner == "general":
        return f"unit {unit}: owned by the general"
    return f"unit {unit}: owned by wing {owner}"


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


def _target_problem(intent: AttackIntent, enemies: dict[int, Unit]) -> RejectedOrder | None:
    target = enemies.get(intent.target)
    if target is None:
        reason = (
            f"unit {intent.unit}: target {intent.target} does not exist (enemy has {len(enemies)})"
        )
        return RejectedOrder(intent, reason, "no_such_target")
    if target.gone:
        reason = f"unit {intent.unit}: target {intent.target} is gone"
        return RejectedOrder(intent, reason, "target_gone")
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


def _living(unit: Unit) -> bool:
    return unit.men > 0 and not unit.gone


def _centroid(units: list[Unit]) -> tuple[float, float]:
    return (
        sum(unit.x for unit in units) / len(units),
        sum(unit.z for unit in units) / len(units),
    )


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _is_general(unit: Unit) -> bool:
    """Our general is army-1 unit 1, and the state file marks him as cavalry."""
    return unit.index == 1 and unit.type is UnitType.cav


def _alive_cavalry(unit: Unit) -> bool:
    """Same living-cavalry test as the square reflex: cavalry with at least 25 men."""
    return (
        unit.type is UnitType.cav
        and unit.men >= SQUARE_MIN_CAV_MEN
        and not unit.gone
        and not unit.routing
        and not unit.shattered
    )


def _fighting_problem(
    intent: OrderIntent,
    ours: dict[int, Unit],
    foes: Sequence[Unit],
) -> RejectedOrder | None:
    if not isinstance(intent, (MoveIntent, AttackIntent, HaltIntent)):
        return None
    unit = ours.get(intent.unit)
    if unit is None or unit.routing:
        return None
    if not unit_in_combat(unit, foes):
        return None
    return RejectedOrder(intent, fighting_reason(intent.unit), "fighting")


def _in_square_problem(
    intent: OrderIntent,
    unit: Unit,
    enemies: dict[int, Unit],
    squared: Collection[int] | None,
) -> RejectedOrder | None:
    """Keep a squared unit from walking or attacking while enemy cavalry is close."""
    if squared is None or intent.unit not in squared:
        return None
    if not isinstance(intent, (MoveIntent, AttackIntent)):
        return None
    nearest: Unit | None = None
    nearest_gap: float | None = None
    for foe in enemies.values():
        if not _alive_cavalry(foe):
            continue
        gap = math.hypot(foe.x - unit.x, foe.z - unit.z)
        if nearest is None or nearest_gap is None or gap < nearest_gap:
            nearest = foe
            nearest_gap = gap
        elif gap == nearest_gap and foe.index < nearest.index:
            nearest = foe
            nearest_gap = gap
    if nearest_gap is None or nearest_gap > SQUARE_HOLD_M:
        return None
    metres = int(round(nearest_gap))
    reason = f"unit {unit.index} is in square with enemy cavalry {metres} m away"
    return RejectedOrder(intent, reason, "in_square")


def _front_axis(
    ours: dict[int, Unit],
    enemies: dict[int, Unit],
) -> tuple[float, float, float, float, float] | None:
    """Infantry centroid, unit vector toward the enemy, and the median infantry line.

    None when we have no living infantry, the enemy has no living units, or the
    two centres sit on the same spot.
    """
    infantry = [item for item in ours.values() if item.type is UnitType.inf and _living(item)]
    living_enemies = [item for item in enemies.values() if _living(item)]
    if not infantry or not living_enemies:
        return None
    ix, iz = _centroid(infantry)
    ex, ez = _centroid(living_enemies)
    dx = ex - ix
    dz = ez - iz
    span = math.hypot(dx, dz)
    if span == 0.0:
        return None
    ux = dx / span
    uz = dz / span
    line = _median([(item.x - ix) * ux + (item.z - iz) * uz for item in infantry])
    return ix, iz, ux, uz, line


def _projected(x: float, z: float, axis: tuple[float, float, float, float, float]) -> float:
    ix, iz, ux, uz, _line = axis
    return (x - ix) * ux + (z - iz) * uz


def _gun_forward_problem(
    intent: MoveIntent,
    unit: Unit,
    ours: dict[int, Unit],
    enemies: dict[int, Unit],
) -> RejectedOrder | None:
    """Keep a gun's move target behind the infantry line."""
    if unit.type is not UnitType.art:
        return None
    axis = _front_axis(ours, enemies)
    if axis is None:
        return None
    line = axis[4]
    if _projected(intent.x, intent.z, axis) > line - GUN_BEHIND_M:
        reason = (
            f"unit {intent.unit} (gun): target is level with or ahead of our infantry; "
            "keep guns 80 to 100 m behind the line"
        )
        return RejectedOrder(intent, reason, "gun_forward")
    return None


def _general_exposed_problem(
    intent: MoveIntent,
    unit: Unit,
    ours: dict[int, Unit],
    enemies: dict[int, Unit],
) -> RejectedOrder | None:
    """Keep the general's move target at least 80 m behind the infantry line.

    A move that takes him farther from the front than he is now is allowed, so
    he can retreat even when the target is still inside that 80 m.
    """
    if not _is_general(unit):
        return None
    axis = _front_axis(ours, enemies)
    if axis is None:
        return None
    line = axis[4]
    target = _projected(intent.x, intent.z, axis)
    if target < _projected(unit.x, unit.z, axis):
        return None
    if target > line - GENERAL_BEHIND_M:
        return RejectedOrder(intent, GENERAL_EXPOSED, "general_exposed")
    return None
