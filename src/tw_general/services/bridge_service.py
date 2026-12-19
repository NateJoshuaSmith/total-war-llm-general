import logging
import time
from collections.abc import Callable
from typing import Literal, Protocol

from pydantic import ValidationError

from tw_general.models.battle_state import BattleState
from tw_general.models.decision import BridgeMetrics, Decision, OrderIntent
from tw_general.models.order import (
    AbilityOrder,
    AttackOrder,
    CameraOrder,
    HaltOrder,
    MoveOrder,
    ReleaseOrder,
    ToggleOrder,
)
from tw_general.repositories.orders_file import (
    format_closing,
    format_face,
    format_release,
    format_speed,
    sanitize_plan,
)
from tw_general.repositories.run_files import MetricsRepository, SnapshotRepository
from tw_general.repositories.state_file import StateFileRepository
from tw_general.services.order_service import OrderService
from tw_general.services.order_validator import OrderValidator, RejectedOrder
from tw_general.services.report import build_report
from tw_general.services.state_parser import parse_state
from tw_general.services.unit_abilities import AbilityBook

SLOW_DECISION_MS = 5000.0


class Decider(Protocol):
    def decide(self, state: BattleState, report: str) -> Decision: ...


class AbilityLog(Protocol):
    def read_new(self) -> list[str]: ...


