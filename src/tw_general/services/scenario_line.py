"""Expand scenario line orders into the same group moves the commander sends."""

from tw_general.models.battle_state import BattleState, ReflexKind
from tw_general.models.decision import (
    LINE_COMMANDS,
    AttackIntent,
    DetachIntent,
    GroupMoveIntent,
    HaltIntent,
    LineAdvanceIntent,
    LineAttackIntent,
    LineIntent,
    LineShiftIntent,
    LineWheelIntent,
    MoveIntent,
    OrderIntent,
    RejoinIntent,
    ReleaseIntent,
    intent_units,
)
from tw_general.services.line_march import (
    LineMarch,
    eligible_row_units,
    far_row_units,
    group_march,
    line_needs_march,
    row_moves_of,
)
from tw_general.services.line_order import (
    LINE_SLOT_M,
    LineFront,
    line_moves,
    line_problem,
    skirmish_on_orders,
)
from tw_general.services.line_orders import (
    advance_pose,
    attack_past_infantry_problem,
    attack_pose,
    attack_target_problem,
    enemy_target,
    group_for_pose,
    line_command_problem,
    line_row_facing,
    shift_pose,
    wheel_pose,
)
from tw_general.services.order_validator import DEFAULT_MAX_COORD_M
from tw_general.services.unit_abilities import AbilityBook

SCRIPT_TICK_S = 3.0


