"""One short Claude call per decision. The live session only starts this loop."""

import json
import re
import threading
import time
from collections.abc import Callable
from typing import Protocol

from tw_general.models.claude_cli import ClaudeCliResult
from tw_general.repositories.commander_files import AUTO_LOG, REQUEST_FILE, CommanderFiles
from tw_general.services.commander_tool import (
    EXIT_BATTLE_OVER,
    EXIT_OK,
    EXIT_TIMEOUT,
    CommanderTool,
    format_request,
)

MEMORY_LIMIT = 600
PROMPT_LIMIT = 10000
KEEP_DECISIONS = 2
DEFAULT_EVERY_S = 20.0
DEFAULT_MODEL = "haiku"
WAIT_TIMEOUT_S = 120.0
ASK_TIMEOUT_S = 30.0
MAX_WAIT_TIMEOUTS = 3
PLAN_MAX = 120
_SEND_KEYS = frozenset({"request_id", "plan", "orders"})

_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)

_INSTRUCTIONS = (
    "You command a Napoleon battle. Reply with the JSON only, no explanation.\n"
    "The JSON is the send format: "
    '{"plan": "<one line>", "orders": [ ... ]}.\n'
    "plan: one line, at most 100 characters.\n"
    "Each decision either sends at least one order, or names in the plan "
    "what you are waiting for and the trigger to act. "
    "Hold with no trigger is not allowed. At most about 8 orders.\n"
)


class ClaudeAsker(Protocol):
    def ask(self, prompt: str, *, model: str, system_prompt: str) -> ClaudeCliResult: ...


