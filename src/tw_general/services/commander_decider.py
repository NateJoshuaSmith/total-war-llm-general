import json
import logging
import time
from collections.abc import Callable, Collection, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from tw_general.models.battle_state import BattleState, ReflexKind
from tw_general.models.commander import AssignOrder, CommanderDecision, IntentOrder
from tw_general.models.decision import (
    LINE_COMMANDS,
    AbilityIntent,
    AttackIntent,
    CameraIntent,
    Decision,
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
    ToggleIntent,
    intent_units,
)
from tw_general.repositories.commander_files import (
    REQUEST_FILE,
    RESULT_FILE,
    CommanderFiles,
    DecisionLog,
)
from tw_general.services.auto_engage import (
    AUTO_ENGAGE_MARK,
    auto_engage_enabled,
    auto_engage_orders,
)
from tw_general.services.battle_over import battle_over
from tw_general.services.cavalry_orders import (
    CAVALRY_MARK,
    CavalryTrack,
    cavalry_orders,
    cavalry_report,
)
from tw_general.services.contact import (
    ENEMY_CLOSING,
    LINE_CLOSE_MARK,
    LINE_FIGHTING,
    LINE_HALT_MARK,
    ContactTrack,
    clamp_first_line_ahead,
    clamp_line_short,
    clamp_pose_short,
    contact_facing,
    fighting_reason,
    line_in_contact,
    line_row_units,
    our_front_point,
    split_line_contact,
    threat_foes,
    unit_in_combat,
)
from tw_general.services.gun_assault import (
    GUN_ASSAULT_MARK,
    GunAssaultTrack,
    gun_assault_orders,
    guns_report,
)
from tw_general.services.gun_position import (
    GUNS_MARK,
    GunPositionTrack,
    gun_position_orders,
    gun_position_report,
    guns_line,
)
from tw_general.services.join_fight import (
    JOIN_MARK,
    JoinTrack,
    join_fight_orders,
    join_holding,
    join_report,
)
from tw_general.services.line_advance import (
    ADVANCE_MARK,
    AdvanceTrack,
    general_holds_infantry,
    plan_advance,
)
from tw_general.services.line_march import (
    LINE_MARCH_MARK,
    MARCH_LONG_M,
    LineMarch,
    arrived,
    dropouts,
    eligible_row_units,
    far_row_units,
    group_march,
    line_from_front,
    line_needs_march,
    row_moves_of,
)
from tw_general.services.line_order import (
    LIGHT_MODE,
    LINE_MARK,
    LINE_SLOT_M,
    LineFront,
    light_mode_orders,
    line_moves,
    line_problem,
    skirmish_on_orders,
    skirmishers,
)
from tw_general.services.line_orders import (
    DETACH_MARK,
    LINE_ADVANCE_MARK,
    LINE_ATTACK_MARK,
    LINE_SHIFT_MARK,
    LINE_WHEEL_MARK,
    REJOIN_MARK,
    advance_pose,
    attack_past_infantry_problem,
    attack_pose,
    attack_target_problem,
    enemy_target,
    follow_attack,
    group_for_pose,
    held_line_units,
    line_command_problem,
    line_report,
    line_row_facing,
    shift_pose,
    wheel_pose,
)
from tw_general.services.line_regroup import REGROUP_COOLDOWN_S, REGROUP_MARK, regroup_orders
from tw_general.services.opportunities import enemy_men_snapshot, opportunities_line
from tw_general.services.order_validator import DEFAULT_MAX_COORD_M, OrderValidator
from tw_general.services.report import (
    FULL_REPORT_EVERY,
    BattleWatch,
    IdleWatch,
    build_change_report,
    build_report,
    label_report,
    summarize_others,
    wing_summary_line,
)
from tw_general.services.run_near_enemy import run_near_enemy
from tw_general.services.side_spot import (
    FLANKING_OFF,
    FORWARD_MARK,
    NO_FREE_MOVE,
    SIDE_MARK,
    SideTrack,
    fighting_line_ids,
    lane_close_orders,
    line_unit_ids,
    side_report,
    side_spot_orders,
)
from tw_general.services.situation import DEFAULT_TIME_CAP_S, situation_line
from tw_general.services.skirmish_spot import SKIRMISH_SPOT_MARK, skirmish_spot_orders
from tw_general.services.skirmish_withdraw import WITHDRAW_MARK, withdraw_orders
from tw_general.services.toggle_guard import ToggleTrack, drop_repeat_toggles
from tw_general.services.unit_abilities import AbilityBook
from tw_general.services.wing_roster import HandoverNotes, WingRosterService, neighbour_edges

# The battle script's repeating timer. Decision age is counted in these, not wall-clock time.
SCRIPT_TICK_S = 3.0
SKIRMISH_START_MARK = "skirmish-start"
LIGHT_START_MARK = "light-start"


