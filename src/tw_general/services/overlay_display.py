"""Turn the decision log into the dispatch the overlay shows. Pure, no I/O."""

from __future__ import annotations

import json
from dataclasses import dataclass

HEADER = "C L A U D E"
SUBTITLE = "Commanding General"
SIGNATURE = "- Claude"
ORDERS_HEADING = "Claude's orders"
SURVEYING = "Claude is surveying the battlefield…"
STUDYING = "Claude is studying the field…"
_LAST_ORDERS = 5
_REASON_LIMIT = 90


@dataclass(frozen=True)
class OverlayView:
    surveying: bool
    header: str
    subtitle: str
    plan: str
    signature: str
    orders_heading: str
    orders: tuple[str, ...]
    rejected: tuple[str, ...]
    status: str
    studying: str

    def lines(self) -> tuple[str, ...]:
        shown = [self.header, self.subtitle]
        if self.plan:
            shown.append(self.plan)
            if self.signature:
                shown.append(self.signature)
        if self.orders_heading:
            shown.append(self.orders_heading)
        shown.extend(self.orders)
        shown.extend(self.rejected)
        if self.status:
            shown.append(self.status)
        if self.studying:
            shown.append(self.studying)
        return tuple(shown)


def format_decisions(text: str) -> OverlayView:
    """Latest general decision as a signed dispatch, last orders, and status.

    Orders are the last 5 accepted orders across decisions, so a later decision
    with no orders keeps the previous list. An empty file, a file with only
    requests, or a half-written last line that leaves no complete decision
    shows the surveying message. Once there is a decision the status is
    `Decided in N s`. `Claude is studying the field…` is a second line only
    when the newest request id is at least 2 higher than the latest decision id.
    """
    records = _complete_records(text)
    decisions = [record for record in records if _is_general(record, "decision")]
    if not decisions:
        return OverlayView(
            True,
            HEADER,
            SUBTITLE,
            "",
            "",
            "",
            (),
            (),
            SURVEYING,
            "",
        )
    latest = decisions[-1]
    plan = latest.get("plan")
    plan_text = plan.strip() if isinstance(plan, str) else ""
    orders: list[str] = []
    for decision in decisions:
        orders.extend(_order_lines(decision.get("accepted")))
    rejected = _rejected_lines(latest.get("rejected"))
    quoted = _quoted_plan(plan_text)
    status, studying = _status(records, latest)
    return OverlayView(
        False,
        HEADER,
        SUBTITLE,
        quoted,
        SIGNATURE if quoted else "",
        ORDERS_HEADING,
        tuple(orders[-_LAST_ORDERS:]),
        tuple(rejected),
        status,
        studying,
    )


def _complete_records(text: str) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def _is_general(record: dict[str, object], kind: str) -> bool:
    if record.get("kind") != kind:
        return False
    wing = record.get("wing")
    return wing in (None, "general")


def _status(records: list[dict[str, object]], latest: dict[str, object]) -> tuple[str, str]:
    seconds = _seconds_value(latest.get("seconds"))
    decided = "" if seconds is None else f"Decided in {int(round(seconds))} s"
    decision_id = _record_id(latest)
    request_id = _newest_request_id(records)
    studying = ""
    if decision_id is not None and request_id is not None and request_id >= decision_id + 2:
        studying = STUDYING
    return decided, studying


def _newest_request_id(records: list[dict[str, object]]) -> int | None:
    newest: int | None = None
    for record in records:
        if _is_general(record, "request"):
            request_id = _record_id(record)
            if request_id is not None:
                newest = request_id
    return newest


def _record_id(record: dict[str, object]) -> int | None:
    value = record.get("id")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _quoted_plan(plan: str) -> str:
    if not plan:
        return ""
    return f"\u201c{plan}\u201d"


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
        lines.append(f"Refused by the staff: {order} - {_short_reason(reason_text)}")
    return lines


def _short_reason(reason: str) -> str:
    if len(reason) <= _REASON_LIMIT:
        return reason
    return reason[:_REASON_LIMIT].rstrip() + "…"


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
