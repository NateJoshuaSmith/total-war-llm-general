import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from tw_general.clients.claude_cli import ClaudeCliClient, claude_argv, fallback_cli_path


def test_claude_argv_defaults_to_claude(monkeypatch) -> None:
    monkeypatch.delenv("TWLLM_CLAUDE_CMD", raising=False)
    monkeypatch.setattr(
        "tw_general.clients.claude_cli.shutil.which", lambda _name: "/usr/bin/claude"
    )
    assert claude_argv() == ["claude"]


def test_claude_argv_reads_the_env(monkeypatch) -> None:
    monkeypatch.setenv("TWLLM_CLAUDE_CMD", "/opt/claude/claude")
    assert claude_argv() == ["/opt/claude/claude"]


def test_claude_argv_keeps_windows_backslashes(monkeypatch) -> None:
    monkeypatch.setattr("tw_general.clients.claude_cli.os.name", "nt")
    monkeypatch.setenv("TWLLM_CLAUDE_CMD", r"C:\Tools\claude.exe")
    assert claude_argv() == [r"C:\Tools\claude.exe"]


def test_claude_argv_falls_back_when_claude_is_not_on_path(monkeypatch, tmp_path: Path) -> None:
    fallback = tmp_path / "claude.exe"
    fallback.write_text("", encoding="utf-8")
    monkeypatch.delenv("TWLLM_CLAUDE_CMD", raising=False)
    monkeypatch.setattr("tw_general.clients.claude_cli.shutil.which", lambda _name: None)
    monkeypatch.setattr("tw_general.clients.claude_cli.fallback_cli_path", lambda: fallback)
    assert claude_argv() == [str(fallback)]


def test_claude_argv_stays_claude_when_the_fallback_is_missing(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("TWLLM_CLAUDE_CMD", raising=False)
    monkeypatch.setattr("tw_general.clients.claude_cli.shutil.which", lambda _name: None)
    monkeypatch.setattr(
        "tw_general.clients.claude_cli.fallback_cli_path",
        lambda: tmp_path / "missing.exe",
    )
    assert claude_argv() == ["claude"]


def test_fallback_cli_path_is_under_the_home_folder() -> None:
    assert fallback_cli_path() == Path.home() / ".local" / "bin" / "claude.exe"


def test_ask_runs_print_mode_with_the_prompt_on_stdin() -> None:
    captured: dict[str, object] = {}
    repo = Path.cwd().resolve()

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["input"] = kwargs.get("input")
        captured["timeout"] = kwargs.get("timeout")
        captured["cwd"] = kwargs.get("cwd")
        cwd = Path(str(kwargs.get("cwd"))).resolve()
        captured["cwd_empty"] = cwd.is_dir() and not any(cwd.iterdir())
        captured["cwd_has_claude_md"] = (cwd / "CLAUDE.md").exists()
        envelope = {
            "result": '{"plan": "hold", "orders": []}',
            "is_error": False,
            "usage": {
                "input_tokens": 11,
                "output_tokens": 7,
                "cache_read_input_tokens": 9,
                "cache_creation_input_tokens": 2,
            },
            "total_cost_usd": 0.02,
        }
        return SimpleNamespace(returncode=0, stdout=json.dumps(envelope), stderr="")

    client = ClaudeCliClient(["claude"], run=fake_run, clock=lambda: 1.0)
    reply = client.ask("decide now", model="sonnet", system_prompt="playbook and menu")
    cmd = captured["cmd"]
    assert isinstance(cmd, list)
    assert cmd[:2] == ["claude", "-p"]
    assert "--model" in cmd and "sonnet" in cmd
    assert "--output-format" in cmd and "json" in cmd
    assert "--system-prompt" in cmd and "playbook and menu" in cmd
    assert "--tools" in cmd and "" in cmd
    assert "--disallowedTools" in cmd and "*" in cmd
    assert "--max-turns" in cmd and "1" in cmd
    assert "--setting-sources" in cmd
    assert "--strict-mcp-config" in cmd
    assert "--no-session-persistence" in cmd
    setting_at = cmd.index("--setting-sources")
    assert cmd[setting_at + 1] == ""
    tools_at = cmd.index("--tools")
    assert cmd[tools_at + 1] == ""
    assert captured["input"] == "decide now"
    assert captured["timeout"] == 30.0
    cwd = Path(str(captured["cwd"])).resolve()
    assert cwd != repo
    assert repo not in cwd.parents
    assert captured["cwd_empty"] is True
    assert captured["cwd_has_claude_md"] is False
    assert reply.ok is True
    assert reply.text == '{"plan": "hold", "orders": []}'
    assert reply.input_tokens == 11
    assert reply.output_tokens == 7
    assert reply.cache_read_tokens == 9
    assert reply.cache_creation_tokens == 2
    assert reply.cost_usd == 0.02


def test_timeout_is_not_ok() -> None:
    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 30))

    client = ClaudeCliClient(["claude"], run=fake_run, clock=lambda: 0.0)
    reply = client.ask("decide now", model="haiku", system_prompt="playbook")
    assert reply.ok is False
    assert reply.timed_out is True


def test_nonzero_exit_is_not_ok() -> None:
    def fake_run(cmd, **kwargs):
        return SimpleNamespace(returncode=2, stdout="", stderr="not logged in")

    client = ClaudeCliClient(["claude"], run=fake_run, clock=lambda: 0.0)
    reply = client.ask("decide now", model="haiku", system_prompt="playbook")
    assert reply.ok is False
    assert reply.exit_code == 2
    assert "not logged in" in reply.error
