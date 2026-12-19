import time
from collections.abc import Callable, Sequence

from tw_general.models.decision import (
    AbilityIntent,
    AttackIntent,
    CameraIntent,
    HaltIntent,
    MoveIntent,
    OrderIntent,
    ReleaseIntent,
    ToggleIntent,
)
from tw_general.models.order import (
    AbilityName,
    AbilityOrder,
    AttackOrder,
    CameraOrder,
    HaltOrder,
    MoveOrder,
    Order,
    ReleaseOrder,
    ToggleAction,
    ToggleOrder,
)
from tw_general.repositories.orders_file import OrdersFileRepository


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def _order_for(intent: OrderIntent, seq: int) -> Order:
    if isinstance(intent, ReleaseIntent):
        return ReleaseOrder(seq=seq, unit=intent.unit)
    if isinstance(intent, HaltIntent):
        return HaltOrder(seq=seq, unit=intent.unit)
    if isinstance(intent, AttackIntent):
        return AttackOrder(seq=seq, unit=intent.unit, target=intent.target, run=intent.run)
    if isinstance(intent, ToggleIntent):
        return ToggleOrder(seq=seq, unit=intent.unit, action=intent.action, on=intent.on)
    if isinstance(intent, CameraIntent):
        return CameraOrder(seq=seq, unit=intent.unit)
    if isinstance(intent, AbilityIntent):
        return AbilityOrder(seq=seq, unit=intent.unit, name=intent.name)
    if isinstance(intent, MoveIntent):
        return MoveOrder(
            seq=seq,
            unit=intent.unit,
            x=intent.x,
            z=intent.z,
            run=intent.run,
            angle=intent.angle,
            width=intent.width,
        )
    raise TypeError(f"no writer for order {intent!r}")