class CommanderAuto:
    """Wait, ask, send. A bad reply sends nothing; the bridge's silence rules cover that."""

    def __init__(
        self,
        tool: CommanderTool,
        files: CommanderFiles,
        client: ClaudeAsker,
        *,
        model: str = DEFAULT_MODEL,
        every_s: float = DEFAULT_EVERY_S,
        wait_timeout_s: float = WAIT_TIMEOUT_S,
        ask_timeout_s: float = ASK_TIMEOUT_S,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self._tool = tool
        self._files = files
        self._client = client
        self._model = model
        self._every_s = float(every_s)
        self._wait_timeout_s = float(wait_timeout_s)
        self._ask_timeout_s = float(ask_timeout_s)
        self._clock = clock
        self._sleep = sleep
        self._log = log if log is not None else (lambda _line: None)
        self._plan = ""
        self._trigger = ""
        self._recent: list[str] = []

    def run(self) -> int:
        last_started: float | None = None
        timeouts = 0
        while True:
            if last_started is not None:
                remaining = self._every_s - (self._clock() - last_started)
                if remaining > 0:
                    self._sleep(remaining)
            code, _text = self._tool.wait(self._wait_timeout_s)
            if code == EXIT_TIMEOUT:
                timeouts += 1
                self._log("auto: timed out waiting for a request (bridge not running?)\n")
                if timeouts >= MAX_WAIT_TIMEOUTS:
                    self._log(
                        "auto: stopped after 3 timeouts waiting for a request "
                        "(the battle run may have ended)\n"
                    )
                    return EXIT_TIMEOUT
                continue
            timeouts = 0
            if code == EXIT_BATTLE_OVER:
                self._log("battle over\n")
                return EXIT_BATTLE_OVER
            payload = self._latest_request()
            if payload is None:
                continue
            if payload.get("battle_over") is True:
                self._log("battle over\n")
                return EXIT_BATTLE_OVER
            last_started = self._clock()
            self._decide(payload)

    def system_prompt(self) -> str:
        """Playbook and menu. The same on every call, so the CLI can cache it."""
        playbook = self._tool.playbook().rstrip()
        menu = self._tool.menu().rstrip()
        return f"{_INSTRUCTIONS}\n## Playbook\n{playbook}\n\n## Menu\n{menu}\n"

    def user_prompt_for(self, payload: dict[str, object]) -> str:
        """Memory and the request. This is the part that changes each call."""
        memory = self.memory_text(payload)
        request = format_request(payload).rstrip()
        return f"## Memory\n{memory}\n\n## Request\n{request}\n"

    def prompt_for(self, payload: dict[str, object]) -> str:
        """System plus user text. Tests check the parts and the combined size."""
        return self.system_prompt() + "\n" + self.user_prompt_for(payload)

    def memory_text(self, payload: dict[str, object] | None = None) -> str:
        """Current plan, the last two decisions' orders, and the last rejections."""
        plan = self._plan
        if payload is not None:
            incoming = payload.get("plan")
            if isinstance(incoming, str) and incoming:
                plan = incoming
        lines = [f"plan: {plan}" if plan else "plan: (none)"]
        trigger = self._trigger or _trigger_from_plan(plan)
        lines.append(f"trigger: {trigger}" if trigger else "trigger: (none)")
        if not self._recent:
            lines.append("orders: none yet")
        else:
            for index, orders in enumerate(self._recent, start=1):
                lines.append(f"decision {index}: {orders}")
        rejected = _rejection_line(payload.get("last_result") if payload is not None else None)
        lines.append(rejected)
        text = "\n".join(lines)
        if len(text) <= MEMORY_LIMIT:
            return text
        return text[: MEMORY_LIMIT - 1] + "…"

    def _decide(self, payload: dict[str, object]) -> None:
        request_id = payload["request_id"]
        assert isinstance(request_id, int)
        system = self.system_prompt()
        prompt = self.user_prompt_for(payload)
        reply = self._ask(prompt, system)
        record: dict[str, object] = {
            "request_id": request_id,
            "model": self._model,
            "system_chars": len(system),
            "prompt_chars": len(prompt),
            "reply_chars": len(reply.text),
            "seconds": round(reply.seconds, 3),
        }
        if reply.input_tokens is not None:
            record["input_tokens"] = reply.input_tokens
        if reply.output_tokens is not None:
            record["output_tokens"] = reply.output_tokens
        if reply.cache_read_tokens is not None:
            record["cache_read_tokens"] = reply.cache_read_tokens
        if reply.cache_creation_tokens is not None:
            record["cache_creation_tokens"] = reply.cache_creation_tokens
        if reply.cost_usd is not None:
            record["cost_usd"] = reply.cost_usd
        if not reply.ok:
            reason = "timeout" if reply.timed_out else (reply.error or "no reply")
            record["sent"] = False
            record["error"] = reason
            self._write_log(record)
            self._log(f"auto: request {request_id}, no decision ({reason})\n")
            return
        raw = extract_decision(reply.text)
        if raw is None:
            record["sent"] = False
            record["error"] = "reply was not a decision"
            self._write_log(record)
            self._log(f"auto: request {request_id}, no decision (reply was not a decision)\n")
            return
        raw, plan_cut = clip_plan(raw)
        if plan_cut:
            record["plan_cut"] = True
            self._log(f"auto: request {request_id}, plan cut to {PLAN_MAX} characters\n")
        raw, dropped_keys = keep_send_keys(raw)
        if dropped_keys:
            record["dropped_keys"] = dropped_keys
            names = ", ".join(dropped_keys)
            self._log(f"auto: request {request_id}, dropped keys: {names}\n")
        code, text = self._tool.send(raw, request_id)
        if code != EXIT_OK:
            record["sent"] = False
            record["error"] = text.strip() or "send refused the decision"
            self._write_log(record)
            self._log(f"auto: request {request_id}, no decision ({record['error']})\n")
            return
        self._remember(raw)
        record["sent"] = True
        self._write_log(record)
        self._log(text if text.endswith("\n") else text + "\n")

    def _ask(self, prompt: str, system: str) -> ClaudeCliResult:
        """Ask the client, and give up if it never returns."""
        box: dict[str, ClaudeCliResult | Exception] = {}

        def worker() -> None:
            try:
                box["reply"] = self._client.ask(prompt, model=self._model, system_prompt=system)
            except Exception as exc:
                box["error"] = exc

        started = self._clock()
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        thread.join(self._ask_timeout_s)
        if thread.is_alive():
            return ClaudeCliResult(
                ok=False,
                timed_out=True,
                error="timeout",
                seconds=self._clock() - started,
            )
        error = box.get("error")
        if isinstance(error, Exception):
            return ClaudeCliResult(
                ok=False,
                error=str(error) or "no reply",
                seconds=self._clock() - started,
            )
        reply = box.get("reply")
        if isinstance(reply, ClaudeCliResult):
            return reply
        return ClaudeCliResult(
            ok=False,
            error="no reply",
            seconds=self._clock() - started,
        )

    def _remember(self, raw: str) -> None:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return
        if not isinstance(payload, dict):
            return
        plan = payload.get("plan")
        if isinstance(plan, str):
            self._plan = plan
            self._trigger = _trigger_from_plan(plan)
        orders = payload.get("orders")
        dumped = json.dumps(orders if isinstance(orders, list) else [], ensure_ascii=False)
        self._recent.append(dumped)
        self._recent = self._recent[-KEEP_DECISIONS:]

    def _latest_request(self) -> dict[str, object] | None:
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
        if last is None or request_id > last:
            self._files.write_last_seen(request_id)
        return payload

    def _write_log(self, record: dict[str, object]) -> None:
        self._files.append_jsonl(AUTO_LOG, record)


def extract_decision(text: str) -> str | None:
    """The JSON object in a reply. A ```json fence is allowed."""
    body = text.strip()
    fenced = _FENCE.search(body)
    if fenced is not None:
        body = fenced.group(1).strip()
    start = body.find("{")
    end = body.rfind("}")
    if start < 0 or end <= start:
        return None
    candidate = body[start : end + 1]
    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return json.dumps(payload, ensure_ascii=False)


def clip_plan(raw: str) -> tuple[str, bool]:
    """Cut plan to 120 characters so a long line is not thrown away."""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return raw, False
    if not isinstance(payload, dict):
        return raw, False
    plan = payload.get("plan")
    if not isinstance(plan, str) or len(plan) <= PLAN_MAX:
        return raw, False
    payload["plan"] = plan[:PLAN_MAX]
    return json.dumps(payload, ensure_ascii=False), True


def keep_send_keys(raw: str) -> tuple[str, list[str]]:
    """Keep only request_id, plan and orders. Extra keys from a model reply are dropped."""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return raw, []
    if not isinstance(payload, dict):
        return raw, []
    dropped = sorted(key for key in payload if key not in _SEND_KEYS)
    if not dropped:
        return raw, []
    kept = {key: payload[key] for key in ("request_id", "plan", "orders") if key in payload}
    return json.dumps(kept, ensure_ascii=False), dropped


def _trigger_from_plan(plan: str) -> str:
    """The plan names a wait or a trigger the next decision can check."""
    text = plan.strip()
    if not text:
        return ""
    lower = text.lower()
    if "wait" in lower or "trigger" in lower or " then " in lower:
        return text
    return ""


def _rejection_line(result: object) -> str:
    if not isinstance(result, dict):
        return "rejected: none"
    rejected = result.get("rejected")
    if not isinstance(rejected, list) or not rejected:
        return "rejected: none"
    parts: list[str] = []
    for item in rejected:
        if not isinstance(item, dict):
            parts.append("unreadable")
            continue
        reason = item.get("reason") or "rejected"
        order = item.get("order")
        label = "order"
        if isinstance(order, dict):
            action = order.get("action")
            unit = order.get("unit")
            if isinstance(action, str) and action:
                label = action
            if isinstance(unit, int) and not isinstance(unit, bool):
                label = f"{label} unit {unit}"
        parts.append(f"{label}: {reason}")
    return "rejected: " + "; ".join(parts)
