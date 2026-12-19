import json
import subprocess
from types import SimpleNamespace

from tw_general.clients.claude_cli import ClaudeCliClient, claude_argv


def test_claude_argv_defaults_to_claude(monkeypatch) -> None:
    monkeypatch.delenv("TWLLM_CLAUDE_CMD", raising=False)
    assert claude_argv() == ["claude"]


def test_claude_argv_reads_the_env(monkeypatch) -> None:
    monkeypatch.setenv("TWLLM_CLAUDE_CMD", "C:\\Tools\\claude.exe")
    assert claude_argv() == ["C:\\Tools\\claude.exe"]


def test_ask_runs_print_mode_with_the_prompt_on_stdin() -> None:
    captured: dict[str, object] = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["input"] = kwargs.get("input")
        captured["timeout"] = kwargs.get("timeout")
        envelope = {
            "result": '{"plan": "hold", "orders": []}',
            "is_error": False,
            "usage": {"input_tokens": 11, "output_tokens": 7},
            "total_cost_usd": 0.02,
        }
        return SimpleNamespace(returncode=0, stdout=json.dumps(envelope), stderr="")

    client = ClaudeCliClient(["claude"], run=fake_run, clock=lambda: 1.0)
    reply = client.ask("decide now", model="sonnet")
    cmd = captured["cmd"]
    assert isinstance(cmd, list)
    assert cmd[:2] == ["claude", "-p"]
    assert "--model" in cmd and "sonnet" in cmd
    assert "--output-format" in cmd and "json" in cmd
    assert "--tools" in cmd and "" in cmd
    assert "--disallowedTools" in cmd and "*" in cmd
    assert "--no-session-persistence" in cmd
    assert captured["input"] == "decide now"
    assert captured["timeout"] == 40.0
    assert reply.ok is True
    assert reply.text == '{"plan": "hold", "orders": []}'
    assert reply.input_tokens == 11
    assert reply.output_tokens == 7
    assert reply.cost_usd == 0.02


def test_timeout_is_not_ok() -> None:
    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 40))

    client = ClaudeCliClient(["claude"], run=fake_run, clock=lambda: 0.0)
    reply = client.ask("decide now", model="sonnet")
    assert reply.ok is False
    assert reply.timed_out is True


def test_nonzero_exit_is_not_ok() -> None:
    def fake_run(cmd, **kwargs):
        return SimpleNamespace(returncode=2, stdout="", stderr="not logged in")

    client = ClaudeCliClient(["claude"], run=fake_run, clock=lambda: 0.0)
    reply = client.ask("decide now", model="sonnet")
    assert reply.ok is False
    assert reply.exit_code == 2
    assert "not logged in" in reply.error
