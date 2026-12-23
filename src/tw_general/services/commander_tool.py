"""What a live session does between battles: wait, decide, send. No API."""

import json
import time
from collections.abc import Callable

from pydantic import ValidationError

from tw_general.models.commander import CommanderDecision
from tw_general.models.decision import CameraIntent, LineIntent
from tw_general.repositories.commander_files import (
    DECISION_FILE,
    REQUEST_FILE,
    RESULT_FILE,
    CommanderFiles,
)
from tw_general.repositories.playbook import PlaybookRepository
from tw_general.repositories.wing_roster import WingRosterRepository
from tw_general.services.commander_menu import action_tags, command_actions, menu_text

EXIT_OK = 0
EXIT_BAD_DECISION = 2
EXIT_BATTLE_OVER = 3
EXIT_TIMEOUT = 4

POLL_S = 0.5
CAMERA_REASON = "camera is for tests only"
LINE_REASON = "only the general can form a line"

_VALUE_PREFIX = "Value error, "
_ALLOWED_DECISION_KEYS = ("request_id", "plan", "orders")
_ALLOWED_DECISION_KEY_SET = frozenset(_ALLOWED_DECISION_KEYS)


class CommanderTool:
    """Reads request.json and writes decision.json for one live session."""

    def __init__(
        self,
        files: CommanderFiles,
        playbook: PlaybookRepository,
        *,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        poll_s: float = POLL_S,
        wing: str | None = None,
    ) -> None:
        self._files = files
        self._playbook = playbook
        self._clock = clock
        self._now = now
        self._sleep = sleep
        self._poll_s = poll_s
        self._wing = wing

    def wait(self, timeout: float) -> tuple[int, str]:
        """Block until a newer request is on disk. Polls; it does not spin."""
        timeout = float(timeout)
        deadline = self._clock() + timeout
        while True:
            found = self._newer_request()
            if found is not None:
                request_id, payload = found
                text = format_request(payload)
                self._files.write_last_seen(request_id)
                if payload.get("battle_over") is True:
                    return EXIT_BATTLE_OVER, text + "battle over\n"
                return EXIT_OK, text
            if self._clock() >= deadline:
                return EXIT_TIMEOUT, (
                    f"timed out after {_seconds(timeout)}s (bridge not running?)\n"
                )
            remaining = deadline - self._clock()
            self._sleep(min(self._poll_s, remaining))

    def send(self, raw: str, request_id: int | None = None) -> tuple[int, str]:
        """Write one decision. A bad decision is printed and not written."""
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            return EXIT_BAD_DECISION, f"decision: {exc.msg}\n"
        if not isinstance(payload, dict):
            return EXIT_BAD_DECISION, "decision: expected an object\n"
        if request_id is not None:
            payload["request_id"] = request_id
        elif payload.get("request_id") is None:
            last = self._files.read_last_seen()
            if last is None:
                return EXIT_BAD_DECISION, "no request yet; run wait first or pass --request\n"
            payload["request_id"] = last
        decision, problems = _parse_decision(payload, wing=self._wing is not None)
        if problems or decision is None:
            body = "\n".join(problems) if problems else "decision: could not be read"
            return EXIT_BAD_DECISION, body + "\n"
        self._files.write_json(DECISION_FILE, decision.file_payload())
        count = decision.order_count()
        return EXIT_OK, f"sent: {count} orders for request {decision.request_id}\n"

    def menu(self) -> str:
        return menu_text(for_general=self._wing is None)

    def playbook(self) -> str:
        return self._playbook.text()

    def status(self) -> str:
        lines = [self._request_line(), self._decision_line()]
        if self._files.exists(DECISION_FILE):
            lines.append("decision.json is waiting")
        if self._wing is None:
            lines.extend(self._wing_lines())
        return "\n".join(lines) + "\n"

    def _wing_lines(self) -> list[str]:
        """Each wing's units, intent, and seconds since its last decision."""
        roster_path = self._files.path("roster.json")
        try:
            roster = WingRosterRepository(roster_path).load()
        except (OSError, ValidationError, ValueError):
            if roster_path.is_file():
                return ["wings: roster could not be read"]
            return []
        if not roster.wings:
            return []
        root = roster_path.parent
        now = self._now()
        lines: list[str] = []
        for wing in roster.wings:
            units = ", ".join(str(unit) for unit in wing.units) if wing.units else "none"
            intent = wing.intent if wing.intent else "(none)"
            age = CommanderFiles(root / wing.name).age_s(RESULT_FILE, now)
            when = "none" if age is None else f"{age}s ago"
            lines.append(f"wing {wing.name}: units {units}; intent: {intent}; last decision {when}")
        return lines

    def _newer_request(self) -> tuple[int, dict[str, object]] | None:
        try:
            payload = self._files.read_json(REQUEST_FILE)
        except (OSError, UnicodeError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        request_id = payload.get("request_id")
        if isinstance(request_id, bool) or not isinstance(request_id, int):
            return None
        last = self._files.read_last_seen()
        if last is not None and request_id <= last:
            return None
        return request_id, payload

    def _request_line(self) -> str:
        if not self._files.exists(REQUEST_FILE):
            return "request: none (bridge not running?)"
        age = self._files.age_s(REQUEST_FILE, self._now())
        shown = 0 if age is None else age
        try:
            payload = self._files.read_json(REQUEST_FILE)
        except (OSError, UnicodeError, json.JSONDecodeError):
            return f"request: unreadable, {shown}s old"
        if not isinstance(payload, dict):
            return f"request: unreadable, {shown}s old"
        return f"request {payload.get('request_id')}, {shown}s old"

    def _decision_line(self) -> str:
        if not self._files.exists(RESULT_FILE):
            return "last decision: none"
        try:
            payload = self._files.read_json(RESULT_FILE)
        except (OSError, UnicodeError, json.JSONDecodeError):
            return "last decision: unreadable"
        if not isinstance(payload, dict):
            return "last decision: unreadable"
        accepted = _count(payload.get("accepted"))
        rejected = _count(payload.get("rejected"))
        request_id = payload.get("request_id")
        if request_id is None:
            head = "last decision: unreadable"
        else:
            head = f"last decision: request {request_id}"
        return f"{head}, accepted {accepted}, rejected {rejected}"


def _parse_decision(
    payload: dict[str, object],
    *,
    wing: bool = False,
) -> tuple[CommanderDecision | None, list[str]]:
    problems: list[str] = _unknown_key_problems(payload)
    decision: CommanderDecision | None
    try:
        decision = CommanderDecision.model_validate(payload)
    except ValidationError as exc:
        decision = None
        problems.extend(
            _format_error(tuple(error["loc"]), str(error["msg"])) for error in exc.errors()
        )
    problems.extend(_camera_problems(payload, decision))
    problems.extend(_line_problems(payload, decision, wing=wing))
    if problems:
        return None, problems
    return decision, []


def _unknown_key_problems(payload: dict[str, object]) -> list[str]:
    """Refuse keys the send format does not use, so a mistyped list is not a silent hold."""
    extra = sorted(key for key in payload if key not in _ALLOWED_DECISION_KEY_SET)
    if not extra:
        return []
    allowed = ", ".join(_ALLOWED_DECISION_KEYS)
    return [f"unknown key '{key}'; allowed keys: {allowed}" for key in extra]


def _camera_problems(payload: dict[str, object], decision: CommanderDecision | None) -> list[str]:
    """Camera orders parse as legal orders. The general still may not send one."""
    found: list[str] = []
    orders = payload.get("orders")
    if isinstance(orders, list):
        for index, order in enumerate(orders, start=1):
            if isinstance(order, dict) and order.get("action") == "camera":
                found.append(f"order {index}: {CAMERA_REASON}")
    if decision is None:
        return found
    for index, order in enumerate(decision.orders, start=1):
        line = f"order {index}: {CAMERA_REASON}"
        if isinstance(order, CameraIntent) and line not in found:
            found.append(line)
    return found


def _line_problems(
    payload: dict[str, object],
    decision: CommanderDecision | None,
    *,
    wing: bool,
) -> list[str]:
    """A wing may not send a line. The general's line is expanded later."""
    if not wing:
        return []
    found: list[str] = []
    orders = payload.get("orders")
    if isinstance(orders, list):
        for index, order in enumerate(orders, start=1):
            if isinstance(order, dict) and order.get("action") == "line":
                found.append(f"order {index}: {LINE_REASON}")
    if decision is None:
        return found
    for index, order in enumerate(decision.orders, start=1):
        line = f"order {index}: {LINE_REASON}"
        if isinstance(order, LineIntent) and line not in found:
            found.append(line)
    return found


def _format_error(loc: tuple[object, ...], message: str) -> str:
    message = _clean_message(message)
    if loc and loc[0] == "orders" and len(loc) >= 2 and isinstance(loc[1], int):
        known = action_tags() | command_actions()
        rest = [str(part) for part in loc[2:] if str(part) not in known]
        head = f"order {loc[1] + 1}"
        if rest:
            return f"{head} {'.'.join(rest)}: {message}"
        return f"{head}: {message}"
    where = ".".join(str(part) for part in loc)
    if where:
        return f"{where}: {message}"
    return message


def _clean_message(message: str) -> str:
    if message.startswith(_VALUE_PREFIX):
        message = message[len(_VALUE_PREFIX) :]
    if message.startswith("Input tag '") and "' found" in message:
        tag = message.split("'", 2)[1]
        return f"unknown action '{tag}'"
    return message


def format_request(payload: dict[str, object]) -> str:
    request_id = payload["request_id"]
    tick = payload.get("tick", request_id)
    plan = payload.get("plan")
    plan_line = plan if isinstance(plan, str) and plan else "(none)"
    report = payload.get("report")
    report_text = report.rstrip("\n") if isinstance(report, str) else ""
    lines = [f"request_id: {request_id}"]
    wing = payload.get("wing")
    if isinstance(wing, str) and wing:
        lines.append(f"wing: {wing}")
        intent = payload.get("intent")
        intent_text = intent if isinstance(intent, str) and intent else "(none)"
        lines.append(f"intent: {intent_text}")
        lines.extend(_neighbour_lines(payload.get("neighbours")))
    lines.extend(
        [
            f"tick: {tick}",
            f"plan: {plan_line}",
            *_roster_lines(payload.get("roster")),
            *_summary_lines(payload.get("wing_summaries")),
            "report:",
            report_text,
            *_other_summary_lines(payload.get("summary")),
            *_last_result_lines(payload.get("last_result")),
        ]
    )
    return "\n".join(lines) + "\n"


def _roster_lines(roster: object) -> list[str]:
    if not isinstance(roster, list) or not roster:
        return []
    lines = ["roster:"]
    for item in roster:
        if not isinstance(item, dict):
            lines.append("  unreadable")
            continue
        units = item.get("units")
        unit_text = "none"
        if isinstance(units, list) and units:
            unit_text = ", ".join(str(unit) for unit in units)
        intent = item.get("intent")
        intent_text = intent if isinstance(intent, str) and intent else "(none)"
        lines.append(f"  {item.get('name')}: units {unit_text}; intent: {intent_text}")
    return lines


def _neighbour_lines(neighbours: object) -> list[str]:
    if not isinstance(neighbours, dict):
        return []
    if not neighbours:
        return ["neighbours: none"]
    lines = ["neighbours:"]
    for name, edge in neighbours.items():
        if not isinstance(edge, dict):
            lines.append(f"  {name}: unreadable")
            continue
        lo = edge.get("x_min")
        hi = edge.get("x_max")
        lines.append(f"  {name}: x {lo} to {hi}")
    return lines


def _other_summary_lines(summary: object) -> list[str]:
    if not isinstance(summary, str):
        return []
    text = summary.rstrip("\n")
    if not text:
        return ["summary: (none)"]
    return ["summary:", text]


def _summary_lines(summaries: object) -> list[str]:
    if not isinstance(summaries, list) or not summaries:
        return []
    lines = ["wings:"]
    for item in summaries:
        lines.append(f"  {item}" if isinstance(item, str) else "  unreadable")
    return lines


def _last_result_lines(result: object) -> list[str]:
    if not isinstance(result, dict):
        return ["last result: none"]
    lines = [f"last result: request {result.get('request_id')}"]
    accepted = result.get("accepted")
    if isinstance(accepted, list):
        for item in accepted:
            if not isinstance(item, dict):
                continue
            if item.get("action") in command_actions():
                lines.append(f"accepted: {_order_label(item)}")
            elif item.get("mark") == "auto-engage":
                lines.append(f"accepted: {_order_label(item)}: auto-engage")
            elif item.get("mark") == "join":
                lines.append(f"accepted: {_order_label(item)}: join")
            elif item.get("mark") == "line":
                lines.append(f"accepted: {_order_label(item)}: line")
            elif item.get("mark") == "line-march":
                lines.append(f"accepted: {_order_label(item)}: line-march")
            elif item.get("mark") == "line-place":
                lines.append(f"accepted: {_order_label(item)}: line-place")
            elif item.get("mark") == "reserve":
                lines.append(f"accepted: {_order_label(item)}: reserve")
            elif item.get("mark") == "cavalry":
                lines.append(f"accepted: {_order_label(item)}: cavalry")
    rejected = result.get("rejected")
    if not isinstance(rejected, list) or not rejected:
        lines.append("rejected: none")
        return lines
    for item in rejected:
        if not isinstance(item, dict):
            lines.append("rejected: unreadable")
            continue
        reason = item.get("reason") or "rejected"
        lines.append(f"rejected: {_order_label(item.get('order'))}: {reason}")
    return lines


def _order_label(order: object) -> str:
    if not isinstance(order, dict):
        return "order"
    action = order.get("action")
    if not isinstance(action, str) or not action:
        action = "order"
    if action == "assign":
        units = order.get("units")
        listed = ""
        if isinstance(units, list):
            listed = ", ".join(str(unit) for unit in units)
        return f"assign units {listed} to {order.get('wing')}"
    if action == "intent":
        return f"intent {order.get('wing')}"
    if action == "group_move":
        units = order.get("units")
        listed = ""
        if isinstance(units, list):
            listed = ", ".join(str(unit) for unit in units)
        return f"group_move units {listed}"
    unit = order.get("unit")
    if isinstance(unit, int) and not isinstance(unit, bool):
        return f"{action} unit {unit}"
    return action


def _count(value: object) -> int:
    if isinstance(value, list):
        return len(value)
    return 0


def _seconds(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return f"{value:g}"
