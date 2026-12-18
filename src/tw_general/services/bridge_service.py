import logging
import time
from collections.abc import Callable
from typing import Protocol

from pydantic import ValidationError

from tw_general.models.battle_state import BattleState
from tw_general.models.decision import (
    AbilityIntent,
    AttackIntent,
    BridgeMetrics,
    CameraIntent,
    Decision,
    HaltIntent,
    MoveIntent,
    OrderIntent,
    ReleaseIntent,
    ToggleIntent,
)
from tw_general.models.order import (
    AbilityOrder,
    AttackOrder,
    CameraOrder,
    HaltOrder,
    MoveOrder,
    ReleaseOrder,
    ToggleOrder,
)
from tw_general.repositories.run_files import MetricsRepository, SnapshotRepository
from tw_general.repositories.state_file import StateFileRepository
from tw_general.services.order_service import OrderService
from tw_general.services.report import build_report
from tw_general.services.state_parser import parse_state

SLOW_DECISION_MS = 5000.0


class Decider(Protocol):
    def decide(self, state: BattleState, report: str) -> Decision: ...


class BridgeService:
    """One bridge tick: read the state Lua wrote, ask the decider, send a valid order."""

    def __init__(
        self,
        states: StateFileRepository,
        orders: OrderService,
        decider: Decider,
        logger: logging.Logger,
        snapshots: SnapshotRepository | None = None,
        metrics_file: MetricsRepository | None = None,
        our_alliance: int = 2,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._states = states
        self._orders = orders
        self._decider = decider
        self._log = logger
        self._snapshots = snapshots
        self._metrics_file = metrics_file
        self._our_alliance = our_alliance
        self._clock = clock
        self._last_text: str | None = None
        self._waiting_logged = False
        self.metrics = BridgeMetrics()

    def tick(self) -> None:
        try:
            self._tick()
        except Exception as exc:  # the loop must survive anything a tick throws
            self.metrics.errors += 1
            self._log.exception("tick error: %s", exc)
            self._save_metrics()

    def _tick(self) -> None:
        text = self._states.read()
        if text is None:
            if not self._waiting_logged:
                self._log.info("waiting for a complete state file")
                self._waiting_logged = True
            return
        if text == self._last_text:
            return
        self._last_text = text
        self._waiting_logged = False

        try:
            state = parse_state(text)
        except ValueError as exc:
            self.metrics.errors += 1
            self._log.error("state file did not parse: %s", exc)
            return
        self.metrics.states_read += 1
        ours = [u for u in state.units if u.alliance == self._our_alliance]
        # Attack targets index the enemy's first army, as Lua does.
        theirs = [u for u in state.units if u.alliance != self._our_alliance and u.army == 1]
        self._log.info(
            "state read: tick=%d units=%d ours=%d skipped_lines=%d last_seq=%s",
            state.tick,
            len(state.units),
            len(ours),
            state.skipped_lines,
            state.last_seq or "-",
        )
        if self._snapshots is not None:
            self._snapshots.save(state.tick, text)

        report = build_report(state, our_alliance=self._our_alliance)
        self._log.info("decision requested (report %d chars)", len(report))
        started = self._clock()
        decision = self._decider.decide(state, report)
        elapsed_ms = (self._clock() - started) * 1000.0
        self.metrics.decisions += 1
        self.metrics.decision_ms.append(round(elapsed_ms, 1))
        level = logging.WARNING if elapsed_ms > SLOW_DECISION_MS else logging.INFO
        self._log.log(
            level,
            "decision received in %.0f ms: %d order(s). %s",
            elapsed_ms,
            len(decision.orders),
            decision.note,
        )
        self._send(decision.orders, len(ours), len(theirs))
        self._save_metrics()

    def _send(self, intents: list[OrderIntent], our_unit_count: int, their_unit_count: int) -> None:
        valid = []
        for intent in intents:
            if intent.unit > our_unit_count:
                self.metrics.invalid_orders += 1
                self._log.warning(
                    "order dropped: unit %d out of range (%d units)", intent.unit, our_unit_count
                )
                continue
            if isinstance(intent, AttackIntent) and intent.target > their_unit_count:
                self.metrics.invalid_orders += 1
                self._log.warning(
                    "order dropped: target %d out of range (%d enemy units)",
                    intent.target,
                    their_unit_count,
                )
                continue
            valid.append(intent)
        if not valid:
            return
        # The orders file holds one order; Lua reads it every 3 s, so a second write
        # in the same tick would replace the first before Lua sees it.
        if len(valid) > 1:
            self.metrics.dropped_orders += len(valid) - 1
            self._log.warning("%d extra order(s) dropped: one order per tick", len(valid) - 1)
        try:
            order = self._write(valid[0])
        except ValidationError as exc:
            self.metrics.invalid_orders += 1
            self._log.warning("order dropped: %s", exc)
            return
        self.metrics.orders_sent += 1
        if self.metrics.first_order_seq is None:
            self.metrics.first_order_seq = str(order.seq)
        self._log.info("order written: seq=%d %s", order.seq, _describe(order))

    def _write(
        self, intent: OrderIntent
    ) -> (
        MoveOrder
        | ReleaseOrder
        | HaltOrder
        | AttackOrder
        | ToggleOrder
        | CameraOrder
        | AbilityOrder
    ):
        if isinstance(intent, ReleaseIntent):
            return self._orders.send_release(intent.unit)
        if isinstance(intent, HaltIntent):
            return self._orders.send_halt(intent.unit)
        if isinstance(intent, AttackIntent):
            return self._orders.send_attack(intent.unit, intent.target, run=intent.run)
        if isinstance(intent, ToggleIntent):
            return self._orders.send_toggle(intent.unit, intent.action, intent.on)
        if isinstance(intent, CameraIntent):
            return self._orders.send_camera(intent.unit)
        if isinstance(intent, AbilityIntent):
            return self._orders.send_ability(intent.unit, intent.name)
        if isinstance(intent, MoveIntent):
            return self._orders.send_move(
                intent.unit,
                intent.x,
                intent.z,
                run=intent.run,
                angle=intent.angle,
                width=intent.width,
            )
        raise TypeError(f"no writer for order {intent!r}")

    def _save_metrics(self) -> None:
        if self._metrics_file is not None:
            self._metrics_file.write(self.metrics)


def _describe(
    order: MoveOrder
    | ReleaseOrder
    | HaltOrder
    | AttackOrder
    | ToggleOrder
    | CameraOrder
    | AbilityOrder,
) -> str:
    if isinstance(order, ReleaseOrder):
        return f"release unit {order.unit}"
    if isinstance(order, HaltOrder):
        return f"halt unit {order.unit}"
    if isinstance(order, AttackOrder):
        return f"unit {order.unit} attacks enemy {order.target} run={order.run}"
    if isinstance(order, ToggleOrder):
        state = "on" if order.on else "off"
        return f"unit {order.unit} {order.action} {state}"
    if isinstance(order, CameraOrder):
        return f"camera on unit {order.unit}"
    if isinstance(order, AbilityOrder):
        return f"unit {order.unit} ability={order.name}"
    text = f"unit {order.unit} -> ({order.x:.1f}, {order.z:.1f}) run={order.run}"
    if order.angle is not None and order.width is not None:
        text += f" angle={order.angle:.1f} width={order.width:.1f}"
    return text
