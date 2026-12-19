import os
import time
from collections.abc import Sequence
from pathlib import Path

from tw_general.models.order import (
    AbilityOrder,
    AttackOrder,
    BattleSpeed,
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


def format_speed(speed: float) -> str:
    """Text for a speed= line. 0.5 stays 0.5, 1 stays 1. Refuses anything outside 0.1 to 1."""
    number = BattleSpeed(speed=speed).speed
    text = f"{number:.6f}".rstrip("0").rstrip(".")
    if text in {"", "-0"}:
        return "0"
    return text


def _format_metres(metres: float, upper: float, label: str) -> str:
    """Text for a distance setting. 0 stays 0. Refuses anything outside 0 to upper."""
    number = float(metres)
    if number != number or number in {float("inf"), float("-inf")} or not 0 <= number <= upper:
        raise ValueError(f"{label} must be from 0 to {upper:g}")
    text = f"{number:.6f}".rstrip("0").rstrip(".")
    if text in {"", "-0"}:
        return "0"
    return text


def format_closing(metres: float) -> str:
    """Text for reflex_closing_m. 0 stays 0, 15 stays 15. Refuses anything outside 0 to 50."""
    return _format_metres(metres, 50, "reflex_closing_m")


def format_release(metres: float) -> str:
    """Text for reflex_release_m. 0 stays 0, 200 stays 200. Refuses anything outside 0 to 1000."""
    return _format_metres(metres, 1000, "reflex_release_m")


def format_face(metres: float) -> str:
    """Text for reflex_face_m. 0 stays 0, 150 stays 150. Refuses anything outside 0 to 300."""
    return _format_metres(metres, 300, "reflex_face_m")


def format_square_units(units: Sequence[int]) -> str:
    """Comma-separated stable ids for square_units. An empty list writes an empty value."""
    numbers: list[int] = []
    seen: set[int] = set()
    for unit in units:
        if isinstance(unit, bool) or not isinstance(unit, int) or unit < 1:
            raise ValueError("square_units must be positive integers")
        if unit not in seen:
            seen.add(unit)
            numbers.append(unit)
    numbers.sort()
    return ",".join(str(number) for number in numbers)


_PLAN_MAX = 120


def sanitize_plan(text: str) -> str:
    """One plan line: printable ASCII, line breaks removed, at most 120 characters.

    An empty result is not written. ``=`` is kept, so the text can contain it.
    """
    cleaned = text.replace("\r", "").replace("\n", "")
    safe = "".join(char if " " <= char <= "~" else "?" for char in cleaned)
    return safe[:_PLAN_MAX]


def _finish(
    seq: int,
    body: list[str],
    speed: float | None,
    plan: str | None = None,
    reflex_square: bool | None = None,
    reflex_closing_m: float | None = None,
    reflex_release_m: float | None = None,
    reflex_face_m: float | None = None,
    square_units: Sequence[int] | None = None,
) -> bytes:
    lines = [f"seq={seq}"]
    if speed is not None:
        lines.append(f"speed={format_speed(speed)}")
    safe = sanitize_plan(plan) if plan else ""
    if safe:
        lines.append(f"plan={safe}")
    if reflex_square is not None:
        lines.append(f"reflex_square={1 if reflex_square else 0}")
    if reflex_closing_m is not None:
        lines.append(f"reflex_closing_m={format_closing(reflex_closing_m)}")
    if reflex_release_m is not None:
        lines.append(f"reflex_release_m={format_release(reflex_release_m)}")
    if reflex_face_m is not None:
        lines.append(f"reflex_face_m={format_face(reflex_face_m)}")
    if square_units is not None:
        lines.append(f"square_units={format_square_units(square_units)}")
    lines.extend(body)
    lines.append("end")
    return ("\n".join(lines) + "\n").encode("ascii")


def _render_batch(
    seq: int,
    orders: Sequence[Order],
    speed: float | None = None,
    plan: str | None = None,
    reflex_square: bool | None = None,
    reflex_closing_m: float | None = None,
    reflex_release_m: float | None = None,
    reflex_face_m: float | None = None,
    square_units: Sequence[int] | None = None,
) -> bytes:
    return _finish(
        seq,
        [f"o={_pairs(order)}" for order in orders],
        speed,
        plan,
        reflex_square,
        reflex_closing_m,
        reflex_release_m,
        reflex_face_m,
        square_units,
    )


def _body(order: Order) -> list[str]:
    if isinstance(order, ReleaseOrder):
        return [f"unit={order.unit}", "action=release"]
    if isinstance(order, HaltOrder):
        return [f"unit={order.unit}", "action=halt"]
    if isinstance(order, AttackOrder):
        return [
            f"unit={order.unit}",
            "action=attack",
            f"target={order.target}",
            f"run={1 if order.run else 0}",
        ]
    if isinstance(order, ToggleOrder):
        return [
            f"unit={order.unit}",
            f"action={order.action}",
            f"on={1 if order.on else 0}",
        ]
    if isinstance(order, CameraOrder):
        return [f"unit={order.unit}", "action=camera"]
    if isinstance(order, AbilityOrder):
        return [f"unit={order.unit}", "action=ability", f"name={order.name}"]
    parts = [
        f"unit={order.unit}",
        f"x={order.x}",
        f"z={order.z}",
        f"run={1 if order.run else 0}",
    ]
    if order.angle is not None and order.width is not None:
        parts.append(f"angle={order.angle}")
        parts.append(f"width={order.width}")
    return parts


def _render(
    order: Order,
    speed: float | None = None,
    plan: str | None = None,
    reflex_square: bool | None = None,
    reflex_closing_m: float | None = None,
    reflex_release_m: float | None = None,
    reflex_face_m: float | None = None,
    square_units: Sequence[int] | None = None,
) -> bytes:
    return _finish(
        order.seq,
        _body(order),
        speed,
        plan,
        reflex_square,
        reflex_closing_m,
        reflex_release_m,
        reflex_face_m,
        square_units,
    )


class OrdersFileRepository:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def write(
        self,
        order: Order,
        speed: float | None = None,
        plan: str | None = None,
        reflex_square: bool | None = None,
        reflex_closing_m: float | None = None,
        reflex_release_m: float | None = None,
        reflex_face_m: float | None = None,
        square_units: Sequence[int] | None = None,
    ) -> None:
        self._commit(
            _render(
                order,
                speed,
                plan,
                reflex_square,
                reflex_closing_m,
                reflex_release_m,
                reflex_face_m,
                square_units,
            )
        )

    def write_batch(
        self,
        seq: int,
        orders: Sequence[Order],
        speed: float | None = None,
        plan: str | None = None,
        reflex_square: bool | None = None,
        reflex_closing_m: float | None = None,
        reflex_release_m: float | None = None,
        reflex_face_m: float | None = None,
        square_units: Sequence[int] | None = None,
    ) -> None:
        self._commit(
            _render_batch(
                seq,
                orders,
                speed,
                plan,
                reflex_square,
                reflex_closing_m,
                reflex_release_m,
                reflex_face_m,
                square_units,
            )
        )

    def write_speed(
        self,
        seq: int,
        speed: float,
        plan: str | None = None,
        square_units: Sequence[int] | None = None,
    ) -> None:
        """A file with seq, speed and end, and no orders. plan= is included when set."""
        self._commit(_finish(seq, [], speed, plan, square_units=square_units))

    def write_plan(self, seq: int, plan: str, square_units: Sequence[int] | None = None) -> None:
        """A file with seq, plan and end, and no orders. An empty plan is refused."""
        if not sanitize_plan(plan):
            raise ValueError("plan is empty")
        self._commit(_finish(seq, [], None, plan, square_units=square_units))

    def write_reflex(self, seq: int, enabled: bool) -> None:
        """A file with seq, reflex_square and end, and no orders. 1 is on, 0 is off."""
        self._commit(_finish(seq, [], None, None, enabled))

    def write_reflex_closing(
        self, seq: int, metres: float, square_units: Sequence[int] | None = None
    ) -> None:
        """A file with seq, reflex_closing_m and end, and no orders. 0 to 50 metres."""
        self._commit(_finish(seq, [], None, None, None, metres, square_units=square_units))

    def write_reflex_release(
        self, seq: int, metres: float, square_units: Sequence[int] | None = None
    ) -> None:
        """A file with seq, reflex_release_m and end, and no orders. 0 to 1000 metres."""
        self._commit(_finish(seq, [], None, None, None, None, metres, square_units=square_units))

    def write_reflex_face(
        self, seq: int, metres: float, square_units: Sequence[int] | None = None
    ) -> None:
        """A file with seq, reflex_face_m and end, and no orders. 0 to 300 metres."""
        self._commit(
            _finish(seq, [], None, None, None, None, None, metres, square_units=square_units)
        )

    def write_reflex_settings(
        self,
        seq: int,
        reflex_closing_m: float | None = None,
        reflex_release_m: float | None = None,
        reflex_face_m: float | None = None,
        square_units: Sequence[int] | None = None,
    ) -> None:
        """A file with seq, whichever reflex distances are set, and end. No orders."""
        self._commit(
            _finish(
                seq,
                [],
                None,
                None,
                None,
                reflex_closing_m,
                reflex_release_m,
                reflex_face_m,
                square_units,
            )
        )

    def write_square_units(self, seq: int, units: Sequence[int]) -> None:
        """A file with seq, square_units and end, and no orders."""
        self._commit(_finish(seq, [], None, None, square_units=units))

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