class ScenarioLine:
    """Line template and grouped row for one scenario run."""

    def __init__(
        self,
        *,
        our_alliance: int = 2,
        abilities: AbilityBook | None = None,
    ) -> None:
        self._our_alliance = our_alliance
        self._abilities = abilities
        self._front = LineFront()
        self._march = LineMarch()
        self._squared: set[int] = set()

    def expand(self, orders: list[OrderIntent], state: BattleState) -> list[OrderIntent]:
        """Turn line orders into group moves. Other orders pass through."""
        self._note_squares(state)
        if not any(isinstance(order, LINE_COMMANDS) for order in orders):
            return orders
        model, lines, commands = _split(orders)
        expanded = list(model)
        if lines:
            expanded.extend(self._form(state, lines[0], model))
        if commands:
            expanded.extend(self._commands(state, commands, model))
        return expanded

    def _note_squares(self, state: BattleState) -> None:
        for reflex in state.reflexes:
            if reflex.action is ReflexKind.square:
                self._squared.add(reflex.unit)
            elif reflex.action is ReflexKind.unsquare:
                self._squared.discard(reflex.unit)

    def _form(
        self,
        state: BattleState,
        line: LineIntent,
        model: list[OrderIntent],
    ) -> list[OrderIntent]:
        if line_problem(line, DEFAULT_MAX_COORD_M) is not None:
            return []
        self._front.remember_line(state, self._our_alliance, line, self._abilities)
        placed = {
            unit
            for order in model
            if isinstance(
                order, (MoveIntent, GroupMoveIntent, AttackIntent, HaltIntent, ReleaseIntent)
            )
            for unit in intent_units(order)
        }
        proposed: list[OrderIntent] = [
            move
            for move in line_moves(
                state,
                self._our_alliance,
                line,
                self._abilities,
                squared=self._squared,
            )
            if move.unit not in placed
        ]
        proposed = self._march_row(state, proposed, line)
        named = {unit for order in model for unit in intent_units(order)}
        proposed.extend(skirmish_on_orders(state, self._our_alliance, self._abilities, skip=named))
        return proposed

    def _march_row(
        self,
        state: BattleState,
        orders: list[OrderIntent],
        line: LineIntent,
    ) -> list[OrderIntent]:
        moves = [order for order in orders if isinstance(order, MoveIntent)]
        rest = [order for order in orders if not isinstance(order, MoveIntent)]
        row = row_moves_of(moves, self._front)
        others = [move for move in moves if move not in row]
        far = far_row_units(state, self._our_alliance, self._front, row, far_m=LINE_SLOT_M)
        group_ids = eligible_row_units(
            state,
            self._our_alliance,
            self._front,
            squared=self._squared,
        )
        if not line_needs_march(far):
            return [*moves, *rest]
        angle = line_row_facing(state, self._our_alliance, self._front)
        group = group_march(group_ids, line, angle)
        if group is None:
            return [*moves, *rest]
        self._march.start(
            group_ids,
            started_s=state.tick * SCRIPT_TICK_S,
            x_center=line.x_center,
            z=line.z,
            spacing=line.spacing,
            angle=angle,
        )
        return [group, *others, *rest]

    def _commands(
        self,
        state: BattleState,
        commands: list[OrderIntent],
        model: list[OrderIntent],
    ) -> list[OrderIntent]:
        movers = [
            command
            for command in commands
            if isinstance(
                command,
                (LineAdvanceIntent, LineAttackIntent, LineShiftIntent, LineWheelIntent),
            )
        ]
        extras = [
            command for command in commands if isinstance(command, (DetachIntent, RejoinIntent))
        ]
        for command in extras:
            self._apply_detach_or_rejoin(command)
        if movers:
            if line_command_problem(self._front) is not None:
                return []
            pose = self._pose(state, movers[0])
            if pose is None:
                return []
            return self._send_group(state, pose, run=bool(getattr(movers[0], "run", False)))
        if extras and self._front.has_template():
            if any(isinstance(command, RejoinIntent) for command in extras):
                pose = (
                    self._front.x_center,
                    self._front.z or 0.0,
                    self._front.angle,
                    self._front.axis,
                )
                return self._send_group(state, pose)
            return self._halt_detached(extras, model)
        return []

    def _send_group(
        self,
        state: BattleState,
        pose: tuple[float, float, float, float],
        *,
        run: bool = False,
    ) -> list[OrderIntent]:
        self._front.set_pose(*pose)
        units = eligible_row_units(
            state,
            self._our_alliance,
            self._front,
            squared=self._squared,
        )
        order = group_for_pose(units, self._front, pose, run=run)
        if order is None:
            return []
        self._march.start(
            units if len(units) >= 2 else [],
            started_s=state.tick * SCRIPT_TICK_S,
            x_center=pose[0],
            z=pose[1],
            spacing=self._front.spacing,
            angle=pose[2],
        )
        return [order]

    def _halt_detached(
        self,
        extras: list[OrderIntent],
        model: list[OrderIntent],
    ) -> list[OrderIntent]:
        named = {unit for order in model for unit in intent_units(order)}
        halted: list[OrderIntent] = []
        for command in extras:
            if not isinstance(command, DetachIntent):
                continue
            if command.unit not in self._front.detached:
                continue
            self._march.drop([command.unit])
            if command.unit not in named:
                halted.append(HaltIntent(unit=command.unit))
        return halted

    def _apply_detach_or_rejoin(self, command: OrderIntent) -> None:
        if line_command_problem(self._front) is not None:
            return
        if isinstance(command, DetachIntent):
            if command.unit in self._front.slots and command.unit not in self._front.detached:
                self._front.detached.add(command.unit)
            return
        if isinstance(command, RejoinIntent) and command.unit in self._front.detached:
            self._front.detached.discard(command.unit)

    def _pose(
        self,
        state: BattleState,
        command: OrderIntent,
    ) -> tuple[float, float, float, float] | None:
        if isinstance(command, LineAdvanceIntent):
            self._front.clear_attack()
            return advance_pose(self._front, command.distance)
        if isinstance(command, LineShiftIntent):
            self._front.clear_attack()
            return shift_pose(self._front, command.dx)
        if isinstance(command, LineWheelIntent):
            self._front.clear_attack()
            return wheel_pose(self._front, command.end, command.angle)
        if isinstance(command, LineAttackIntent):
            target = enemy_target(state, self._our_alliance, command.target)
            if attack_target_problem(target, command.target) is not None or target is None:
                return None
            if attack_past_infantry_problem(state, self._our_alliance, self._front, target):
                return None
            pose = attack_pose(self._front, target)
            self._front.attack_target = target.index
            self._front.attack_x = target.x
            self._front.attack_z = target.z
            return pose
        return None


def _split(
    orders: list[OrderIntent],
) -> tuple[list[OrderIntent], list[LineIntent], list[OrderIntent]]:
    model: list[OrderIntent] = []
    lines: list[LineIntent] = []
    commands: list[OrderIntent] = []
    for order in orders:
        if isinstance(order, LineIntent):
            lines.append(order)
        elif isinstance(order, LINE_COMMANDS):
            commands.append(order)
        else:
            model.append(order)
    return model, lines, commands
