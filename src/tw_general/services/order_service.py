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

    def send_move(
        self,
        unit: int,
        x: float,
        z: float,
        run: bool,
        angle: float | None = None,
        width: float | None = None,
    ) -> MoveOrder:
        seq = max(self._clock(), self._last_seq + 1)
        order = MoveOrder(seq=seq, unit=unit, x=x, z=z, run=run, angle=angle, width=width)
        self._repository.write(order)
        self._last_seq = seq
        return order

    def send_release(self, unit: int) -> ReleaseOrder:
        seq = max(self._clock(), self._last_seq + 1)
        order = ReleaseOrder(seq=seq, unit=unit)
        self._repository.write(order)
        self._last_seq = seq
        return order

    def send_halt(self, unit: int) -> HaltOrder:
        seq = max(self._clock(), self._last_seq + 1)
        order = HaltOrder(seq=seq, unit=unit)
        self._repository.write(order)
        self._last_seq = seq
        return order

    def send_attack(self, unit: int, target: int, run: bool) -> AttackOrder:
        seq = max(self._clock(), self._last_seq + 1)
        order = AttackOrder(seq=seq, unit=unit, target=target, run=run)
        self._repository.write(order)
        self._last_seq = seq
        return order

    def send_toggle(self, unit: int, action: ToggleAction, on: bool) -> ToggleOrder:
        seq = max(self._clock(), self._last_seq + 1)
        order = ToggleOrder(seq=seq, unit=unit, action=action, on=on)
        self._repository.write(order)
        self._last_seq = seq
        return order

    def send_camera(self, unit: int) -> CameraOrder:
        seq = max(self._clock(), self._last_seq + 1)
        order = CameraOrder(seq=seq, unit=unit)
        self._repository.write(order)
        self._last_seq = seq
        return order

    def send_ability(self, unit: int, name: AbilityName) -> AbilityOrder:
        seq = max(self._clock(), self._last_seq + 1)
        order = AbilityOrder(seq=seq, unit=unit, name=name)
        self._repository.write(order)
        self._last_seq = seq
        return order

    def send_batch(self, intents: Sequence[OrderIntent]) -> list[Order]:
        """One seq for the whole list. One order keeps today's file; several are o= lines."""
        if not intents:
            return []
        seq = max(self._clock(), self._last_seq + 1)
        orders = [_order_for(intent, seq) for intent in intents]
        if len(orders) == 1:
            self._repository.write(orders[0])
        else:
            self._repository.write_batch(seq, orders)
        self._last_seq = seq
        return orders
