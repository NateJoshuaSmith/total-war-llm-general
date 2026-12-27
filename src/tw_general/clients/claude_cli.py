"""One short Claude Code CLI call in print mode. No API client."""

import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from tw_general.models.claude_cli import ClaudeCliResult

DEFAULT_COMMAND = "claude"
TIMEOUT_S = 30.0
ENV_COMMAND = "TWLLM_CLAUDE_CMD"
FALLBACK_CLI = Path(".local") / "bin" / "claude.exe"


def fallback_cli_path() -> Path:
    """Nathan's Windows install path: %USERPROFILE%\\.local\\bin\\claude.exe."""
    return Path.home() / FALLBACK_CLI


def claude_argv(command: str | None = None) -> list[str]:
    """The executable from TWLLM_CLAUDE_CMD, PATH, or the local fallback."""
    if command is not None:
        return _split_command(command)
    env = os.environ.get(ENV_COMMAND, "").strip()
    if env:
        return _split_command(env)
    if shutil.which(DEFAULT_COMMAND):
        return [DEFAULT_COMMAND]
    fallback = fallback_cli_path()
    if fallback.is_file():
        return [str(fallback)]
    return [DEFAULT_COMMAND]


def _split_command(raw: str) -> list[str]:
    text = raw.strip() or DEFAULT_COMMAND
    path = Path(text)
    if path.is_file():
        return [str(path)]
    return shlex.split(text, posix=os.name != "nt")


class ClaudeCliClient:
    """Runs `claude -p` once, with our system prompt and no tools."""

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

    def ask(self, prompt: str, *, model: str, system_prompt: str = "") -> ClaudeCliResult:
        args = [
            *self._command,
            "-p",
            "--model",
            model,
            "--output-format",
            "json",
            "--system-prompt",
            system_prompt,
            "--tools",
            "",
            "--disallowedTools",
            "*",
            "--max-turns",
            "1",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
        ]
        started = self._clock()
        try:
            with tempfile.TemporaryDirectory(prefix="twllm-claude-") as cwd:
                completed = self._run_cli(args, prompt, cwd)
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

    def _run_cli(
        self,
        args: list[str],
        prompt: str,
        cwd: str,
    ) -> subprocess.CompletedProcess[str]:
        if self._run is not subprocess.run:
            return self._run(
                args,
                input=prompt,
                capture_output=True,
                text=True,
                timeout=self._timeout_s,
                check=False,
                cwd=cwd,
            )
        proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=cwd,
        )
        try:
            stdout, stderr = proc.communicate(input=prompt, timeout=self._timeout_s)
        except subprocess.TimeoutExpired:
            _kill_process_tree(proc)
            try:
                proc.communicate(timeout=2)
            except (subprocess.TimeoutExpired, OSError, ValueError):
                pass
            raise
        return subprocess.CompletedProcess(args, proc.returncode or 0, stdout, stderr)


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    """Stop the CLI and any child that would keep the pipes open."""
    if proc.pid is None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
    else:
        proc.kill()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()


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
    cache_read_tokens = None
    cache_creation_tokens = None
    if isinstance(usage, dict):
        input_tokens = _as_int(usage.get("input_tokens"))
        output_tokens = _as_int(usage.get("output_tokens"))
        cache_read_tokens = _as_int(usage.get("cache_read_input_tokens"))
        cache_creation_tokens = _as_int(usage.get("cache_creation_input_tokens"))
    cost = payload.get("total_cost_usd")
    cost_usd = float(cost) if isinstance(cost, int | float) and not isinstance(cost, bool) else None
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read_tokens,
        "cache_creation_tokens": cache_creation_tokens,
        "cost_usd": cost_usd,
    }


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