class OrderService:
    def __init__(
        self,
        repository: OrdersFileRepository,
        clock: Callable[[], int] | None = None,
    ) -> None:
        self._repository = repository
        self._clock = _now_ms if clock is None else clock
        self._last_seq = 0

    def _take_seq(self) -> int:
        return max(self._clock(), self._last_seq + 1)

    def send_speed(
        self,
        speed: float,
        plan: str | None = None,
        square_units: Sequence[int] | None = None,
    ) -> int:
        """A file with seq, speed and end. plan= is included when set."""
        seq = self._take_seq()
        self._repository.write_speed(seq, speed, plan=plan, square_units=square_units)
        self._last_seq = seq
        return seq

    def send_plan(self, plan: str, square_units: Sequence[int] | None = None) -> int:
        """A file with seq, plan and end, and no orders."""
        seq = self._take_seq()
        self._repository.write_plan(seq, plan, square_units=square_units)
        self._last_seq = seq
        return seq

    def send_move(
        self,
        unit: int,
        x: float,
        z: float,
        run: bool,
        angle: float | None = None,
        width: float | None = None,
        speed: float | None = None,
        plan: str | None = None,
    ) -> MoveOrder:
        seq = self._take_seq()
        order = MoveOrder(seq=seq, unit=unit, x=x, z=z, run=run, angle=angle, width=width)
        self._repository.write(order, speed=speed, plan=plan)
        self._last_seq = seq
        return order

    def send_release(
        self, unit: int, speed: float | None = None, plan: str | None = None
    ) -> ReleaseOrder:
        seq = self._take_seq()
        order = ReleaseOrder(seq=seq, unit=unit)
        self._repository.write(order, speed=speed, plan=plan)
        self._last_seq = seq
        return order

    def send_halt(
        self, unit: int, speed: float | None = None, plan: str | None = None
    ) -> HaltOrder:
        seq = self._take_seq()
        order = HaltOrder(seq=seq, unit=unit)
        self._repository.write(order, speed=speed, plan=plan)
        self._last_seq = seq
        return order

    def send_attack(
        self,
        unit: int,
        target: int,
        run: bool,
        speed: float | None = None,
        plan: str | None = None,
    ) -> AttackOrder:
        seq = self._take_seq()
        order = AttackOrder(seq=seq, unit=unit, target=target, run=run)
        self._repository.write(order, speed=speed, plan=plan)
        self._last_seq = seq
        return order

    def send_toggle(
        self,
        unit: int,
        action: ToggleAction,
        on: bool,
        speed: float | None = None,
        plan: str | None = None,
    ) -> ToggleOrder:
        seq = self._take_seq()
        order = ToggleOrder(seq=seq, unit=unit, action=action, on=on)
        self._repository.write(order, speed=speed, plan=plan)
        self._last_seq = seq
        return order

    def send_camera(
        self, unit: int, speed: float | None = None, plan: str | None = None
    ) -> CameraOrder:
        seq = self._take_seq()
        order = CameraOrder(seq=seq, unit=unit)
        self._repository.write(order, speed=speed, plan=plan)
        self._last_seq = seq
        return order

    def send_ability(
        self,
        unit: int,
        name: AbilityName,
        speed: float | None = None,
        plan: str | None = None,
    ) -> AbilityOrder:
        seq = self._take_seq()
        order = AbilityOrder(seq=seq, unit=unit, name=name)
        self._repository.write(order, speed=speed, plan=plan)
        self._last_seq = seq
        return order

    def send_reflex_closing(self, metres: float, square_units: Sequence[int] | None = None) -> int:
        """A file with seq, reflex_closing_m and end, and no orders."""
        seq = self._take_seq()
        self._repository.write_reflex_closing(seq, metres, square_units=square_units)
        self._last_seq = seq
        return seq

    def send_reflex_release(self, metres: float, square_units: Sequence[int] | None = None) -> int:
        """A file with seq, reflex_release_m and end, and no orders."""
        seq = self._take_seq()
        self._repository.write_reflex_release(seq, metres, square_units=square_units)
        self._last_seq = seq
        return seq

    def send_reflex_face(self, metres: float, square_units: Sequence[int] | None = None) -> int:
        """A file with seq, reflex_face_m and end, and no orders."""
        seq = self._take_seq()
        self._repository.write_reflex_face(seq, metres, square_units=square_units)
        self._last_seq = seq
        return seq

    def send_reflex_settings(
        self,
        reflex_closing_m: float | None = None,
        reflex_release_m: float | None = None,
        reflex_face_m: float | None = None,
        square_units: Sequence[int] | None = None,
    ) -> int:
        """A file with seq and whichever reflex distances are set. No orders."""
        seq = self._take_seq()
        self._repository.write_reflex_settings(
            seq,
            reflex_closing_m,
            reflex_release_m,
            reflex_face_m,
            square_units=square_units,
        )
        self._last_seq = seq
        return seq

    def send_square_units(self, units: Sequence[int]) -> int:
        """A file with seq, square_units and end, and no orders."""
        seq = self._take_seq()
        self._repository.write_square_units(seq, units)
        self._last_seq = seq
        return seq

    def send_batch(
        self,
        intents: Sequence[OrderIntent],
        speed: float | None = None,
        plan: str | None = None,
        reflex_closing_m: float | None = None,
        reflex_release_m: float | None = None,
        reflex_face_m: float | None = None,
        square_units: Sequence[int] | None = None,
    ) -> list[Order]:
        """One seq for the whole list. One order keeps today's file; several are o= lines."""
        if not intents:
            return []
        seq = self._take_seq()
        orders = [_order_for(intent, seq) for intent in intents]
        if len(orders) == 1:
            self._repository.write(
                orders[0],
                speed=speed,
                plan=plan,
                reflex_closing_m=reflex_closing_m,
                reflex_release_m=reflex_release_m,
                reflex_face_m=reflex_face_m,
                square_units=square_units,
            )
        else:
            self._repository.write_batch(
                seq,
                orders,
                speed=speed,
                plan=plan,
                reflex_closing_m=reflex_closing_m,
                reflex_release_m=reflex_release_m,
                reflex_face_m=reflex_face_m,
                square_units=square_units,
            )
        self._last_seq = seq
        return orders
