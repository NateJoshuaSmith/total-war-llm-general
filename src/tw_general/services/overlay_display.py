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
_MARK_PHRASES = {
    "advance": "advances with the line",
    "guns": "guns move into range",
    "gun-assault": "assaults the guns",
    "cavalry": "cavalry charge",
    "withdraw": "skirmishers fall back",
    "skirmish-spot": "returns to its skirmish spot",
    "skirmish-start": "starts skirmishing",
    "light-start": "turns on light infantry mode",
    "auto-engage": "closes to musket range",
    "join": "joins the fight",
    "side": "moves up beside the fight",
    "forward": "moves up to musket range",
}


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

    Claude's orders are the last 5 commands across decisions, oldest to
    newest: Claude's own orders, the bridge's marked orders, and in-game
    reflexes, each in plain English. A later decision with no orders keeps
    the previous list. An empty file, a file with only requests, or a
    half-written last line that leaves no complete decision shows the
    surveying message. Once there is a decision the status is
    `Decided in N s`. `Claude is studying the field…` is a second line only
    when the newest request id is at least 2 higher than the latest
    decision id.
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
    for record in records:
        if _is_general(record, "decision"):
            orders.extend(_command_lines(record.get("accepted")))
        elif _is_general(record, "reflex"):
            line = describe_reflex(record)
            if line:
                orders.append(line)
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


def _command_lines(accepted: object) -> list[str]:
    if not isinstance(accepted, list):
        return []
    lines: list[str] = []
    for item in accepted:
        line = describe_staff(item) if _has_mark(item) else describe_order(item)
        if line:
            lines.append(line)
    return lines


def _has_mark(order: object) -> bool:
    if not isinstance(order, dict):
        return False
    mark = order.get("mark")
    return isinstance(mark, str) and bool(mark)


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
        return f"The line forms at z {z}" if z is not None else "The line forms"
    if action == "line_advance":
        distance = _number(order.get("distance"))
        if distance is None:
            return _with_running("The line advances", order)
        return _with_running(f"The line advances {distance} m", order)
    if action == "line_attack":
        target = order.get("target_id") or order.get("target")
        if isinstance(target, str) and target:
            return _with_running(f"The line attacks {target}", order)
        if isinstance(target, int) and not isinstance(target, bool):
            return _with_running(f"The line attacks unit {target}", order)
        return _with_running("The line attacks", order)
    if action == "line_shift":
        dx = _number(order.get("dx"))
        if dx is None:
            return _with_running("The line shifts", order)
        return _with_running(f"The line shifts {dx} m", order)
    if action == "line_wheel":
        end = order.get("end")
        angle = _number(order.get("angle"))
        if isinstance(end, str) and angle is not None:
            return _with_running(f"The line wheels {end} {angle} degrees", order)
        return _with_running("The line wheels", order)
    if action == "detach":
        unit = order.get("unit")
        if isinstance(unit, int) and not isinstance(unit, bool):
            return f"Unit {unit}: leaves the line"
        return "A unit leaves the line"
    if action == "rejoin":
        unit = order.get("unit")
        if isinstance(unit, int) and not isinstance(unit, bool):
            return f"Unit {unit}: rejoins the line"
        return "A unit rejoins the line"
    if action == "group_move":
        units = order.get("units")
        x = _number(order.get("x"))
        z = _number(order.get("z"))
        if isinstance(units, list) and x is not None and z is not None:
            named = ", ".join(str(unit) for unit in units)
            return _with_running(f"Units {named}: group move to ({x}, {z})", order)
        return _with_running("group move", order)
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


def describe_staff(order: object) -> str:
    """One bridge-marked order in plain English. Unknown marks use the plain order."""
    if not isinstance(order, dict):
        return ""
    mark = order.get("mark")
    if not isinstance(mark, str) or not mark:
        return describe_order(order)
    unit = order.get("unit")
    prefix = ""
    if isinstance(unit, int) and not isinstance(unit, bool):
        prefix = f"Unit {unit}: "
    if mark == "line-march":
        return _with_running("The line marches to its position", order)
    if mark == "line-halt":
        return "The line halts and fights"
    if mark == "line-close":
        return "the enemy is closing: the line stands and fires"
    if mark == "line-advance":
        distance = _number(order.get("distance"))
        if distance is None:
            return _with_running("The line advances", order)
        return _with_running(f"The line advances {distance} m", order)
    if mark == "line-attack":
        target = order.get("target_id") or order.get("target")
        if isinstance(target, str) and target:
            return _with_running(f"The line attacks {target}", order)
        return _with_running("The line attacks", order)
    if mark == "line-shift":
        dx = _number(order.get("dx"))
        if dx is None:
            return _with_running("The line shifts", order)
        return _with_running(f"The line shifts {dx} m", order)
    if mark == "line-wheel":
        end = order.get("end")
        angle = _number(order.get("angle"))
        if isinstance(end, str) and angle is not None:
            return _with_running(f"The line wheels {end} {angle} degrees", order)
        return _with_running("The line wheels", order)
    if mark == "detach":
        if prefix:
            return prefix + "leaves the line"
        return "A unit leaves the line"
    if mark == "rejoin":
        if prefix:
            return prefix + "rejoins the line"
        return "A unit rejoins the line"
    if mark == "line":
        x = _number(order.get("x"))
        z = _number(order.get("z"))
        if prefix and x is not None and z is not None:
            return prefix + f"forms the line at ({x}, {z})"
        if prefix:
            return prefix + "forms the line"
        return describe_order(order)
    if mark == "side":
        if isinstance(unit, int) and not isinstance(unit, bool):
            return f"Unit {unit} moves up beside the fight"
        return "A unit moves up beside the fight"
    if mark == "forward":
        if isinstance(unit, int) and not isinstance(unit, bool):
            return f"Unit {unit} moves up to musket range"
        return "A unit moves up to musket range"
    if mark == "regroup":
        x = _number(order.get("x"))
        z = _number(order.get("z"))
        if prefix and x is not None and z is not None:
            return prefix + f"regroups to ({x}, {z})"
        if prefix:
            return prefix + "regroups"
        return describe_order(order)
    phrase = _MARK_PHRASES.get(mark)
    if phrase and prefix:
        return prefix + phrase
    return describe_order(order)


def _with_running(text: str, order: object) -> str:
    if isinstance(order, dict) and order.get("run") is True:
        return f"{text}, running"
    return text


def describe_reflex(record: object) -> str:
    """One logged reflex in plain English."""
    if not isinstance(record, dict):
        return ""
    unit = record.get("unit")
    if not isinstance(unit, int) or isinstance(unit, bool):
        return ""
    action = record.get("action")
    if action == "square":
        return f"Unit {unit}: forms square against cavalry"
    if action == "unsquare":
        return f"Unit {unit}: leaves square"
    if action == "face":
        return f"Unit {unit}: turns to face the enemy"
    return ""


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
