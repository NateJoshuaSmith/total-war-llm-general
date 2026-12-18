import time
from collections.abc import Callable

from tw_general.models.order import (
    AbilityName,
    AbilityOrder,
    AttackOrder,
    CameraOrder,
    HaltOrder,
    MoveOrder,
    ReleaseOrder,
    ToggleAction,
    ToggleOrder,
)
from tw_general.repositories.orders_file import OrdersFileRepository


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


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
