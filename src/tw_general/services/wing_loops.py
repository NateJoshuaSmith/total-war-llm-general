import logging
import time
from collections.abc import Callable
from pathlib import Path

from tw_general.models.battle_state import BattleState
from tw_general.models.decision import (
    AttackIntent,
    CameraIntent,
    Decision,
    GroupMoveIntent,
    HaltIntent,
    MoveIntent,
    OrderIntent,
    ReleaseIntent,
    intent_units,
)
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.line_order import LineFront
from tw_general.services.order_validator import MAX_ORDERS, OrderValidator
from tw_general.services.report import FULL_REPORT_EVERY
from tw_general.services.situation import DEFAULT_TIME_CAP_S
from tw_general.services.unit_abilities import AbilityBook
from tw_general.services.wing_roster import HandoverNotes, WingRosterService

# Same set the validator treats as movement: one of these per unit in the merged file.
_MOVEMENT = (MoveIntent, GroupMoveIntent, HaltIntent, AttackIntent, ReleaseIntent)


class WingLoops:
    """The general's loop plus one per wing. One merged decision per tick.

    With no roster, or a roster with no wings, this is the general's loop alone.
    """

    def __init__(
        self,
        commander_dir: Path,
        run_dir: Path,
        *,
        our_alliance: int = 2,
        max_decision_age_s: float = 45.0,
        silence_s: float = 60.0,
        hand_back_s: float = 120.0,
        clock: Callable[[], float] = time.monotonic,
        logger: logging.Logger | None = None,
        validator: OrderValidator | None = None,
        abilities: AbilityBook | None = None,
        full_report_every: int = FULL_REPORT_EVERY,
        must_attack: bool = False,
        timeout_winner: int | None = None,
        our_side: int | None = None,
        time_cap_s: float = DEFAULT_TIME_CAP_S,
    ) -> None:
        self._dir = Path(commander_dir)
        self._run_dir = Path(run_dir)
        self._our_alliance = our_alliance
        self._max_age_s = max_decision_age_s
        self._silence_s = silence_s
        self._hand_back_s = hand_back_s
        self._clock = clock
        self._logger = logger or logging.getLogger("tw_general.commander")
        self._validator = validator or OrderValidator(abilities=abilities)
        self._abilities = abilities
        self._full_every = full_report_every
        self._must_attack = must_attack
        self._timeout_winner = timeout_winner
        self._our_side = our_side
        self._time_cap_s = time_cap_s
        self._notes = HandoverNotes()
        self._store = WingRosterService(self._dir / "roster.json", logger=self._logger)
        self._line_front = LineFront()
        self._general = self._make(None)
        self._wings: dict[str, CommanderDecider] = {}
        self._seen_wings: list[str] | None = None

    def prepare(self) -> None:
        """Empty the commander folder once, when the bridge starts."""
        self._general.prepare()
        self._wings.clear()
        self._seen_wings = None

    def decide(self, state: BattleState, report: str) -> Decision:
        roster = self._store.reload()
        names = [wing.name for wing in roster.wings]
        self._note_wings(names)
        self._general.set_log_wing("general" if names else None)
        self._general.set_wing_plans(
            {name: self._wings[name].plan for name in names if name in self._wings}
        )
        general = self._general.decide(state, report)
        # An assign can open a wing that was not on the roster at the start of the tick.
        names = [wing.name for wing in self._store.roster().wings]
        self._note_wings(names)
        if not names:
            return general
        kept = set(names)
        for name in list(self._wings):
            if name not in kept:
                del self._wings[name]
        wing_decisions: list[tuple[CommanderDecider, Decision]] = []
        for name in names:
            decider = self._decider_for(name)
            wing_decisions.append((decider, decider.decide(state, report)))
        return _merge(self._general, general, wing_decisions)

    def _note_wings(self, names: list[str]) -> None:
        if names == self._seen_wings:
            return
        self._seen_wings = names
        if names:
            self._logger.info("wings: %s", ", ".join(names))

    def _decider_for(self, name: str) -> CommanderDecider:
        decider = self._wings.get(name)
        if decider is None:
            decider = self._make(name)
            self._wings[name] = decider
        return decider

    def _make(self, wing: str | None) -> CommanderDecider:
        folder = self._dir if wing is None else self._dir / wing
        return CommanderDecider(
            folder,
            self._run_dir,
            our_alliance=self._our_alliance,
            max_decision_age_s=self._max_age_s,
            silence_s=self._silence_s,
            clock=self._clock,
            logger=self._logger,
            validator=self._validator,
            wing=wing,
            wings=self._store,
            notes=self._notes,
            hand_back_s=self._hand_back_s,
            abilities=self._abilities,
            full_report_every=self._full_every,
            line_front=self._line_front,
            must_attack=self._must_attack and wing is None,
            timeout_winner=self._timeout_winner,
            our_side=self._our_side,
            time_cap_s=self._time_cap_s,
        )


def _merge(
    general_loop: CommanderDecider,
    general: Decision,
    wings: list[tuple[CommanderDecider, Decision]],
) -> Decision:
    """General's orders first, then each wing, and stop at 30.

    His order for a unit wins. A camera does not count as taking the unit, so a wing
    can still move it. An order that does not fit is rejected on that loop's next
    result as batch full.
    """
    kept = list(general.orders[:MAX_ORDERS])
    overflow = list(general.orders[MAX_ORDERS:])
    if overflow:
        general_loop.note_dropped(overflow)
    claimed = {unit for order in kept if _claims(order) for unit in intent_units(order)}
    moved = {unit for order in kept if _is_movement(order) for unit in intent_units(order)}
    extra: list[OrderIntent] = []
    for decider, decision in wings:
        dropped: list[OrderIntent] = []
        for order in decision.orders:
            units = intent_units(order)
            if _claims(order) and any(unit in claimed for unit in units):
                continue
            if _is_movement(order) and any(unit in moved for unit in units):
                continue
            if len(kept) + len(extra) >= MAX_ORDERS:
                dropped.append(order)
                continue
            if _is_movement(order):
                moved.update(units)
            extra.append(order)
        if dropped:
            decider.note_dropped(dropped)
    if not extra and not overflow:
        return general
    note = general.note
    if not kept and not general.plan:
        note = f"wings: {len(extra)} orders"
    return general.model_copy(update={"orders": [*kept, *extra], "note": note})


def _claims(order: OrderIntent) -> bool:
    return not isinstance(order, CameraIntent)


def _is_movement(order: OrderIntent) -> bool:
    return isinstance(order, _MOVEMENT)
