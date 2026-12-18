"""What a live session does between battles: wait, decide, send. No API."""

import json
import time
from collections.abc import Callable

from pydantic import ValidationError

from tw_general.models.commander import CommanderDecision
from tw_general.models.decision import CameraIntent
from tw_general.repositories.commander_files import (
    DECISION_FILE,
    REQUEST_FILE,
    RESULT_FILE,
    CommanderFiles,
)
from tw_general.repositories.playbook import PlaybookRepository
from tw_general.services.commander_menu import action_tags, menu_text

EXIT_OK = 0
EXIT_BAD_DECISION = 2
EXIT_BATTLE_OVER = 3
EXIT_TIMEOUT = 4

POLL_S = 0.5
CAMERA_REASON = "camera is for tests only"

_VALUE_PREFIX = "Value error, "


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
    ) -> None:
        self._files = files
        self._playbook = playbook
        self._clock = clock
        self._now = now
        self._sleep = sleep
        self._poll_s = poll_s

    def wait(self, timeout: float) -> tuple[int, str]:
        """Block until a newer request is on disk. Polls; it does not spin."""
        timeout = float(timeout)
        deadline = self._clock() + timeout
        while True:
            found = self._newer_request()
            if found is not None:
                request_id, payload = found
                text = _format_request(payload)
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
        decision, problems = _parse_decision(payload)
        if problems or decision is None:
            body = "\n".join(problems) if problems else "decision: could not be read"
            return EXIT_BAD_DECISION, body + "\n"
        self._files.write_json(
            DECISION_FILE,
            decision.model_dump(mode="json", exclude_none=True),
        )
        count = len(decision.orders)
        return EXIT_OK, f"sent: {count} orders for request {decision.request_id}\n"

    def menu(self) -> str:
        return menu_text()

    def playbook(self) -> str:
        return self._playbook.text()

    def status(self) -> str:
        lines = [self._request_line(), self._decision_line()]
        if self._files.exists(DECISION_FILE):
            lines.append("decision.json is waiting")
        return "\n".join(lines) + "\n"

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


def _parse_decision(payload: dict[str, object]) -> tuple[CommanderDecision | None, list[str]]:
    problems: list[str] = []
    decision: CommanderDecision | None
    try:
        decision = CommanderDecision.model_validate(payload)
    except ValidationError as exc:
        decision = None
        problems.extend(
            _format_error(tuple(error["loc"]), str(error["msg"])) for error in exc.errors()
        )
    problems.extend(_camera_problems(payload, decision))
    if problems:
        return None, problems
    return decision, []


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


def _format_error(loc: tuple[object, ...], message: str) -> str:
    message = _clean_message(message)
    if loc and loc[0] == "orders" and len(loc) >= 2 and isinstance(loc[1], int):
        rest = [str(part) for part in loc[2:] if str(part) not in action_tags()]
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


def _format_request(payload: dict[str, object]) -> str:
    request_id = payload["request_id"]
    tick = payload.get("tick", request_id)
    plan = payload.get("plan")
    plan_line = plan if isinstance(plan, str) and plan else "(none)"
    report = payload.get("report")
    report_text = report.rstrip("\n") if isinstance(report, str) else ""
    lines = [
        f"request_id: {request_id}",
        f"tick: {tick}",
        f"plan: {plan_line}",
        "report:",
        report_text,
        *_last_result_lines(payload.get("last_result")),
    ]
    return "\n".join(lines) + "\n"


def _last_result_lines(result: object) -> list[str]:
    if not isinstance(result, dict):
        return ["last result: none"]
    lines = [f"last result: request {result.get('request_id')}"]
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
