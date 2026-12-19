"""One short Claude Code CLI call in print mode. No API client."""

import json
import os
import shlex
import subprocess
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from tw_general.models.claude_cli import ClaudeCliResult

DEFAULT_COMMAND = "claude"
TIMEOUT_S = 40.0
ENV_COMMAND = "TWLLM_CLAUDE_CMD"


def claude_argv(command: str | None = None) -> list[str]:
    """The executable (and any extra words) from TWLLM_CLAUDE_CMD, or `claude`."""
    raw = (command if command is not None else os.environ.get(ENV_COMMAND, DEFAULT_COMMAND)).strip()
    if not raw:
        raw = DEFAULT_COMMAND
    path = Path(raw)
    if path.is_file():
        return [str(path)]
    return shlex.split(raw, posix=os.name != "nt")


class ClaudeCliClient:
    """Runs `claude -p` once, with the prompt on stdin and no tools."""

    def __init__(
        self,
        command: Sequence[str] | None = None,
        *,
        timeout_s: float = TIMEOUT_S,
        clock: Callable[[], float] = time.monotonic,
        run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self._command = list(command) if command is not None else claude_argv()
        self._timeout_s = timeout_s
        self._clock = clock
        self._run = run

    def ask(self, prompt: str, *, model: str) -> ClaudeCliResult:
        args = [
            *self._command,
            "-p",
            "--model",
            model,
            "--output-format",
            "json",
            "--tools",
            "",
            "--disallowedTools",
            "*",
            "--max-turns",
            "1",
            "--no-session-persistence",
        ]
        started = self._clock()
        try:
            completed = self._run(
                args,
                input=prompt,
                capture_output=True,
                text=True,
                timeout=self._timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return ClaudeCliResult(
                ok=False,
                seconds=self._clock() - started,
                timed_out=True,
                error="timeout",
            )
        except OSError as exc:
            return ClaudeCliResult(
                ok=False,
                seconds=self._clock() - started,
                error=exc.strerror or "could not start the Claude CLI",
            )
        seconds = self._clock() - started
        stdout = completed.stdout or ""
        if completed.returncode != 0:
            detail = (completed.stderr or stdout).strip() or f"exit {completed.returncode}"
            return ClaudeCliResult(
                ok=False,
                text=stdout,
                seconds=seconds,
                exit_code=completed.returncode,
                error=detail,
            )
        return _from_stdout(stdout, seconds, completed.returncode)


def _from_stdout(stdout: str, seconds: float, exit_code: int) -> ClaudeCliResult:
    payload = _parse_envelope(stdout)
    if payload is None:
        text = stdout.strip()
        if not text:
            return ClaudeCliResult(
                ok=False,
                seconds=seconds,
                exit_code=exit_code,
                error="empty reply",
            )
        return ClaudeCliResult(ok=True, text=text, seconds=seconds, exit_code=exit_code)
    if payload.get("is_error") is True:
        result = payload.get("result")
        detail = result if isinstance(result, str) and result else "CLI reported an error"
        return ClaudeCliResult(
            ok=False,
            text=detail,
            seconds=seconds,
            exit_code=exit_code,
            error=detail,
            **_usage(payload),
        )
    result = payload.get("result")
    text = result if isinstance(result, str) else ""
    if not text.strip():
        return ClaudeCliResult(
            ok=False,
            seconds=seconds,
            exit_code=exit_code,
            error="empty reply",
            **_usage(payload),
        )
    return ClaudeCliResult(
        ok=True,
        text=text,
        seconds=seconds,
        exit_code=exit_code,
        **_usage(payload),
    )


def _parse_envelope(stdout: str) -> dict[str, object] | None:
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError:
        return None
    if isinstance(payload, dict) and ("result" in payload or "is_error" in payload):
        return payload
    return None


def _usage(payload: dict[str, object]) -> dict[str, int | float | None]:
    usage = payload.get("usage")
    input_tokens = None
    output_tokens = None
    if isinstance(usage, dict):
        input_tokens = _as_int(usage.get("input_tokens"))
        output_tokens = _as_int(usage.get("output_tokens"))
    cost = payload.get("total_cost_usd")
    cost_usd = float(cost) if isinstance(cost, int | float) and not isinstance(cost, bool) else None
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": cost_usd,
    }


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
