import os
import time
from collections.abc import Sequence
from pathlib import Path

from tw_general.models.order import (
    AbilityOrder,
    AttackOrder,
    CameraOrder,
    HaltOrder,
    Order,
    ReleaseOrder,
    ToggleOrder,
)

_ATTEMPTS = 10
_RETRY_WAIT_S = 0.05


def _pairs(order: Order) -> str:
    """One o= line's body. action is always written; seq stays on its own line."""
    if isinstance(order, ReleaseOrder):
        return f"action=release;unit={order.unit}"
    if isinstance(order, HaltOrder):
        return f"action=halt;unit={order.unit}"
    if isinstance(order, AttackOrder):
        run = 1 if order.run else 0
        return f"action=attack;unit={order.unit};target={order.target};run={run}"
    if isinstance(order, ToggleOrder):
        on = 1 if order.on else 0
        return f"action={order.action};unit={order.unit};on={on}"
    if isinstance(order, CameraOrder):
        return f"action=camera;unit={order.unit}"
    if isinstance(order, AbilityOrder):
        return f"action=ability;unit={order.unit};name={order.name}"
    parts = [
        "action=move",
        f"unit={order.unit}",
        f"x={order.x}",
        f"z={order.z}",
        f"run={1 if order.run else 0}",
    ]
    if order.angle is not None and order.width is not None:
        parts.append(f"angle={order.angle}")
        parts.append(f"width={order.width}")
    return ";".join(parts)


def _render_batch(seq: int, orders: Sequence[Order]) -> bytes:
    lines = [f"seq={seq}"]
    lines.extend(f"o={_pairs(order)}" for order in orders)
    lines.append("end")
    return ("\n".join(lines) + "\n").encode("ascii")


def _render(order: Order) -> bytes:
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

    def write(self, order: Order) -> None:
        self._commit(_render(order))

    def write_batch(self, seq: int, orders: Sequence[Order]) -> None:
        self._commit(_render_batch(seq, orders))

    def _commit(self, payload: bytes) -> None:
        temporary = Path(str(self._path) + ".tmp")
        temporary.write_bytes(payload)
        for attempt in range(1, _ATTEMPTS + 1):
            try:
                os.replace(temporary, self._path)
                return
            except PermissionError:
                if attempt == _ATTEMPTS:
                    raise
                time.sleep(_RETRY_WAIT_S)
