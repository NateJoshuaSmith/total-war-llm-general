import os
import time
from pathlib import Path

from tw_general.models.order import (
    AbilityOrder,
    AttackOrder,
    CameraOrder,
    HaltOrder,
    MoveOrder,
    ReleaseOrder,
    ToggleOrder,
)

_ATTEMPTS = 10
_RETRY_WAIT_S = 0.05


def _render(
    order: MoveOrder
    | ReleaseOrder
    | HaltOrder
    | AttackOrder
    | ToggleOrder
    | CameraOrder
    | AbilityOrder,
) -> bytes:
    if isinstance(order, ReleaseOrder):
        lines = (
            f"seq={order.seq}",
            f"unit={order.unit}",
            "action=release",
            "end",
        )
    elif isinstance(order, HaltOrder):
        lines = (
            f"seq={order.seq}",
            f"unit={order.unit}",
            "action=halt",
            "end",
        )
    elif isinstance(order, AttackOrder):
        lines = (
            f"seq={order.seq}",
            f"unit={order.unit}",
            "action=attack",
            f"target={order.target}",
            f"run={1 if order.run else 0}",
            "end",
        )
    elif isinstance(order, ToggleOrder):
        lines = (
            f"seq={order.seq}",
            f"unit={order.unit}",
            f"action={order.action}",
            f"on={1 if order.on else 0}",
            "end",
        )
    elif isinstance(order, CameraOrder):
        lines = (
            f"seq={order.seq}",
            f"unit={order.unit}",
            "action=camera",
            "end",
        )
    elif isinstance(order, AbilityOrder):
        lines = (
            f"seq={order.seq}",
            f"unit={order.unit}",
            "action=ability",
            f"name={order.name}",
            "end",
        )
    else:
        parts = [
            f"seq={order.seq}",
            f"unit={order.unit}",
            f"x={order.x}",
            f"z={order.z}",
            f"run={1 if order.run else 0}",
        ]
        if order.angle is not None and order.width is not None:
            parts.append(f"angle={order.angle}")
            parts.append(f"width={order.width}")
        parts.append("end")
        lines = tuple(parts)
    return ("\n".join(lines) + "\n").encode("ascii")


class OrdersFileRepository:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def write(
        self,
        order: MoveOrder
        | ReleaseOrder
        | HaltOrder
        | AttackOrder
        | ToggleOrder
        | CameraOrder
        | AbilityOrder,
    ) -> None:
        temporary = Path(str(self._path) + ".tmp")
        temporary.write_bytes(_render(order))
        for attempt in range(1, _ATTEMPTS + 1):
            try:
                os.replace(temporary, self._path)
                return
            except PermissionError:
                if attempt == _ATTEMPTS:
                    raise
                time.sleep(_RETRY_WAIT_S)
