"""Turn the decision log into the lines the overlay shows. Pure, no I/O."""

from __future__ import annotations

import json
from dataclasses import dataclass

WAITING = "Waiting for the general…"
_LAST_ORDERS = 5


@dataclass(frozen=True)
class OverlayView:
    waiting: bool
    plan: str
    orders: tuple[str, ...]
    rejected: tuple[str, ...]
    seconds: float | None

    def lines(self) -> tuple[str, ...]:
        if self.waiting:
            return (WAITING,)
        shown = [self.plan] if self.plan else []
        shown.extend(self.orders)
        shown.extend(self.rejected)
        if self.seconds is not None:
            shown.append(f"Decision took {_seconds(self.seconds)} s")
        return tuple(shown) if shown else (WAITING,)


def format_decisions(text: str) -> OverlayView:
    """Latest general decision as plan, last orders, rejections, and seconds.

    Orders are the last 5 accepted orders across decisions, so a later decision
    with no orders keeps the previous list. An empty file, a file with only
    requests, or a half-written last line that leaves no complete decision
    shows the waiting message.
    """
    decisions = _general_decisions(text)
    if not decisions:
        return OverlayView(True, "", (), (), None)
    latest = decisions[-1]
    plan = latest.get("plan")
    plan_text = plan.strip() if isinstance(plan, str) else ""
    orders: list[str] = []
    for decision in decisions:
        orders.extend(_order_lines(decision.get("accepted")))
    rejected = _rejected_lines(latest.get("rejected"))
    seconds = _seconds_value(latest.get("seconds"))
    return OverlayView(False, plan_text, tuple(orders[-_LAST_ORDERS:]), tuple(rejected), seconds)


def _general_decisions(text: str) -> list[dict[str, object]]:
    decisions: list[dict[str, object]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict) or record.get("kind") != "decision":
            continue
        wing = record.get("wing")
        if wing not in (None, "general"):
            continue
        decisions.append(record)
    return decisions


def _order_lines(accepted: object) -> list[str]:
    if not isinstance(accepted, list):
        return []
    lines: list[str] = []
    for item in accepted:
        line = describe_order(item)
        if line:
            lines.append(line)
    return lines


def _rejected_lines(rejected: object) -> list[str]:
    if not isinstance(rejected, list):
        return []
    lines: list[str] = []
    for item in rejected:
        if not isinstance(item, dict):
            continue
        order = describe_order(item.get("order")) or "order"
        reason = item.get("reason")
        reason_text = reason if isinstance(reason, str) and reason else "rejected"
        lines.append(f"Rejected: {order} ({reason_text})")
    return lines


def describe_order(order: object) -> str:
    """One accepted or rejected order in plain English."""
    if not isinstance(order, dict):
        return ""
    action = order.get("action")
    if not isinstance(action, str) or not action:
        action = "move"
    if action == "line":
        z = _number(order.get("z"))
        return f"Line at z {z}" if z is not None else "Line"
    unit = order.get("unit")
    if not isinstance(unit, int) or isinstance(unit, bool):
        return action.replace("_", " ")
    prefix = f"Unit {unit}: "
    if action == "move":
        x = _number(order.get("x"))
        z = _number(order.get("z"))
        pace = "running" if order.get("run") else "walking"
        if x is None or z is None:
            return prefix + f"move, {pace}"
        return prefix + f"move to ({x}, {z}), {pace}"
    if action == "attack":
        target = order.get("target")
        if isinstance(target, int) and not isinstance(target, bool):
            return prefix + f"attack unit {target}"
        return prefix + "attack"
    if action == "halt":
        return prefix + "halt"
    if action == "release":
        return prefix + "release"
    if action in ("fire_at_will", "skirmish", "melee"):
        state = "on" if order.get("on") else "off"
        return prefix + f"{action.replace('_', ' ')} {state}"
    if action == "camera":
        return prefix + "camera"
    if action == "ability":
        name = order.get("name")
        label = name.replace("_", " ") if isinstance(name, str) and name else "ability"
        return prefix + label
    return prefix + action.replace("_", " ")


def _number(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    if number != number:  # NaN
        return None
    rounded = round(number)
    if abs(number - rounded) < 1e-6:
        return str(int(rounded))
    return f"{number:g}"


def _seconds_value(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _seconds(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return f"{value:.3f}".rstrip("0").rstrip(".")