class CommanderDecider:
    """A live session commands through files. decide() never blocks and never calls an API.

    No decision file means an empty Decision, so units keep their last orders.
    """

    def __init__(
        self,
        commander_dir: Path,
        run_dir: Path,
        *,
        our_alliance: int = 2,
        max_decision_age_s: float = 45.0,
        silence_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        logger: logging.Logger | None = None,
        validator: OrderValidator | None = None,
        wing: str | None = None,
        wings: WingRosterService | None = None,
        notes: HandoverNotes | None = None,
        hand_back_s: float = 120.0,
        abilities: AbilityBook | None = None,
        full_report_every: int = FULL_REPORT_EVERY,
        line_front: LineFront | None = None,
        must_attack: bool = False,
        timeout_winner: int | None = None,
        our_side: int | None = None,
        time_cap_s: float = DEFAULT_TIME_CAP_S,
    ) -> None:
        if wing is not None and (wings is None or notes is None):
            raise ValueError("a wing loop needs a roster and a place to record hand-backs")
        self._files = CommanderFiles(commander_dir)
        self._log = DecisionLog(run_dir)
        self._our_alliance = our_alliance
        self._max_age_s = max_decision_age_s
        self._silence_s = silence_s
        self._hand_back_s = hand_back_s
        self._clock = clock
        self._logger = logger or logging.getLogger("tw_general.commander")
        self._validator = validator or OrderValidator()
        self._wing = wing
        self._log_wing = wing
        self._roster = wings
        self._notes = notes
        self._abilities = abilities
        self._full_every = full_report_every if full_report_every >= 1 else FULL_REPORT_EVERY
        self._keep_noted = False
        self._plan = ""
        self._last_result: dict[str, object] | None = None
        self._request_at: dict[int, float] = {}
        self._report_chars: dict[int, int] = {}
        self._controlled: set[int] = set()
        self._silence_from: float | None = None
        self._pending_drops: list[tuple[object, list[OrderIntent]]] = []
        self._battle_over = False
        self._wing_plans: dict[str, str] = {}
        self._request_count = 0
        self._last_request_id: int | None = None
        self._last_state: BattleState | None = None
        self._last_owned: frozenset[int] | None = None
        self._squared: set[int] = set()
        self._last_squared: set[int] = set()
        self._logged_reflexes: set[tuple[int, int, str]] = set()
        self._force_full = False
        self._idle_watch = IdleWatch()
        self._idle_ids: frozenset[str] = frozenset()
        self._battle_watch = BattleWatch()
        self._line_front = line_front if line_front is not None else LineFront()
        self._line_march = LineMarch()
        self._contact = ContactTrack()
        self._line_log: dict[int, dict[str, object]] = {}
        self._must_attack = must_attack and wing is None
        self._timeout_winner = timeout_winner
        self._our_side = our_side
        self._time_cap_s = time_cap_s
        self._battle_started_s: float | None = None
        self._advance = AdvanceTrack()
        self._skirmish_started = False
        self._light_started = False
        self._regroup_until: dict[int, float] = {}
        self._skirmish_spot_until: dict[int, float] = {}
        self._cavalry: dict[int, CavalryTrack] = {}
        self._gun_tracks: dict[int, GunAssaultTrack] = {}
        self._gun_positions: dict[int, GunPositionTrack] = {}
        self._assault_holding: set[int] = set()
        self._join_tracks: dict[int, JoinTrack] = {}
        self._join_holding: set[int] = set()
        self._side_tracks: dict[int, SideTrack] = {}
        self._side_text: str | None = None
        self._forward_units: set[int] = set()
        self._men_history: list[dict[int, int]] = []
        self._enemy_men: list[tuple[int, dict[tuple[int, int, int], int]]] = []
        self._toggles = ToggleTrack()
        self._repeat_notes: list[str] = []

    def prepare(self) -> None:
        """Empty the commander folder. The bridge calls this once, at start."""
        self._files.prepare()
        self._request_count = 0
        self._last_request_id = None
        self._last_state = None
        self._last_owned = None
        self._squared = set()
        self._last_squared = set()
        self._logged_reflexes = set()
        self._force_full = False
        self._idle_watch.clear()
        self._idle_ids = frozenset()
        self._battle_watch.clear()
        self._line_front.clear()
        self._line_march.clear()
        self._contact.clear()
        self._line_log = {}
        self._advance.clear()
        self._skirmish_started = False
        self._light_started = False
        self._regroup_until = {}
        self._skirmish_spot_until = {}
        self._cavalry = {}
        self._gun_tracks = {}
        self._gun_positions = {}
        self._assault_holding = set()
        self._join_tracks = {}
        self._join_holding = set()
        self._side_tracks = {}
        self._side_text = None
        self._forward_units = set()
        self._men_history = []
        self._enemy_men = []
        self._toggles.clear()
        self._repeat_notes = []
        self._battle_started_s = None

    def set_log_wing(self, wing: str | None) -> None:
        """Tag this loop's log lines. None leaves them as they are today."""
        self._log_wing = wing

    def set_wing_plans(self, plans: dict[str, str]) -> None:
        """Last plan from each wing, shown on the general's next request."""
        self._wing_plans = dict(plans)

    @property
    def plan(self) -> str:
        return self._plan

    def decide(self, state: BattleState, report: str) -> Decision:
        self._battle_over = self._battle_over or battle_over(state)
        self._note_reflexes(state)
        # Handle a waiting decision first so this request carries its result.
        handled = self._take_decision(state)
        self._observe_contact(state)
        self._write_request(state, report)
        if handled is not None:
            return handled
        return self._idle(state)

    def note_dropped(self, orders: Sequence[OrderIntent]) -> None:
        """Remember orders the merge left out, so the next result can say why."""
        if not orders:
            return
        request_id: object = None
        if isinstance(self._last_result, dict):
            request_id = self._last_result.get("request_id")
        self._pending_drops.append((request_id, list(orders)))

    def _write_request(self, state: BattleState, _report: str) -> None:
        self._flush_drops()
        now = self._clock()
        if self._silence_from is None:
            self._silence_from = now
        if self._battle_started_s is None:
            self._battle_started_s = now
        returned: list[str] = []
        if self._wing is None and self._notes is not None:
            returned = self._notes.take()
        report = self._commander_report(state, now)
        if returned:
            report = _append_notes(report, returned)
        self._request_at[state.tick] = now
        self._report_chars[state.tick] = len(report)
        payload: dict[str, object] = {
            "request_id": state.tick,
            "written_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "battle_over": self._battle_over,
            "report": report,
            "our_units": _indexes(state, ours=True, our_alliance=self._our_alliance),
            "enemy_units": _indexes(state, ours=False, our_alliance=self._our_alliance),
            "plan": self._plan,
            "last_result": self._last_result,
        }
        if self._wing is not None:
            payload = self._wing_payload(state, payload, report)
        elif self._roster is not None and self._roster.roster().wings:
            payload["roster"] = _roster_rows(self._roster)
            payload["wing_summaries"] = _wing_summaries(
                state,
                self._our_alliance,
                self._roster,
                self._wing_plans,
            )
        if returned:
            payload["returned"] = returned
        self._files.write_json(REQUEST_FILE, payload)
        self._log.append(
            self._tagged(
                {
                    "kind": "request",
                    "id": state.tick,
                    "tick": state.tick,
                    "report_size": len(report),
                }
            )
        )

    def _commander_report(self, state: BattleState, now: float) -> str:
        self._note_reflexes(state)
        owned = self._owned_indexes()
        full = self._want_full(owned)
        only_units = None if self._wing is None else set(owned)
        include_enemies = self._wing is None
        idle = self._idle_watch.observe(state, self._our_alliance, self._squared)
        self._idle_ids = idle
        battle = self._battle_watch.observe(state, self._our_alliance)
        situation = situation_line(
            state,
            self._our_alliance,
            timeout_winner=self._timeout_winner,
            our_side=self._our_side,
            time_cap_s=self._time_cap_s,
            elapsed_s=self._elapsed_s(now),
        )
        opportunities = opportunities_line(
            state, self._our_alliance, self._enemy_men, situation=situation
        )
        self._enemy_men.append((state.tick, enemy_men_snapshot(state, self._our_alliance)))
        self._enemy_men = [item for item in self._enemy_men if state.tick - item[0] <= 40]
        if full or self._last_state is None or self._last_request_id is None:
            report = build_report(
                state,
                self._our_alliance,
                self._abilities,
                only_units=only_units,
                include_enemies=include_enemies,
                idle=idle,
                battle=battle,
                cavalry=cavalry_report(state, self._our_alliance, self._cavalry),
                guns=self._guns_text(state),
                join=join_report(state, self._our_alliance, self._join_tracks),
                advance=self._advance_text(),
                line=self._line_text(state),
                enemy_front=self._enemy_front_text(state),
                situation=situation,
                opportunities=opportunities,
            )
            kind = "report: full"
        else:
            report = build_change_report(
                state,
                self._last_state,
                self._our_alliance,
                self._abilities,
                only_units=only_units,
                include_enemies=include_enemies,
                squared=self._squared,
                previous_squared=self._last_squared,
                idle=idle,
                battle=battle,
                cavalry=cavalry_report(state, self._our_alliance, self._cavalry),
                guns=self._guns_text(state),
                join=join_report(state, self._our_alliance, self._join_tracks),
                advance=self._advance_text(),
                line=self._line_text(state),
                enemy_front=self._enemy_front_text(state),
                situation=situation,
                opportunities=opportunities,
            )
            kind = f"report: changes since request {self._last_request_id}"
        self._request_count += 1
        self._last_request_id = state.tick
        self._last_state = state
        self._last_owned = owned
        self._last_squared = set(self._squared)
        self._force_full = False
        return label_report(report, kind)

    def _owned_indexes(self) -> frozenset[int]:
        if self._wing is None or self._roster is None:
            return frozenset()
        return frozenset(self._roster.roster().units_of(self._wing))

    def _want_full(self, owned: frozenset[int]) -> bool:
        if self._last_state is None or self._force_full:
            return True
        if self._wing is not None and self._last_owned != owned:
            return True
        return (self._request_count + 1) % self._full_every == 0

    def _note_reflexes(self, state: BattleState) -> None:
        for reflex in state.reflexes:
            if reflex.action is ReflexKind.square:
                self._squared.add(reflex.unit)
            elif reflex.action is ReflexKind.unsquare:
                self._squared.discard(reflex.unit)
            action = str(reflex.action)
            key = (state.tick, reflex.unit, action)
            if key in self._logged_reflexes:
                continue
            self._logged_reflexes.add(key)
            self._log.append(
                self._tagged(
                    {
                        "kind": "reflex",
                        "tick": state.tick,
                        "unit": reflex.unit,
                        "action": action,
                    }
                )
            )

    def _note_square_orders(self, orders: Sequence[OrderIntent]) -> None:
        for order in orders:
            if isinstance(order, AbilityIntent) and order.name == "square_formation":
                if order.unit in self._squared:
                    self._squared.discard(order.unit)
                else:
                    self._squared.add(order.unit)
            elif isinstance(order, (MoveIntent, GroupMoveIntent, HaltIntent, AttackIntent)):
                for unit in intent_units(order):
                    self._squared.discard(unit)

    def _wing_payload(
        self,
        state: BattleState,
        payload: dict[str, object],
        report: str,
    ) -> dict[str, object]:
        assert self._roster is not None and self._wing is not None
        roster = self._roster.roster()
        owned = set(roster.units_of(self._wing))
        ours = payload["our_units"]
        assert isinstance(ours, list)
        return {
            "request_id": payload["request_id"],
            "written_at": payload["written_at"],
            "battle_over": payload["battle_over"],
            "wing": self._wing,
            "intent": roster.intent_of(self._wing),
            "report": report,
            "summary": summarize_others(
                state,
                self._our_alliance,
                skip=owned,
                owner_of=roster.owner,
            ),
            "neighbours": neighbour_edges(roster, state, self._wing, self._our_alliance),
            "our_units": [index for index in ours if index in owned],
            "enemy_units": payload["enemy_units"],
            "plan": payload["plan"],
            "last_result": payload["last_result"],
        }

    def _take_decision(self, state: BattleState) -> Decision | None:
        try:
            text = self._files.read_decision()
        except FileNotFoundError:
            return None
        except UnicodeDecodeError:
            self._files.move_decision(self._log.archive_path(None, self._wing))
            return self._unreadable("decision.json could not be read: not utf-8", None)
        except OSError as exc:
            self._files.move_decision(self._log.archive_path(None, self._wing))
            detail = exc.strerror or "could not read the file"
            return self._unreadable(f"decision.json could not be read: {detail}", None)
        if text is None:
            return None
        request_id = _peek_request_id(text)
        self._files.move_decision(self._log.archive_path(request_id, self._wing))
        parsed, reason = _parse(text)
        if parsed is None:
            return self._unreadable(reason, request_id)
        if self._battle_over:
            return self._refuse(parsed, "battle is over", "commander: battle over")
        age = (state.tick - parsed.request_id) * SCRIPT_TICK_S
        if age > self._max_age_s:
            stale = (
                f"stale: request {parsed.request_id} is {_num(age)} s behind the battle "
                f"(limit {_num(self._max_age_s)} s)"
            )
            return self._refuse(parsed, stale, "commander: stale decision")
        return self._accept(parsed, state)

    def _accept(self, parsed: CommanderDecision, state: BattleState) -> Decision:
        self._assault_holding = set()
        self._join_holding = join_holding(state, self._our_alliance, self._join_tracks)
        self._observe_contact(state)
        self._line_log = {}
        self._side_text = None
        self._forward_units = set()
        owners = self._roster.owners() if self._wing is not None and self._roster else None
        model_orders, line_orders, line_commands = _split_line(parsed.orders)
        held = held_line_units(self._line_front, model_orders)
        held_ids = {id(order) for order in held}
        model_orders = [order for order in model_orders if id(order) not in held_ids]
        spoken_orders = list(model_orders)
        model_orders, self._repeat_notes = drop_repeat_toggles(model_orders, self._toggles)
        checked = self._validator.validate(
            state,
            self._our_alliance,
            model_orders,
            owner=self._wing,
            owners=owners,
            squared=self._squared,
            hold_fighting=True,
        )
        sender = "general" if self._wing is None else self._wing
        rejected = [
            {"order": _order_json(item.intent), "reason": item.reason} for item in checked.rejected
        ]
        rejected.extend(
            {
                "order": _order_json(order),
                "reason": FLANKING_OFF,
            }
            for order in held
            if isinstance(order, (MoveIntent, AttackIntent, HaltIntent))
        )
        applied: list[AssignOrder | IntentOrder] = []
        if self._roster is None:
            rejected.extend(
                {"order": _order_json(command), "reason": "no roster"}
                for command in parsed.commands
            )
        else:
            commands = self._validator.validate_commands(
                state,
                self._our_alliance,
                parsed.commands,
                sender=sender,
            )
            applied = self._apply_commands(commands.accepted)
            if any(isinstance(command, AssignOrder) for command in applied):
                self._force_full = True
            rejected.extend(
                {"order": _order_json(item.order), "reason": item.reason}
                for item in commands.rejected
            )
        accepted = list(checked.accepted)
        marching = self._line_march.active()
        line_accepted, line_rejected = self._expand_line(
            state,
            accepted,
            spoken_orders,
            line_orders,
            owners,
        )
        accepted.extend(line_accepted)
        rejected.extend(line_rejected)
        command_accepted, command_rejected = self._expand_line_commands(
            state,
            accepted,
            line_orders,
            line_commands,
            owners,
        )
        accepted.extend(command_accepted)
        rejected.extend(command_rejected)
        follow_accepted, follow_rejected = self._follow_line_attack(
            state,
            accepted,
            spoken_orders,
            line_orders,
            line_commands,
            owners,
        )
        accepted.extend(follow_accepted)
        rejected.extend(follow_rejected)
        advance_accepted, advance_rejected = self._advance_line(
            state,
            accepted,
            spoken_orders,
            line_orders,
            line_commands,
            owners,
        )
        accepted.extend(advance_accepted)
        rejected.extend(advance_rejected)
        halt_accepted, halt_rejected = self._line_halt_step(state, owners)
        if halt_accepted:
            halted = {unit for order in halt_accepted for unit in intent_units(order)}
            accepted = _without_moved(accepted, halted)
            line_accepted = _without_moved(line_accepted, halted)
            command_accepted = _without_moved(command_accepted, halted)
            follow_accepted = _without_moved(follow_accepted, halted)
            advance_accepted = _without_moved(advance_accepted, halted)
        accepted.extend(halt_accepted)
        rejected.extend(halt_rejected)
        march_accepted, march_rejected = self._line_march_step(
            state,
            accepted,
            spoken_orders,
            owners,
            already_marching=marching and not line_orders and not line_commands,
        )
        accepted.extend(march_accepted)
        rejected.extend(march_rejected)
        gun_accepted, gun_rejected = self._gun_assault(state, accepted, owners)
        accepted.extend(gun_accepted)
        rejected.extend(gun_rejected)
        position_accepted, position_rejected = self._gun_position(state, accepted, owners)
        accepted.extend(position_accepted)
        rejected.extend(position_rejected)
        cavalry_accepted, cavalry_rejected = self._cavalry_step(state, accepted, owners)
        accepted.extend(cavalry_accepted)
        rejected.extend(cavalry_rejected)
        withdraw_accepted, withdraw_rejected = self._withdraw(state, accepted, owners)
        accepted.extend(withdraw_accepted)
        rejected.extend(withdraw_rejected)
        spot_accepted, spot_rejected = self._skirmish_spot(state, accepted, owners)
        accepted.extend(spot_accepted)
        rejected.extend(spot_rejected)
        auto_accepted, auto_rejected = self._auto_engage(state, accepted, owners)
        accepted.extend(auto_accepted)
        rejected.extend(auto_rejected)
        join_accepted, join_rejected = self._join_fight(state, accepted, owners)
        accepted.extend(join_accepted)
        rejected.extend(join_rejected)
        side_accepted, side_rejected = self._side_step(state, accepted, owners)
        accepted.extend(side_accepted)
        rejected.extend(side_rejected)
        if side_accepted:
            moved = {order.unit for order in side_accepted}
            accepted = [
                order
                for order in accepted
                if not (isinstance(order, HaltIntent) and order.unit in moved)
            ]
            halt_accepted = [
                order
                for order in halt_accepted
                if not (isinstance(order, HaltIntent) and order.unit in moved)
            ]
        regroup_accepted, regroup_rejected = self._regroup(state, accepted, owners)
        accepted.extend(regroup_accepted)
        rejected.extend(regroup_rejected)
        start_accepted, start_rejected = self._skirmish_start(
            state, accepted, owners, spoken_orders
        )
        accepted.extend(start_accepted)
        rejected.extend(start_rejected)
        light_accepted, light_rejected = self._light_start(state, accepted, owners)
        accepted.extend(light_accepted)
        rejected.extend(light_rejected)
        accepted, swapped = _apply_run_near_enemy(state, self._our_alliance, accepted)
        self._line_log = {
            id(swapped[old_id]): extra
            for old_id, extra in self._line_log.items()
            if old_id in swapped
        }
        auto_accepted = _remap(auto_accepted, swapped)
        join_accepted = _remap(join_accepted, swapped)
        side_accepted = _remap(side_accepted, swapped)
        line_accepted = _remap(line_accepted, swapped)
        command_accepted = _remap(command_accepted, swapped)
        follow_accepted = _remap(follow_accepted, swapped)
        advance_accepted = _remap(advance_accepted, swapped)
        advance_accepted = _keep_walk(advance_accepted)
        accepted = _replace_orders(accepted, advance_accepted)
        gun_accepted = _remap(gun_accepted, swapped)
        position_accepted = _remap(position_accepted, swapped)
        cavalry_accepted = _remap(cavalry_accepted, swapped)
        withdraw_accepted = _remap(withdraw_accepted, swapped)
        spot_accepted = _remap(spot_accepted, swapped)
        regroup_accepted = _remap(regroup_accepted, swapped)
        halt_accepted = _remap(halt_accepted, swapped)
        march_accepted = _remap(march_accepted, swapped)
        march_accepted = _keep_walk(march_accepted)
        accepted = _replace_orders(accepted, march_accepted)
        start_accepted = _remap(start_accepted, swapped)
        light_accepted = _remap(light_accepted, swapped)
        seconds = self._seconds_since(parsed.request_id)
        self._plan = parsed.plan
        self._silence_from = self._clock()
        self._keep_noted = False
        self._remember(accepted)
        self._toggles.note_orders(accepted)
        self._note_square_orders(accepted)
        for order in accepted:
            for unit in intent_units(order):
                self._idle_watch.note_order(unit, self._our_alliance)
        auto_ids = {id(order) for order in auto_accepted}
        join_ids = {id(order) for order in join_accepted}
        forward_ids = {
            id(order)
            for order in side_accepted
            if isinstance(order, MoveIntent) and order.unit in self._forward_units
        }
        side_ids = {id(order) for order in side_accepted} - forward_ids
        line_ids = {id(order) for order in line_accepted}
        command_ids = {id(order) for order in command_accepted}
        follow_ids = {id(order) for order in follow_accepted}
        advance_ids = {id(order) for order in advance_accepted}
        gun_ids = {id(order) for order in gun_accepted}
        position_ids = {id(order) for order in position_accepted}
        cavalry_ids = {id(order) for order in cavalry_accepted}
        withdraw_ids = {id(order) for order in withdraw_accepted}
        spot_ids = {id(order) for order in spot_accepted}
        regroup_ids = {id(order) for order in regroup_accepted}
        halt_ids = {id(order) for order in halt_accepted}
        march_ids = {id(order) for order in march_accepted}
        start_ids = {id(order) for order in start_accepted}
        light_ids = {id(order) for order in light_accepted}
        logged = [_order_json(order) for order in applied] + [
            _logged_order(
                order,
                mark=_mark(
                    order,
                    auto_ids,
                    join_ids,
                    side_ids,
                    forward_ids,
                    line_ids,
                    command_ids,
                    follow_ids,
                    advance_ids,
                    gun_ids,
                    position_ids,
                    cavalry_ids,
                    withdraw_ids,
                    spot_ids,
                    regroup_ids,
                    halt_ids,
                    march_ids,
                    start_ids,
                    light_ids,
                ),
                extra=self._line_log.get(id(order)),
            )
            for order in accepted
        ]
        self._remember_men(state)
        self._record(
            parsed.request_id,
            parsed.plan,
            logged,
            rejected,
            seconds,
            notes=self._repeat_notes,
        )
        self._repeat_notes = []
        return Decision(
            orders=accepted,
            plan=parsed.plan,
            note=_note(parsed.plan, accepted, rejected, commands=bool(applied)),
        )

    def _auto_engage(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[MoveIntent], list[dict[str, object]]]:
        """Walk idle infantry to musket range when the model left them standing."""
        if not auto_engage_enabled():
            return [], []
        moved = self._taken(accepted)
        moved.update(self._line_front.withdrawn)
        if self._line_march.active():
            moved.update(self._line_march.units)
        proposed = auto_engage_orders(
            state,
            self._our_alliance,
            self._idle_ids,
            self._squared,
            moved,
            owned=self._auto_engage_owned(state),
            skip=self._line_ids(state),
        )
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        proposed_units = {order.unit for order in proposed}
        auto_accepted = [
            order
            for order in extra.accepted
            if isinstance(order, MoveIntent) and order.unit in proposed_units
        ]
        auto_rejected = [
            {
                "order": _order_json(item.intent, mark=AUTO_ENGAGE_MARK),
                "reason": f"{AUTO_ENGAGE_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if isinstance(item.intent, MoveIntent) and item.intent in proposed
        ]
        return auto_accepted, auto_rejected

    def _join_fight(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[MoveIntent], list[dict[str, object]]]:
        """Run idle line infantry into a fight on another part of the line."""
        if self._wing is not None:
            return [], []
        now_s = state.tick * SCRIPT_TICK_S
        ordered = self._taken(accepted)
        ordered.difference_update(self._join_holding)
        moving = {
            unit
            for order in accepted
            if isinstance(
                order,
                (MoveIntent, GroupMoveIntent, HaltIntent, AttackIntent, ReleaseIntent),
            )
            for unit in intent_units(order)
        }
        if self._line_march.active():
            ordered.update(self._line_march.units)
        else:
            ordered.difference_update(set(self._line_march.units) - moving)
        proposed, holding = join_fight_orders(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            ordered=ordered,
            owned=self._auto_engage_owned(state),
            squared=self._squared,
            memory=self._join_tracks,
            now_s=now_s,
            skip=self._line_ids(state),
        )
        self._join_holding = holding
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        join_accepted = [
            order for order in extra.accepted if isinstance(order, MoveIntent) and order in proposed
        ]
        join_rejected = [
            {
                "order": _order_json(item.intent, mark=JOIN_MARK),
                "reason": f"{JOIN_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if isinstance(item.intent, MoveIntent) and item.intent in proposed
        ]
        return join_accepted, join_rejected

    def _side_step(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[MoveIntent], list[dict[str, object]]]:
        """Move free line units beside the fight. Fighting units stay.

        While the enemy is closing, or has held for less than 15 s, send nothing.
        """
        if self._wing is not None:
            return [], []
        fighting, free = split_line_contact(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
        )
        if not free or (not fighting and not self._contact.had_contact):
            self._side_text = None
            return [], []
        if self._line_blocked(state):
            self._side_text = None
            self._forward_units = set()
            return [], []
        ordered = {
            unit
            for order in accepted
            if isinstance(
                order,
                (MoveIntent, GroupMoveIntent, AttackIntent, ReleaseIntent),
            )
            for unit in intent_units(order)
        }
        ordered.update(self._assault_holding)
        destinations = _destinations(accepted)
        facing = contact_facing(
            self._line_front,
            self._line_march.angle if self._line_march.active() else None,
        )
        proposed, picks = side_spot_orders(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
            ordered=ordered,
            destinations=destinations,
            memory=self._side_tracks,
            now_s=state.tick * SCRIPT_TICK_S,
            facing=facing,
        )
        self._side_text = side_report(picks)
        self._forward_units = {pick.unit for pick in picks if pick.kind == "forward"}
        held = fighting_line_ids(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
        )
        proposed = [order for order in proposed if order.unit not in held]
        if not proposed:
            return [], []
        moving = {order.unit for order in proposed}
        accepted[:] = [
            order
            for order in accepted
            if not (isinstance(order, HaltIntent) and order.unit in moving)
        ]
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        kept = [
            order for order in extra.accepted if isinstance(order, MoveIntent) and order in proposed
        ]
        kept_units = {order.unit for order in kept}
        for order in proposed:
            if order.unit in kept_units:
                continue
            track = self._side_tracks.get(order.unit)
            if track is None:
                continue
            track.last_x = None
            track.last_z = None
            track.last_order_s = None
        refused = [
            {
                "order": _order_json(
                    item.intent,
                    mark=FORWARD_MARK if item.intent.unit in self._forward_units else SIDE_MARK,
                ),
                "reason": (
                    f"{FORWARD_MARK}: {item.reason}"
                    if item.intent.unit in self._forward_units
                    else f"{SIDE_MARK}: {item.reason}"
                ),
            }
            for item in extra.rejected
            if isinstance(item.intent, MoveIntent) and item.intent in proposed
        ]
        return kept, refused

    def _line_ids(self, state: BattleState) -> set[int]:
        return line_unit_ids(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
        )

    def _regroup(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[OrderIntent], list[dict[str, object]]]:
        """Turn or close up idle line infantry after the general's own orders."""
        if self._wing is not None:
            return [], []
        ordered = self._taken(accepted, movement_only=False)
        now_s = state.tick * SCRIPT_TICK_S
        grouped = self._line_march.active() or bool(self._line_march.left)
        if grouped:
            ordered -= set(self._line_march.units)
        fighting, _free = split_line_contact(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
        )
        if fighting:
            return [], []
        if self._line_blocked(state):
            return [], []
        if grouped and self._contact.reform_blocked(self._clock()):
            return [], []
        proposed_moves = regroup_orders(
            state,
            self._our_alliance,
            abilities=self._abilities,
            squared=self._squared,
            ordered=ordered,
            owned=self._auto_engage_owned(state),
            cooldown_until=self._regroup_until,
            lost_men=self._lost_men(state),
            now_s=now_s,
            front=self._line_front,
        )
        line = line_from_front(self._line_front)
        proposed: list[OrderIntent]
        already_grouped = any(isinstance(order, GroupMoveIntent) for order in accepted)
        if grouped and line is not None:
            proposed = (
                []
                if already_grouped
                else self._regroup_grouped(state, proposed_moves, line, now_s, ordered)
            )
        elif line is None:
            proposed = list(proposed_moves)
        else:
            proposed = self._maybe_march_row(
                state,
                proposed_moves,
                line,
                far_m=MARCH_LONG_M,
                now_s=now_s,
                skip=ordered,
            )
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        regroup_accepted = [order for order in extra.accepted if order in proposed]
        until = now_s + REGROUP_COOLDOWN_S
        for order in regroup_accepted:
            for unit in intent_units(order):
                self._regroup_until[unit] = until
        regroup_rejected = [
            {
                "order": _order_json(item.intent, mark=REGROUP_MARK),
                "reason": f"{REGROUP_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if item.intent in proposed
        ]
        return regroup_accepted, regroup_rejected

    def _regroup_grouped(
        self,
        state: BattleState,
        proposed_moves: list[MoveIntent],
        line: LineIntent,
        now_s: float,
        ordered: set[int],
    ) -> list[OrderIntent]:
        """Re-send one group for the whole row, including units that rejoined."""
        rejoined = [
            unit
            for unit in eligible_row_units(
                state,
                self._our_alliance,
                self._line_front,
                squared=self._squared,
                skip=ordered,
            )
            if unit in self._line_march.left
        ]
        row = eligible_row_units(
            state,
            self._our_alliance,
            self._line_front,
            squared=self._squared,
            skip=ordered,
        )
        if len(row) < 2:
            return []
        if not proposed_moves and not rejoined and set(row) == set(self._line_march.units):
            return []
        angle = line_row_facing(state, self._our_alliance, self._line_front)
        group = group_march(row, line, angle)
        if group is None:
            return []
        self._line_march.start(
            row,
            started_s=now_s,
            x_center=line.x_center,
            z=line.z,
            spacing=line.spacing,
            angle=angle,
        )
        return [group]

    def _lost_men(self, state: BattleState) -> set[int]:
        current = {
            unit.index: unit.men
            for unit in state.units
            if unit.alliance == self._our_alliance and unit.army == 1
        }
        lost: set[int] = set()
        for snapshot in self._men_history:
            for index, men in current.items():
                previous = snapshot.get(index)
                if previous is not None and men < previous:
                    lost.add(index)
        return lost

    def _remember_men(self, state: BattleState) -> None:
        snapshot = {
            unit.index: unit.men
            for unit in state.units
            if unit.alliance == self._our_alliance and unit.army == 1
        }
        self._men_history.append(snapshot)
        self._men_history = self._men_history[-2:]

    def _expand_line(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        model_orders: list[OrderIntent],
        line_orders: list[LineIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[OrderIntent], list[dict[str, object]]]:
        """Turn the general's line order into marked walk moves."""
        if not line_orders:
            return [], []
        rejected: list[dict[str, object]] = []
        if self._wing is not None:
            rejected.extend(
                {
                    "order": _order_json(line),
                    "reason": "only the general can form a line",
                }
                for line in line_orders
            )
            return [], rejected
        line = line_orders[0]
        rejected.extend(
            {"order": _order_json(extra), "reason": "only one line order"}
            for extra in line_orders[1:]
        )
        problem = line_problem(line, DEFAULT_MAX_COORD_M)
        if problem is not None:
            rejected.append({"order": _order_json(line), "reason": problem})
            return [], rejected
        current = our_front_point(state, self._our_alliance, self._line_front)
        first_line = not self._line_front.has_template()
        if first_line:
            line, ahead_note = clamp_first_line_ahead(
                state,
                self._our_alliance,
                line,
                current=current,
            )
            if ahead_note is not None:
                self._repeat_notes.append(ahead_note)
        line, stop_note = clamp_line_short(
            state,
            self._our_alliance,
            line,
            current=current,
        )
        if stop_note is not None:
            self._repeat_notes.append(stop_note)
        if first_line and self._closing_now(state):
            line = LineIntent(z=current[1], x_center=current[0], spacing=line.spacing)
            self._repeat_notes.append(ENEMY_CLOSING)
        self._line_front.remember_line(state, self._our_alliance, line, self._abilities)
        named = {unit for order in model_orders for unit in intent_units(order)}
        placed = {
            unit
            for order in model_orders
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
                skip=self._join_holding,
            )
            if move.unit not in placed and move.unit not in self._join_holding
        ]
        proposed = self._maybe_march_row(
            state,
            proposed,
            line,
            far_m=LINE_SLOT_M,
            now_s=state.tick * SCRIPT_TICK_S,
            skip=placed | self._join_holding,
        )
        proposed.extend(skirmish_on_orders(state, self._our_alliance, self._abilities, skip=named))
        if not proposed:
            return [], rejected
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        line_accepted = [order for order in extra.accepted if order in proposed]
        rejected.extend(
            {
                "order": _order_json(item.intent, mark=LINE_MARK),
                "reason": f"{LINE_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if item.intent in proposed
        )
        return line_accepted, rejected

    def _expand_line_commands(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        line_orders: list[LineIntent],
        line_commands: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[OrderIntent], list[dict[str, object]]]:
        """Turn advance, attack, shift, wheel, detach and rejoin into one group move."""
        if not line_commands:
            return [], []
        rejected: list[dict[str, object]] = []
        if self._wing is not None:
            rejected.extend(
                {
                    "order": _order_json(command),
                    "reason": "only the general can form a line",
                }
                for command in line_commands
            )
            return [], rejected
        proposed: list[OrderIntent] = []
        kept_commands: list[OrderIntent] = []
        for command in line_commands:
            if isinstance(
                command,
                (LineShiftIntent, LineWheelIntent, DetachIntent, RejoinIntent),
            ):
                rejected.append({"order": _order_json(command), "reason": FLANKING_OFF})
                continue
            kept_commands.append(command)
        line_commands = kept_commands
        if not line_commands:
            return [], rejected
        movers = [
            command
            for command in line_commands
            if isinstance(
                command,
                (LineAdvanceIntent, LineAttackIntent, LineShiftIntent, LineWheelIntent),
            )
        ]
        extras = [
            command
            for command in line_commands
            if isinstance(command, (DetachIntent, RejoinIntent))
        ]
        if line_orders and movers:
            rejected.extend(
                {"order": _order_json(command), "reason": "only one line order"}
                for command in movers
            )
            movers = []
        if len(movers) > 1:
            rejected.extend(
                {"order": _order_json(command), "reason": "only one line order"}
                for command in movers[1:]
            )
            movers = movers[:1]
        fighting, free = split_line_contact(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
        )
        partial = bool(fighting) and bool(free)
        if movers and self._line_blocked(state):
            kept_movers: list[OrderIntent] = []
            for command in movers:
                if isinstance(command, (LineAdvanceIntent, LineAttackIntent)):
                    rejected.append({"order": _order_json(command), "reason": ENEMY_CLOSING})
                else:
                    kept_movers.append(command)
            movers = kept_movers
        if movers and fighting and not free:
            rejected.extend(
                {"order": _order_json(command), "reason": LINE_FIGHTING} for command in movers
            )
            movers = []
        elif movers and fighting:
            kept_movers: list[OrderIntent] = []
            for command in movers:
                if isinstance(command, (LineAdvanceIntent, LineAttackIntent)):
                    kept_movers.append(command)
                else:
                    rejected.append({"order": _order_json(command), "reason": LINE_FIGHTING})
            movers = kept_movers
        foes = threat_foes(state, self._our_alliance)
        ours = {
            unit.index: unit
            for unit in state.units
            if unit.alliance == self._our_alliance and unit.army == 1
        }
        kept_extras: list[OrderIntent] = []
        for command in extras:
            if isinstance(command, DetachIntent):
                unit = ours.get(command.unit)
                if unit is not None and unit_in_combat(unit, foes):
                    rejected.append(
                        {"order": _order_json(command), "reason": fighting_reason(command.unit)}
                    )
                    continue
            kept_extras.append(command)
        extras = kept_extras
        for command in extras:
            problem = self._apply_detach_or_rejoin(command)
            if problem is not None:
                rejected.append({"order": _order_json(command), "reason": problem})
        pose: tuple[float, float, float, float] | None = None
        mark = LINE_MARCH_MARK
        extra_log: dict[str, object] = {}
        if movers:
            command = movers[0]
            problem = line_command_problem(self._line_front)
            if problem is not None:
                rejected.append({"order": _order_json(command), "reason": problem})
            elif partial and isinstance(command, (LineAdvanceIntent, LineAttackIntent)):
                return self._close_up_while_fighting(
                    state,
                    command,
                    accepted,
                    owners,
                    rejected,
                    fighting,
                    free,
                )
            else:
                built = self._pose_for_command(state, command)
                if isinstance(built, str):
                    rejected.append({"order": _order_json(command), "reason": built})
                else:
                    pose, mark, extra_log = built
        elif extras and self._line_front.has_template():
            last = extras[-1]
            mark = DETACH_MARK if isinstance(last, DetachIntent) else REJOIN_MARK
            extra_log = {"unit": last.unit}
            if any(isinstance(command, RejoinIntent) for command in extras):
                pose = (
                    self._line_front.x_center,
                    self._line_front.z or 0.0,
                    self._line_front.angle,
                    self._line_front.axis,
                )
            else:
                return self._halt_detached(state, accepted, extras, owners, rejected)
        if pose is None:
            return [], rejected
        self._line_front.set_pose(*pose)
        units = eligible_row_units(
            state,
            self._our_alliance,
            self._line_front,
            squared=self._squared,
        )
        run = bool(movers and getattr(movers[0], "run", False))
        order = group_for_pose(units, self._line_front, pose, run=run)
        if order is None:
            return [], rejected
        self._line_march.start(
            units if len(units) >= 2 else [],
            started_s=state.tick * SCRIPT_TICK_S,
            x_center=pose[0],
            z=pose[1],
            spacing=self._line_front.spacing,
            angle=pose[2],
        )
        proposed.append(order)
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        kept = [item for item in extra.accepted if item in proposed]
        for item in kept:
            logged = {"mark": mark, **extra_log}
            self._line_log[id(item)] = logged
        rejected.extend(
            {
                "order": _order_json(item.intent, mark=mark),
                "reason": f"{mark}: {item.reason}",
            }
            for item in extra.rejected
            if item.intent in proposed
        )
        return kept, rejected

    def _close_up_while_fighting(
        self,
        state: BattleState,
        command: OrderIntent,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
        rejected: list[dict[str, object]],
        fighting: Sequence,
        free: Sequence,
    ) -> tuple[list[OrderIntent], list[dict[str, object]]]:
        """Walk free units forward in lane. Fighting units stay. Never stay silent."""
        target = None
        advance_m = None
        mark = LINE_ADVANCE_MARK
        extra_log: dict[str, object] = {}
        if isinstance(command, LineAttackIntent):
            mark = LINE_ATTACK_MARK
            target = enemy_target(state, self._our_alliance, command.target)
            problem = attack_target_problem(target, command.target)
            if problem is not None or target is None:
                rejected.append(
                    {
                        "order": _order_json(command),
                        "reason": problem or f"target {command.target}: no such unit",
                    }
                )
                return [], rejected
            past = attack_past_infantry_problem(state, self._our_alliance, self._line_front, target)
            if past is not None:
                rejected.append({"order": _order_json(command), "reason": past})
                return [], rejected
            extra_log = {"target_id": f"a{target.alliance}.{target.army}.{target.index}"}
            self._line_front.attack_target = target.index
            self._line_front.attack_x = target.x
            self._line_front.attack_z = target.z
        elif isinstance(command, LineAdvanceIntent):
            advance_m = float(command.distance)
        facing = contact_facing(
            self._line_front,
            self._line_march.angle if self._line_march.active() else None,
        )
        busy = {
            unit
            for order in accepted
            if isinstance(
                order,
                (MoveIntent, GroupMoveIntent, AttackIntent, ReleaseIntent),
            )
            for unit in intent_units(order)
        }
        movers = [unit for unit in free if unit.index not in busy]
        proposed = lane_close_orders(
            state,
            self._our_alliance,
            self._line_front,
            movers,
            fighting,
            facing,
            reserved=_destinations(accepted),
            target=target,
            advance_m=advance_m,
        )
        if not proposed:
            rejected.append({"order": _order_json(command), "reason": NO_FREE_MOVE})
            return [], rejected
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        kept = [
            order for order in extra.accepted if isinstance(order, MoveIntent) and order in proposed
        ]
        if not kept:
            rejected.append({"order": _order_json(command), "reason": NO_FREE_MOVE})
            rejected.extend(
                {
                    "order": _order_json(item.intent, mark=mark),
                    "reason": f"{mark}: {item.reason}",
                }
                for item in extra.rejected
                if isinstance(item.intent, MoveIntent) and item.intent in proposed
            )
            return [], rejected
        for item in kept:
            self._line_log[id(item)] = {"mark": mark, **extra_log}
        rejected.extend(
            {
                "order": _order_json(item.intent, mark=mark),
                "reason": f"{mark}: {item.reason}",
            }
            for item in extra.rejected
            if isinstance(item.intent, MoveIntent) and item.intent in proposed
        )
        moved = ", ".join(str(order.unit) for order in kept)
        self._repeat_notes.append(f"{command.action}: units {moved} move up; fighting units stay")
        return kept, rejected

    def _halt_detached(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        extras: list[OrderIntent],
        owners: dict[int, str] | None,
        rejected: list[dict[str, object]],
    ) -> tuple[list[OrderIntent], list[dict[str, object]]]:
        """Take detached units out of the group and leave the rest where they stand."""
        named = {unit for order in accepted for unit in intent_units(order)}
        proposed: list[OrderIntent] = []
        for command in extras:
            if not isinstance(command, DetachIntent):
                continue
            if command.unit not in self._line_front.detached:
                continue
            self._line_march.drop([command.unit])
            if command.unit not in named:
                proposed.append(HaltIntent(unit=command.unit))
        if not proposed:
            return [], rejected
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        kept = [item for item in extra.accepted if item in proposed]
        for item in kept:
            self._line_log[id(item)] = {"mark": DETACH_MARK, "unit": item.unit}
        rejected.extend(
            {
                "order": _order_json(item.intent, mark=DETACH_MARK),
                "reason": f"{DETACH_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if item.intent in proposed
        )
        return kept, rejected

    def _apply_detach_or_rejoin(self, command: OrderIntent) -> str | None:
        problem = line_command_problem(self._line_front)
        if problem is not None:
            return problem
        unit = command.unit if isinstance(command, (DetachIntent, RejoinIntent)) else 0
        if isinstance(command, DetachIntent):
            if unit not in self._line_front.slots:
                return f"unit {unit} is not in the line"
            if unit in self._line_front.detached:
                return f"unit {unit} is already detached"
            self._line_front.detached.add(unit)
            return None
        if unit not in self._line_front.detached:
            return f"unit {unit} is not detached"
        self._line_front.detached.discard(unit)
        return None

    def _pose_for_command(
        self,
        state: BattleState,
        command: OrderIntent,
    ) -> tuple[tuple[float, float, float, float], str, dict[str, object]] | str:
        if isinstance(command, LineAdvanceIntent):
            self._line_front.clear_attack()
            pose, stop_note = clamp_pose_short(
                state,
                self._our_alliance,
                advance_pose(self._line_front, command.distance),
                spacing=self._line_front.spacing,
                current=(self._line_front.x_center, self._line_front.z or 0.0),
            )
            if stop_note is not None:
                self._repeat_notes.append(stop_note)
            return (
                pose,
                LINE_ADVANCE_MARK,
                {"distance": command.distance},
            )
        if isinstance(command, LineShiftIntent):
            self._line_front.clear_attack()
            return (
                shift_pose(self._line_front, command.dx),
                LINE_SHIFT_MARK,
                {"dx": command.dx},
            )
        if isinstance(command, LineWheelIntent):
            self._line_front.clear_attack()
            return (
                wheel_pose(self._line_front, command.end, command.angle),
                LINE_WHEEL_MARK,
                {"end": command.end, "angle": command.angle},
            )
        if isinstance(command, LineAttackIntent):
            target = enemy_target(state, self._our_alliance, command.target)
            problem = attack_target_problem(target, command.target)
            if problem is not None or target is None:
                return problem or f"target {command.target}: no such unit"
            past = attack_past_infantry_problem(state, self._our_alliance, self._line_front, target)
            if past is not None:
                return past
            pose = attack_pose(self._line_front, target)
            self._line_front.attack_target = target.index
            self._line_front.attack_x = target.x
            self._line_front.attack_z = target.z
            label = f"a{target.alliance}.{target.army}.{target.index}"
            return (pose, LINE_ATTACK_MARK, {"target_id": label})
        return "only one line order"

    def _follow_line_attack(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        model_orders: list[OrderIntent],
        line_orders: list[LineIntent],
        line_commands: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[OrderIntent], list[dict[str, object]]]:
        """Keep the line 85 m from a moving attack target."""
        if self._wing is not None or self._line_front.attack_target is None:
            return [], []
        if line_in_contact(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
        ):
            return [], []
        if self._line_blocked(state):
            return [], []
        if line_orders or any(
            isinstance(
                command,
                (LineAdvanceIntent, LineAttackIntent, LineShiftIntent, LineWheelIntent),
            )
            for command in line_commands
        ):
            return [], []
        if any(
            isinstance(
                order, (MoveIntent, AttackIntent, HaltIntent, ReleaseIntent, GroupMoveIntent)
            )
            for order in model_orders
        ):
            self._line_front.clear_attack()
            return [], []
        followed = follow_attack(
            state,
            self._our_alliance,
            self._line_front,
        )
        if followed is None:
            return [], []
        pose, target = followed
        self._line_front.set_pose(*pose)
        self._line_front.attack_x = target.x
        self._line_front.attack_z = target.z
        units = eligible_row_units(
            state,
            self._our_alliance,
            self._line_front,
            squared=self._squared,
        )
        order = group_for_pose(units, self._line_front, pose)
        if order is None:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, order],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        kept = [item for item in extra.accepted if item == order]
        label = f"a{target.alliance}.{target.army}.{target.index}"
        for item in kept:
            self._line_log[id(item)] = {"mark": LINE_ATTACK_MARK, "target_id": label}
        refused = [
            {
                "order": _order_json(item.intent, mark=LINE_ATTACK_MARK),
                "reason": f"{LINE_ATTACK_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if item.intent == order
        ]
        return kept, refused

    def _advance_line(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        model_orders: list[OrderIntent],
        line_orders: list[LineIntent],
        line_commands: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[OrderIntent], list[dict[str, object]]]:
        """Walk the row 60 m toward the enemy when this battle must attack."""
        if self._wing is not None:
            self._advance.note = "off"
            return [], []
        if self._line_front.attack_target is not None:
            return [], []
        if self._line_blocked(state):
            self._advance.note = "holding (enemy closing)"
            return [], []
        now_s = state.tick * SCRIPT_TICK_S
        line = plan_advance(
            state,
            self._our_alliance,
            self._line_front,
            self._advance,
            enabled=self._must_attack,
            squared=self._squared,
            general_holds=general_holds_infantry(
                model_orders,
                [*line_orders, *line_commands],
                state,
                self._our_alliance,
            ),
            now_s=now_s,
        )
        if line is None:
            return [], []
        problem = line_problem(line, DEFAULT_MAX_COORD_M)
        if problem is not None:
            return [], [{"order": _order_json(line, mark=ADVANCE_MARK), "reason": problem}]
        detached = set(self._line_front.detached)
        angle = self._line_front.angle
        axis = self._line_front.axis
        self._line_front.remember_line(state, self._our_alliance, line, self._abilities)
        self._line_front.detached = detached & set(self._line_front.slots)
        self._line_front.angle = angle
        self._line_front.axis = axis
        named = {unit for order in model_orders for unit in intent_units(order)}
        placed = {
            unit
            for order in model_orders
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
                skip=self._join_holding,
            )
            if move.unit not in placed and move.unit not in self._join_holding
        ]
        row_walks = row_moves_of(
            [order for order in proposed if isinstance(order, MoveIntent)],
            self._line_front,
        )
        proposed = self._maybe_march_row(
            state,
            proposed,
            line,
            far_m=MARCH_LONG_M,
            now_s=now_s,
            force_group=self._line_march.active() or len(row_walks) >= 2,
            skip=placed | self._join_holding,
        )
        proposed.extend(skirmish_on_orders(state, self._our_alliance, self._abilities, skip=named))
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        kept = [order for order in extra.accepted if order in proposed]
        refused = [
            {
                "order": _order_json(item.intent, mark=ADVANCE_MARK),
                "reason": f"{ADVANCE_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if item.intent in proposed
        ]
        return kept, refused

    def _elapsed_s(self, now: float) -> float:
        """Real seconds since the first commander request. Phase is not in the state."""
        if self._battle_started_s is None:
            return 0.0
        return max(now - self._battle_started_s, 0.0)

    def _advance_text(self) -> str | None:
        if self._wing is not None:
            return None
        if not self._must_attack:
            return "off"
        return self._advance.note

    def _line_text(self, state: BattleState) -> str | None:
        if self._wing is not None:
            return None
        facing = self._line_march.angle if self._line_march.active() else self._line_front.angle
        formed = arrived(
            state,
            self._our_alliance,
            self._line_front,
            self._line_march.units,
            facing=facing,
        )
        marching = self._line_march.active() and not formed
        contact = self._contact.report_state(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
            now_s=self._clock(),
        )
        return line_report(
            state,
            self._our_alliance,
            self._line_front,
            formed=formed or (self._line_front.has_template() and not marching),
            marching=marching,
            contact=contact,
            side=self._side_text,
        )

    def _observe_contact(self, state: BattleState) -> None:
        self._contact.observe(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
            now_s=self._clock(),
            game_s=state.tick * SCRIPT_TICK_S,
        )

    def _game_s(self, state: BattleState) -> float:
        return state.tick * SCRIPT_TICK_S

    def _closing_now(self, state: BattleState) -> bool:
        return self._contact.closing_within(
            state,
            self._our_alliance,
            self._line_front,
            self._game_s(state),
        )

    def _line_blocked(self, state: BattleState) -> bool:
        if self._wing is not None:
            return False
        return self._contact.line_orders_blocked(
            state,
            self._our_alliance,
            self._line_front,
            self._game_s(state),
        )

    def _enemy_front_text(self, state: BattleState) -> str | None:
        if self._wing is not None:
            return None
        return self._contact.enemy_front_text(
            state,
            self._our_alliance,
            self._line_front,
            now_s=self._game_s(state),
        )

    def _line_halt_step(
        self,
        state: BattleState,
        owners: dict[int, str] | None,
    ) -> tuple[list[OrderIntent], list[dict[str, object]]]:
        """Halt each marching line unit in place once when contact starts or the enemy closes."""
        if self._wing is not None:
            return [], []
        closing = self._closing_now(state) and (
            self._line_march.active() or self._line_front.attack_target is not None
        )
        contact_halt = False
        if not self._contact.halted and self._line_march.active():
            facing = self._line_march.angle
            formed = arrived(
                state,
                self._our_alliance,
                self._line_front,
                self._line_march.units,
                facing=facing,
            )
            contact_halt = (not formed) and line_in_contact(
                state,
                self._our_alliance,
                self._line_front,
                abilities=self._abilities,
                squared=self._squared,
            )
        if closing and self._contact.closing_halted:
            closing = False
        if not closing and not contact_halt:
            return [], []
        row = line_row_units(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
        )
        if not row:
            return [], []
        mark = LINE_CLOSE_MARK if closing else LINE_HALT_MARK
        proposed: list[OrderIntent] = [HaltIntent(unit=unit.index) for unit in row]
        extra = self._validator.validate(
            state,
            self._our_alliance,
            proposed,
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        kept = [order for order in extra.accepted if order in proposed]
        if kept:
            if contact_halt:
                self._contact.halted = True
            if closing:
                self._contact.closing_halted = True
                self._line_march.clear()
                self._line_front.clear_attack()
                self._repeat_notes.append(ENEMY_CLOSING)
            for item in kept:
                self._line_log[id(item)] = {"mark": mark}
        refused = [
            {
                "order": _order_json(item.intent, mark=mark),
                "reason": f"{mark}: {item.reason}",
            }
            for item in extra.rejected
            if item.intent in proposed
        ]
        return kept, refused

    def _maybe_march_row(
        self,
        state: BattleState,
        orders: list[OrderIntent],
        line: LineIntent,
        *,
        far_m: float,
        now_s: float,
        force_group: bool = False,
        skip: Collection[int] = (),
    ) -> list[OrderIntent]:
        """Replace a long row walk with one group march when two or more units are far."""
        moves = [order for order in orders if isinstance(order, MoveIntent)]
        rest = [order for order in orders if not isinstance(order, MoveIntent)]
        row = row_moves_of(moves, self._line_front)
        others = [move for move in moves if move not in row]
        far = far_row_units(
            state,
            self._our_alliance,
            self._line_front,
            row,
            far_m=far_m,
        )
        group_ids = eligible_row_units(
            state,
            self._our_alliance,
            self._line_front,
            squared=self._squared,
            skip=skip,
        )
        if not force_group and not line_needs_march(far):
            return [*moves, *rest]
        if force_group and len(group_ids) < 2:
            return [*moves, *rest]
        angle = line_row_facing(state, self._our_alliance, self._line_front)
        group = group_march(group_ids, line, angle)
        if group is None:
            return [*moves, *rest]
        self._line_march.start(
            group_ids,
            started_s=now_s,
            x_center=line.x_center,
            z=line.z,
            spacing=line.spacing,
            angle=angle,
        )
        return [group, *others, *rest]

    def _line_march_step(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        model_orders: list[OrderIntent],
        owners: dict[int, str] | None,
        *,
        already_marching: bool,
    ) -> tuple[list[OrderIntent], list[dict[str, object]]]:
        """Drop leavers and keep the rest of the row in one group."""
        if self._wing is not None or not already_marching or not self._line_march.active():
            return [], []
        if line_in_contact(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
        ):
            return [], []
        if self._line_blocked(state):
            return [], []
        if self._contact.reform_blocked(self._clock()):
            return [], []
        now_s = state.tick * SCRIPT_TICK_S
        general_moved = {
            unit
            for order in model_orders
            if isinstance(
                order, (MoveIntent, GroupMoveIntent, AttackIntent, HaltIntent, ReleaseIntent)
            )
            for unit in intent_units(order)
        }
        dropped = dropouts(
            state,
            self._our_alliance,
            self._line_march.units,
            squared=self._squared,
            ordered=general_moved,
        )
        remaining = [unit for unit in self._line_march.units if unit not in set(dropped)]
        held = fighting_line_ids(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
        )
        remaining = [unit for unit in remaining if unit not in held]
        proposed: list[OrderIntent] = []
        if dropped:
            self._line_march.drop(dropped)
            if len(remaining) < 2:
                self._line_march.units = list(remaining)
            else:
                line = line_from_front(self._line_front)
                angle = (
                    self._line_march.angle
                    if line is None
                    else line_row_facing(state, self._our_alliance, self._line_front)
                )
                group = None if line is None else group_march(remaining, line, angle)
                if group is None:
                    self._line_march.units = list(remaining)
                else:
                    proposed.append(group)
                    self._line_march.start(
                        remaining,
                        started_s=self._line_march.started_s or now_s,
                        x_center=self._line_march.x_center,
                        z=self._line_march.z,
                        spacing=self._line_march.spacing,
                        angle=angle,
                    )
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        kept = [order for order in extra.accepted if order in proposed]
        refused = [
            {
                "order": _order_json(
                    item.intent,
                    mark=LINE_MARCH_MARK,
                ),
                "reason": f"{LINE_MARCH_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if item.intent in proposed
        ]
        return kept, refused

    def _gun_assault(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[AttackIntent], list[dict[str, object]]]:
        """Attack enemy guns once their infantry is gone."""
        if self._wing is not None:
            return [], []
        now_s = state.tick * SCRIPT_TICK_S
        proposed, holding = gun_assault_orders(
            state,
            self._our_alliance,
            ordered=self._taken(accepted),
            owned=self._auto_engage_owned(state),
            squared=self._squared,
            memory=self._gun_tracks,
            now_s=now_s,
        )
        self._assault_holding = holding
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        gun_accepted = [order for order in extra.accepted if order in proposed]
        gun_rejected = [
            {
                "order": _order_json(item.intent, mark=GUN_ASSAULT_MARK),
                "reason": f"{GUN_ASSAULT_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if item.intent in proposed
        ]
        return gun_accepted, gun_rejected

    def _gun_position(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[OrderIntent], list[dict[str, object]]]:
        """Move our guns into range, then unlimber them and turn fire at will on."""
        if self._wing is not None:
            return [], []
        now_s = state.tick * SCRIPT_TICK_S
        blocked = (
            MoveIntent,
            GroupMoveIntent,
            AttackIntent,
            HaltIntent,
            ReleaseIntent,
            AbilityIntent,
        )
        ordered = {
            unit for order in accepted if isinstance(order, blocked) for unit in intent_units(order)
        }
        displaced = {
            unit
            for order in accepted
            if isinstance(order, (MoveIntent, GroupMoveIntent, AttackIntent))
            for unit in intent_units(order)
        }
        opened = {
            order.unit
            for order in accepted
            if isinstance(order, AbilityIntent) and order.name == "unlimber"
        }
        proposed = gun_position_orders(
            state,
            self._our_alliance,
            self._line_front,
            ordered=ordered,
            displaced=displaced,
            opened=opened,
            owned=self._auto_engage_owned(state),
            memory=self._gun_positions,
            abilities=self._abilities,
            now_s=now_s,
        )
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        proposed_ids = {id(order) for order in proposed}
        kept = [order for order in extra.accepted if id(order) in proposed_ids]
        refused = [
            {
                "order": _order_json(item.intent, mark=GUNS_MARK),
                "reason": f"{GUNS_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if id(item.intent) in proposed_ids
        ]
        return kept, refused

    def _guns_text(self, state: BattleState) -> str | None:
        return guns_line(
            gun_position_report(state, self._our_alliance, self._gun_positions),
            guns_report(state, self._our_alliance),
        )

    def _taken(self, accepted: list[OrderIntent], *, movement_only: bool = True) -> set[int]:
        """Units this decision already ordered, plus units the gun assault is holding."""
        if movement_only:
            taken = {
                unit
                for order in accepted
                if isinstance(
                    order,
                    (MoveIntent, GroupMoveIntent, HaltIntent, AttackIntent, ReleaseIntent),
                )
                for unit in intent_units(order)
            }
        else:
            taken = {unit for order in accepted for unit in intent_units(order)}
        taken.update(self._assault_holding)
        taken.update(self._join_holding)
        taken.update(self._line_march.units)
        return taken

    def _cavalry_step(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[OrderIntent], list[dict[str, object]]]:
        """Counter, flank, cycle-charge, clean up, or wait with spare cavalry."""
        if self._wing is not None:
            return [], []
        ordered = self._taken(accepted)
        now_s = state.tick * SCRIPT_TICK_S
        proposed = cavalry_orders(
            state,
            self._our_alliance,
            self._line_front,
            ordered=ordered,
            owned=self._auto_engage_owned(state),
            memory=self._cavalry,
            now_s=now_s,
        )
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        cavalry_accepted = [order for order in extra.accepted if order in proposed]
        cavalry_rejected = [
            {
                "order": _order_json(item.intent, mark=CAVALRY_MARK),
                "reason": f"{CAVALRY_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if item.intent in proposed
        ]
        return cavalry_accepted, cavalry_rejected

    def _withdraw(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[MoveIntent], list[dict[str, object]]]:
        """Run threatened skirmishers behind the last line."""
        moved = self._taken(accepted)
        proposed = withdraw_orders(
            state,
            self._our_alliance,
            self._line_front,
            moved,
            self._abilities,
            owned=self._auto_engage_owned(state),
        )
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        withdraw_accepted = [
            order for order in extra.accepted if isinstance(order, MoveIntent) and order in proposed
        ]
        for order in withdraw_accepted:
            self._line_front.withdrawn.add(order.unit)
        withdraw_rejected = [
            {
                "order": _order_json(item.intent, mark=WITHDRAW_MARK),
                "reason": f"{WITHDRAW_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if isinstance(item.intent, MoveIntent) and item.intent in proposed
        ]
        return withdraw_accepted, withdraw_rejected

    def _skirmish_spot(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[MoveIntent], list[dict[str, object]]]:
        """Walk idle skirmishers back to their spots ahead of the last line."""
        moved = self._taken(accepted)
        now_s = state.tick * SCRIPT_TICK_S
        proposed = skirmish_spot_orders(
            state,
            self._our_alliance,
            self._line_front,
            abilities=self._abilities,
            squared=self._squared,
            moved=moved,
            owned=self._auto_engage_owned(state),
            cooldown_until=self._skirmish_spot_until,
            now_s=now_s,
        )
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        spot_accepted = [
            order for order in extra.accepted if isinstance(order, MoveIntent) and order in proposed
        ]
        until = now_s + REGROUP_COOLDOWN_S
        for order in spot_accepted:
            self._skirmish_spot_until[order.unit] = until
        spot_rejected = [
            {
                "order": _order_json(item.intent, mark=SKIRMISH_SPOT_MARK),
                "reason": f"{SKIRMISH_SPOT_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if isinstance(item.intent, MoveIntent) and item.intent in proposed
        ]
        return spot_accepted, spot_rejected

    def _skirmish_start(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
        spoken_orders: list[OrderIntent] | None = None,
    ) -> tuple[list[ToggleIntent], list[dict[str, object]]]:
        """Turn skirmish on for living light infantry on the first accepted decision."""
        if self._skirmish_started:
            return [], []
        self._skirmish_started = True
        skip = {
            order.unit
            for order in accepted
            if isinstance(order, ToggleIntent) and order.action == "skirmish"
        }
        skip.update(
            order.unit
            for order in spoken_orders or []
            if isinstance(order, ToggleIntent) and order.action == "skirmish"
        )
        owned = self._auto_engage_owned(state)
        if owned is not None:
            skip.update(
                unit.index
                for unit in skirmishers(state, self._our_alliance, self._abilities)
                if unit.index not in owned
            )
        proposed = skirmish_on_orders(
            state,
            self._our_alliance,
            self._abilities,
            skip=skip,
        )
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        start_accepted = [
            order
            for order in extra.accepted
            if isinstance(order, ToggleIntent) and order in proposed
        ]
        start_rejected = [
            {
                "order": _order_json(item.intent, mark=SKIRMISH_START_MARK),
                "reason": f"{SKIRMISH_START_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if isinstance(item.intent, ToggleIntent) and item.intent in proposed
        ]
        return start_accepted, start_rejected

    def _light_start(
        self,
        state: BattleState,
        accepted: list[OrderIntent],
        owners: dict[int, str] | None,
    ) -> tuple[list[AbilityIntent], list[dict[str, object]]]:
        """Turn Light Infantry Mode on once, on the first accepted decision."""
        if self._light_started:
            return [], []
        self._light_started = True
        skip = {
            order.unit
            for order in accepted
            if isinstance(order, AbilityIntent) and order.name == LIGHT_MODE
        }
        owned = self._auto_engage_owned(state)
        if owned is not None:
            skip.update(
                unit.index
                for unit in skirmishers(state, self._our_alliance, self._abilities)
                if unit.index not in owned
            )
        proposed = light_mode_orders(
            state,
            self._our_alliance,
            self._abilities,
            skip=skip,
        )
        if not proposed:
            return [], []
        extra = self._validator.validate(
            state,
            self._our_alliance,
            [*accepted, *proposed],
            owner=self._wing,
            owners=owners,
            squared=self._squared,
        )
        light_accepted = [
            order
            for order in extra.accepted
            if isinstance(order, AbilityIntent) and order in proposed
        ]
        light_rejected = [
            {
                "order": _order_json(item.intent, mark=LIGHT_START_MARK),
                "reason": f"{LIGHT_START_MARK}: {item.reason}",
            }
            for item in extra.rejected
            if isinstance(item.intent, AbilityIntent) and item.intent in proposed
        ]
        return light_accepted, light_rejected

    def _auto_engage_owned(self, state: BattleState) -> frozenset[int] | None:
        if self._wing is not None:
            return self._owned_indexes()
        if self._roster is None or not self._roster.roster().wings:
            return None
        return frozenset(
            unit.index
            for unit in state.units
            if unit.alliance == self._our_alliance
            and unit.army == 1
            and self._general_owns(unit.index)
        )

    def _apply_commands(
        self,
        commands: tuple[AssignOrder | IntentOrder, ...],
    ) -> list[AssignOrder | IntentOrder]:
        """Save accepted assign and intent. They never become orders for the game."""
        if not commands:
            return []
        if self._roster is None:
            return []
        applied: list[AssignOrder | IntentOrder] = []
        for command in commands:
            if isinstance(command, AssignOrder):
                for unit in command.units:
                    self._roster.reassign(unit, command.wing)
                self._logger.info(
                    "assign: units %s to %s",
                    ", ".join(str(unit) for unit in command.units),
                    command.wing,
                )
            else:
                self._roster.set_intent(command.wing, command.text)
                self._logger.info("intent: %s", command.wing)
            applied.append(command)
        return applied

    def _refuse(self, parsed: CommanderDecision, reason: str, note: str) -> Decision:
        self._record(
            parsed.request_id,
            parsed.plan,
            [],
            _rejected_all([*parsed.commands, *parsed.orders], reason),
            self._seconds_since(parsed.request_id),
        )
        return Decision(note=note)

    def _unreadable(self, reason: str, request_id: int | None) -> Decision:
        self._record(
            request_id,
            "",
            [],
            [{"order": None, "reason": reason}],
            self._seconds_since(request_id),
        )
        return Decision(note="commander: unreadable decision")

    def _idle(self, state: BattleState) -> Decision:
        if self._battle_over:
            return Decision(note="commander: battle over")
        silent = self._silence(state)
        if silent is not None:
            return silent
        return Decision(note="commander: waiting")

    def _silence(self, state: BattleState) -> Decision | None:
        """Release the general's own units once, after he has been silent too long.

        With wings on the roster he decides more slowly, so the limit is the hand-back
        time, and a unit a wing owns is never released here.
        """
        if self._wing is not None:
            self._wing_silence()
            return None
        if not self._controlled or self._silence_from is None:
            return None
        if self._clock() - self._silence_from < self._silence_limit():
            return None
        pending_units = [unit for unit in sorted(self._controlled) if self._general_owns(unit)]
        self._controlled.clear()
        if not pending_units:
            return None
        pending = [ReleaseIntent(unit=unit) for unit in pending_units]
        checked = self._validator.validate(state, self._our_alliance, pending)
        orders = list(checked.accepted)
        if not orders:
            return Decision(note="commander: waiting")
        message = f"general silent: {len(orders)} units handed to the game AI"
        self._logger.info("%s", message)
        return Decision(orders=orders, note=message)

    def _wing_silence(self) -> None:
        """Keep last orders at silence_s. At hand_back_s, the units return to the general."""
        if self._silence_from is None or self._roster is None or self._notes is None:
            return
        if self._wing is None:
            return
        elapsed = self._clock() - self._silence_from
        if elapsed < self._silence_s:
            return
        owns = self._roster.roster().units_of(self._wing)
        if not self._keep_noted and (owns or self._controlled):
            self._keep_noted = True
            self._logger.info("wing %s silent: units keep their orders", self._wing)
        if elapsed < self._hand_back_s:
            return
        units = self._roster.hand_back(self._wing)
        if units:
            self._notes.add(_hand_back_sentence(self._wing, units, self._hand_back_s))
            self._logger.info(
                "wing %s silent: %d units handed to the general", self._wing, len(units)
            )
        self._controlled.clear()
        self._silence_from = self._clock()
        self._keep_noted = False

    def _silence_limit(self) -> float:
        """60 s with no wings. With wings, the slower hand-back limit, so 60 s is normal."""
        if self._roster is not None and self._roster.roster().wings:
            return self._hand_back_s
        return self._silence_s

    def _general_owns(self, unit: int) -> bool:
        if self._roster is None:
            return True
        return self._roster.owner(unit) == "general"

    def _flush_drops(self) -> None:
        """Add orders the merge could not fit to the result this loop shows next."""
        if not self._pending_drops:
            return
        pending = self._pending_drops
        self._pending_drops = []
        current = self._last_result if isinstance(self._last_result, dict) else {}
        accepted = current.get("accepted")
        kept: list[object] = list(accepted) if isinstance(accepted, list) else []
        rejected = current.get("rejected")
        rows: list[object] = list(rejected) if isinstance(rejected, list) else []
        current_id = current.get("request_id")
        for request_id, orders in pending:
            dumped = [_order_json(order) for order in orders]
            if request_id == current_id:
                kept = _without(kept, dumped)
            rows.extend({"order": order, "reason": "batch full"} for order in dumped)
        result: dict[str, object] = {
            "request_id": current_id,
            "accepted": kept,
            "rejected": rows,
        }
        self._files.write_json(RESULT_FILE, result)
        self._last_result = result

    def _remember(self, orders: Sequence[OrderIntent]) -> None:
        for order in orders:
            if isinstance(order, CameraIntent):
                continue
            if isinstance(order, ReleaseIntent):
                self._controlled.discard(order.unit)
            else:
                self._controlled.update(intent_units(order))

    def _seconds_since(self, request_id: int | None) -> float | None:
        if request_id is None:
            return None
        started = self._request_at.get(request_id)
        if started is None:
            return None
        return round(self._clock() - started, 3)

    def _record(
        self,
        request_id: int | None,
        plan: str,
        accepted: list[dict[str, object]],
        rejected: list[dict[str, object]],
        seconds: float | None,
        notes: list[str] | None = None,
    ) -> None:
        result: dict[str, object] = {
            "request_id": request_id,
            "accepted": accepted,
            "rejected": rejected,
        }
        if notes:
            result["notes"] = list(notes)
        self._files.write_json(RESULT_FILE, result)
        self._last_result = result
        self._log.append(
            self._tagged(
                {
                    "kind": "decision",
                    "id": request_id,
                    "plan": plan,
                    "accepted": result["accepted"],
                    "rejected": rejected,
                    "seconds": seconds,
                    "report_chars": self._report_chars_for(request_id),
                }
            )
        )

    def _tagged(self, record: dict[str, object]) -> dict[str, object]:
        if self._log_wing is None:
            return record
        stamped: dict[str, object] = {}
        for key, value in record.items():
            stamped[key] = value
            if key == "kind":
                stamped["wing"] = self._log_wing
        return stamped

    def _report_chars_for(self, request_id: int | None) -> int | None:
        if request_id is None:
            return None
        return self._report_chars.get(request_id)


def _append_notes(report: str, notes: list[str]) -> str:
    base = report if report.endswith("\n") else f"{report}\n"
    return base + "\n".join(notes) + "\n"


def _hand_back_sentence(wing: str, units: list[int], seconds: float) -> str:
    listed = ", ".join(str(unit) for unit in units)
    if len(units) == 1:
        body = f"Unit {listed} is yours again."
    else:
        body = f"Units {listed} are yours again."
    return f"Wing {wing} was silent for {_num(seconds)} s. {body}"


def _destinations(orders: Sequence[OrderIntent]) -> list[tuple[float, float]]:
    found: list[tuple[float, float]] = []
    for order in orders:
        if isinstance(order, MoveIntent):
            found.append((order.x, order.z))
        elif isinstance(order, GroupMoveIntent):
            found.append((order.x, order.z))
    return found


def _note(
    plan: str,
    accepted: list[OrderIntent],
    rejected: list[dict[str, object]],
    *,
    commands: bool = False,
) -> str:
    if plan:
        return plan
    if accepted:
        return f"commander: {len(accepted)} orders"
    if commands:
        return "commander: commands"
    if rejected:
        return "commander: no orders passed"
    return "commander: hold"


def _rejected_all(
    orders: Sequence[OrderIntent | AssignOrder | IntentOrder],
    reason: str,
) -> list[dict[str, object]]:
    if not orders:
        return [{"order": None, "reason": reason}]
    return [{"order": _order_json(order), "reason": reason} for order in orders]


def _indexes(state: BattleState, *, ours: bool, our_alliance: int) -> list[int]:
    """Army 1 indexes, the same ones the order validator accepts."""
    seen: set[int] = set()
    found: list[int] = []
    for unit in state.units:
        if (unit.alliance == our_alliance) != ours or unit.army != 1:
            continue
        if unit.index in seen:
            continue
        seen.add(unit.index)
        found.append(unit.index)
    return sorted(found)


def _apply_run_near_enemy(
    state: BattleState,
    our_alliance: int,
    accepted: list[OrderIntent],
) -> tuple[list[OrderIntent], dict[int, OrderIntent]]:
    updated = run_near_enemy(state, our_alliance, accepted)
    swapped = {id(old): new for old, new in zip(accepted, updated, strict=True)}
    return updated, swapped


def _remap[T](orders: list[T], swapped: dict[int, OrderIntent]) -> list[T]:
    return [swapped[id(order)] for order in orders]  # type: ignore[misc]


def _keep_walk(orders: list[OrderIntent]) -> list[OrderIntent]:
    """Advance steps stay at a walk, even if a later rule would set run."""
    kept: list[OrderIntent] = []
    for order in orders:
        if isinstance(order, MoveIntent) and order.run:
            kept.append(order.model_copy(update={"run": False}))
        elif isinstance(order, GroupMoveIntent) and order.run:
            kept.append(order.model_copy(update={"run": False}))
        else:
            kept.append(order)
    return kept


def _replace_orders(
    accepted: list[OrderIntent],
    replacements: list[OrderIntent],
) -> list[OrderIntent]:
    by_unit = {order.unit: order for order in replacements if isinstance(order, MoveIntent)}
    by_group = {
        tuple(order.units): order for order in replacements if isinstance(order, GroupMoveIntent)
    }
    updated: list[OrderIntent] = []
    for order in accepted:
        if isinstance(order, MoveIntent):
            replacement = by_unit.get(order.unit)
            updated.append(order if replacement is None else replacement)
        elif isinstance(order, GroupMoveIntent):
            replacement = by_group.get(tuple(order.units))
            updated.append(order if replacement is None else replacement)
        else:
            updated.append(order)
    return updated


def _without_moved(orders: list[OrderIntent], halted: set[int]) -> list[OrderIntent]:
    """Drop movement orders for units the line halt is about to stop."""
    movement = (MoveIntent, GroupMoveIntent, HaltIntent, AttackIntent, ReleaseIntent)
    return [
        order
        for order in orders
        if not (isinstance(order, movement) and set(intent_units(order)) & halted)
    ]


def _split_line(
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


def _mark(
    order: OrderIntent,
    auto_ids: set[int],
    join_ids: set[int],
    side_ids: set[int],
    forward_ids: set[int],
    line_ids: set[int],
    command_ids: set[int],
    follow_ids: set[int],
    advance_ids: set[int],
    gun_ids: set[int],
    position_ids: set[int],
    cavalry_ids: set[int],
    withdraw_ids: set[int],
    spot_ids: set[int],
    regroup_ids: set[int],
    halt_ids: set[int],
    march_ids: set[int],
    start_ids: set[int],
    light_ids: set[int],
) -> str | None:
    if id(order) in auto_ids:
        return AUTO_ENGAGE_MARK
    if id(order) in join_ids:
        return JOIN_MARK
    if id(order) in side_ids:
        return SIDE_MARK
    if id(order) in forward_ids:
        return FORWARD_MARK
    if id(order) in position_ids:
        return GUNS_MARK
    if id(order) in gun_ids:
        return GUN_ASSAULT_MARK
    if id(order) in cavalry_ids:
        return CAVALRY_MARK
    if id(order) in withdraw_ids:
        return WITHDRAW_MARK
    if id(order) in spot_ids:
        return SKIRMISH_SPOT_MARK
    if id(order) in halt_ids:
        return LINE_HALT_MARK
    if id(order) in march_ids:
        return LINE_MARCH_MARK
    if isinstance(order, GroupMoveIntent) and (
        id(order) in line_ids or id(order) in advance_ids or id(order) in regroup_ids
    ):
        return LINE_MARCH_MARK
    if id(order) in line_ids:
        return LINE_MARK
    if id(order) in command_ids or id(order) in follow_ids:
        return LINE_MARCH_MARK
    if id(order) in advance_ids:
        return ADVANCE_MARK
    if id(order) in regroup_ids:
        return REGROUP_MARK
    if id(order) in start_ids:
        return SKIRMISH_START_MARK
    if id(order) in light_ids:
        return LIGHT_START_MARK
    return None


def _order_json(
    order: OrderIntent | AssignOrder | IntentOrder,
    *,
    mark: str | None = None,
) -> dict[str, object]:
    payload = order.model_dump(mode="json", exclude_none=True)
    if mark:
        payload["mark"] = mark
    return payload


def _logged_order(
    order: OrderIntent,
    *,
    mark: str | None,
    extra: dict[str, object] | None,
) -> dict[str, object]:
    payload = _order_json(order, mark=mark)
    if extra:
        payload.update(extra)
        if extra.get("mark"):
            payload["mark"] = extra["mark"]
    return payload


def _roster_rows(roster: WingRosterService) -> list[dict[str, object]]:
    return [
        {"name": wing.name, "units": list(wing.units), "intent": wing.intent}
        for wing in roster.roster().wings
    ]


def _wing_summaries(
    state: BattleState,
    our_alliance: int,
    roster: WingRosterService,
    plans: dict[str, str],
) -> list[str]:
    return [
        wing_summary_line(
            state,
            our_alliance,
            wing.name,
            list(wing.units),
            plans.get(wing.name, ""),
        )
        for wing in roster.roster().wings
    ]


def _without(accepted: list[object], dropped: list[dict[str, object]]) -> list[object]:
    """Drop orders the merge left out of the file, once each."""
    remaining = list(dropped)
    kept: list[object] = []
    for item in accepted:
        if item in remaining:
            remaining.remove(item)
            continue
        kept.append(item)
    return kept


def _peek_request_id(text: str) -> int | None:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    request_id = payload.get("request_id")
    if isinstance(request_id, bool) or not isinstance(request_id, int):
        return None
    return request_id


def _parse(text: str) -> tuple[CommanderDecision | None, str]:
    try:
        return CommanderDecision.model_validate_json(text), ""
    except json.JSONDecodeError as exc:
        return None, f"decision.json could not be read: {exc.msg}"
    except ValidationError as exc:
        return None, _validation_reason(exc)


def _validation_reason(exc: ValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors():
        where = ".".join(str(item) for item in error["loc"])
        message = str(error["msg"])
        parts.append(f"{where}: {message}" if where else message)
    detail = "; ".join(parts) if parts else str(exc)
    return f"decision.json could not be read: {detail}"


def _num(value: float) -> str:
    whole = int(value)
    if value == whole:
        return str(whole)
    return f"{value:g}"