class BridgeService:
    """One bridge tick: read the state Lua wrote, ask the decider, send its valid orders."""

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
        display: Literal["plan", "off"] = "plan",
        abilities: AbilityBook | None = None,
        lua_log: AbilityLog | None = None,
        square_book: AbilityBook | None = None,
    ) -> None:
        self._states = states
        self._orders = orders
        self._decider = decider
        self._log = logger
        self._snapshots = snapshots
        self._metrics_file = metrics_file
        self._our_alliance = our_alliance
        self._clock = clock
        self._display = display
        self._abilities = abilities
        self._lua_log = lua_log
        # Scenario probes order every ability, so the validator book stays off
        # there. The square list still comes from the table when one is loaded.
        self._square_book = abilities if square_book is None else square_book
        self._validator = OrderValidator(abilities=abilities)
        self._last_text: str | None = None
        self._waiting_logged = False
        self._square_units_written: tuple[int, ...] | None = None
        self.metrics = BridgeMetrics()

    def tick(self) -> None:
        try:
            self._tick()
        except Exception as exc:  # the loop must survive anything a tick throws
            self.metrics.errors += 1
            self._log.exception("tick error: %s", exc)
            self._save_metrics()

    def _tick(self) -> None:
        self._learn_abilities()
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

        report = build_report(
            state,
            our_alliance=self._our_alliance,
            abilities=self._abilities,
        )
        self.metrics.report_chars.append(len(report))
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
        self._send(
            decision.orders,
            state,
            decision.speed,
            self._plan_for(decision.plan),
            decision.reflex_closing_m,
            decision.reflex_release_m,
            decision.reflex_face_m,
            self._square_units_for(state),
        )
        self._save_metrics()

    def _learn_abilities(self) -> None:
        """Refusals in the Lua log apply for the rest of the battle. The table stays put.

        ``unlimber`` is left out: it depends on whether a gun is limbered.
        """
        if self._lua_log is None:
            return
        books = []
        if self._abilities is not None:
            books.append(self._abilities)
        if self._square_book is not None and self._square_book is not self._abilities:
            books.append(self._square_book)
        if not books:
            return
        for line in self._lua_log.read_new():
            noted = False
            for book in books:
                if book.note_log_line(line):
                    noted = True
            if noted:
                self._log.info("ability unavailable: %s", line.strip())

    def _plan_for(self, plan: str) -> str | None:
        """The plan line to write, or nothing in off mode and for an empty plan."""
        if self._display == "off" or not plan:
            return None
        safe = sanitize_plan(plan)
        return safe or None

    def _square_units_for(self, state: BattleState) -> tuple[int, ...] | None:
        """Our units that may form square, or nothing when no ability table is loaded."""
        if self._square_book is None:
            return None
        return self._square_book.square_units(state.units, self._our_alliance)

    def _note_square_units(self, seq: int, square_units: tuple[int, ...] | None) -> None:
        if square_units is None:
            return
        self._square_units_written = square_units
        listed = ",".join(str(unit) for unit in square_units)
        self._log.info("square units written: seq=%s units=%s", seq, listed or "-")

    def _send(
        self,
        intents: list[OrderIntent],
        state: BattleState,
        speed: float | None,
        plan: str | None,
        reflex_closing_m: float | None = None,
        reflex_release_m: float | None = None,
        reflex_face_m: float | None = None,
        square_units: tuple[int, ...] | None = None,
    ) -> None:
        result = self._validator.validate(state, self._our_alliance, intents)
        for rejection in result.rejected:
            self._count_rejection(rejection)
        if not result.accepted:
            if speed is not None:
                self._write_speed(speed, plan, square_units)
            elif plan is not None:
                self._write_plan(plan, square_units)
            elif reflex_closing_m is not None and reflex_release_m is not None:
                self._write_reflex_settings(
                    reflex_closing_m, reflex_release_m, reflex_face_m, square_units
                )
            elif reflex_closing_m is not None:
                self._write_closing(reflex_closing_m, square_units)
            elif reflex_release_m is not None:
                self._write_release(reflex_release_m, square_units)
            elif reflex_face_m is not None:
                self._write_face(reflex_face_m, square_units)
            elif square_units is not None and square_units != self._square_units_written:
                self._write_square_units(square_units)
            return
        try:
            written = self._orders.send_batch(
                result.accepted,
                speed=speed,
                plan=plan,
                reflex_closing_m=reflex_closing_m,
                reflex_release_m=reflex_release_m,
                reflex_face_m=reflex_face_m,
                square_units=square_units,
            )
        except ValidationError as exc:
            self.metrics.invalid_orders += len(result.accepted)
            self._log.warning("order dropped: %s", exc)
            return
        self.metrics.orders_sent += len(written)
        if written:
            self._note_square_units(written[0].seq, square_units)
        if written and self.metrics.first_order_seq is None:
            self.metrics.first_order_seq = str(written[0].seq)
        for index, order in enumerate(written, start=1):
            label = str(order.seq) if len(written) == 1 else f"{order.seq}/{index}"
            self._log.info("order written: seq=%s %s", label, _describe(order))
        if speed is not None and written:
            self._log.info(
                "battle speed written: seq=%s speed=%s", written[0].seq, format_speed(speed)
            )
        if plan is not None and written:
            self._log.info("plan written: seq=%s", written[0].seq)
        if reflex_closing_m is not None and written:
            self._log.info(
                "reflex closing written: seq=%s closing=%s",
                written[0].seq,
                format_closing(reflex_closing_m),
            )
        if reflex_release_m is not None and written:
            self._log.info(
                "reflex release written: seq=%s release=%s",
                written[0].seq,
                format_release(reflex_release_m),
            )
        if reflex_face_m is not None and written:
            self._log.info(
                "reflex face written: seq=%s face=%s",
                written[0].seq,
                format_face(reflex_face_m),
            )

    def _write_speed(
        self,
        speed: float,
        plan: str | None = None,
        square_units: tuple[int, ...] | None = None,
    ) -> None:
        try:
            seq = self._orders.send_speed(speed, plan=plan, square_units=square_units)
        except ValidationError as exc:
            self._log.warning("speed dropped: %s", exc)
            return
        self._log.info("battle speed written: seq=%s speed=%s", seq, format_speed(speed))
        if plan is not None:
            self._log.info("plan written: seq=%s", seq)
        self._note_square_units(seq, square_units)

    def _write_closing(self, metres: float, square_units: tuple[int, ...] | None = None) -> None:
        try:
            seq = self._orders.send_reflex_closing(metres, square_units=square_units)
        except (ValidationError, ValueError) as exc:
            self._log.warning("reflex closing dropped: %s", exc)
            return
        self._log.info("reflex closing written: seq=%s closing=%s", seq, format_closing(metres))
        self._note_square_units(seq, square_units)

    def _write_release(self, metres: float, square_units: tuple[int, ...] | None = None) -> None:
        try:
            seq = self._orders.send_reflex_release(metres, square_units=square_units)
        except (ValidationError, ValueError) as exc:
            self._log.warning("reflex release dropped: %s", exc)
            return
        self._log.info("reflex release written: seq=%s release=%s", seq, format_release(metres))
        self._note_square_units(seq, square_units)

    def _write_face(self, metres: float, square_units: tuple[int, ...] | None = None) -> None:
        try:
            seq = self._orders.send_reflex_face(metres, square_units=square_units)
        except (ValidationError, ValueError) as exc:
            self._log.warning("reflex face dropped: %s", exc)
            return
        self._log.info("reflex face written: seq=%s face=%s", seq, format_face(metres))
        self._note_square_units(seq, square_units)

    def _write_reflex_settings(
        self,
        closing: float | None,
        release: float | None,
        face: float | None = None,
        square_units: tuple[int, ...] | None = None,
    ) -> None:
        try:
            seq = self._orders.send_reflex_settings(
                closing, release, face, square_units=square_units
            )
        except (ValidationError, ValueError) as exc:
            self._log.warning("reflex settings dropped: %s", exc)
            return
        if closing is not None:
            self._log.info(
                "reflex closing written: seq=%s closing=%s", seq, format_closing(closing)
            )
        if release is not None:
            self._log.info(
                "reflex release written: seq=%s release=%s", seq, format_release(release)
            )
        if face is not None:
            self._log.info("reflex face written: seq=%s face=%s", seq, format_face(face))
        self._note_square_units(seq, square_units)

    def _write_plan(self, plan: str, square_units: tuple[int, ...] | None = None) -> None:
        try:
            seq = self._orders.send_plan(plan, square_units=square_units)
        except (ValidationError, ValueError) as exc:
            self._log.warning("plan dropped: %s", exc)
            return
        self._log.info("plan written: seq=%s", seq)
        self._note_square_units(seq, square_units)

    def _write_square_units(self, units: tuple[int, ...]) -> None:
        try:
            seq = self._orders.send_square_units(units)
        except (ValidationError, ValueError) as exc:
            self._log.warning("square units dropped: %s", exc)
            return
        self._note_square_units(seq, units)

    def _count_rejection(self, rejection: RejectedOrder) -> None:
        self.metrics.invalid_orders += 1
        counts = dict(self.metrics.rejections)
        counts[rejection.kind] = counts.get(rejection.kind, 0) + 1
        self.metrics.rejections = counts
        self._log.warning("order rejected: %s", rejection.reason)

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
