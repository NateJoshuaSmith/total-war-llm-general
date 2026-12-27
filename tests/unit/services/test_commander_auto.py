import json
import threading
from pathlib import Path

from tw_general.models.claude_cli import ClaudeCliResult
from tw_general.repositories.commander_files import AUTO_LOG, CommanderFiles
from tw_general.repositories.playbook import (
    PlaybookRepository,
    packaged_playbook,
    packaged_wing_playbook,
)
from tw_general.services.commander_auto import (
    KEEP_DECISIONS,
    MEMORY_LIMIT,
    PLAN_MAX,
    PROMPT_LIMIT,
    CommanderAuto,
    clip_plan,
    extract_decision,
    keep_send_keys,
)
from tw_general.services.commander_tool import EXIT_BATTLE_OVER, EXIT_TIMEOUT, CommanderTool
from tw_general.services.report import build_report
from tw_general.services.state_parser import parse_state

REPLAY = Path(__file__).resolve().parents[2] / "fixtures" / "replay"


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class _FakeClient:
    def __init__(self, replies: list[ClaudeCliResult], clock: _Clock | None = None) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []
        self.system_prompts: list[str] = []
        self.models: list[str] = []
        self._clock = clock
        self.on_ask = None

    def ask(self, prompt: str, *, model: str, system_prompt: str) -> ClaudeCliResult:
        self.prompts.append(prompt)
        self.system_prompts.append(system_prompt)
        self.models.append(model)
        if self._clock is not None:
            self._clock.now += 5.0
        if self.on_ask is not None:
            self.on_ask(len(self.prompts))
        if not self.replies:
            return ClaudeCliResult(ok=False, error="no canned reply")
        return self.replies.pop(0)


def _ok(text: str, **extra: object) -> ClaudeCliResult:
    payload: dict[str, object] = {"ok": True, "text": text, "seconds": 5.0}
    payload.update(extra)
    return ClaudeCliResult.model_validate(payload)


def _write_request(folder: Path, request_id: int, **extra: object) -> None:
    payload: dict[str, object] = {
        "request_id": request_id,
        "battle_over": False,
        "report": "tick 4\nours a2 line 100%\n",
        "plan": "hold the ridge",
        "last_result": None,
    }
    payload.update(extra)
    (folder / "request.json").write_text(json.dumps(payload), encoding="utf-8")


def _loop(
    tmp_path: Path,
    client: _FakeClient,
    clock: _Clock,
    *,
    wing: str | None = None,
    every_s: float = 20.0,
    playbook: Path | None = None,
    ask_timeout_s: float = 30.0,
    log: list[str] | None = None,
) -> tuple[CommanderAuto, Path]:
    folder = tmp_path / "commander"
    if wing is not None:
        folder = folder / wing
    folder.mkdir(parents=True)
    book = playbook if playbook is not None else packaged_playbook()
    files = CommanderFiles(folder)
    tool = CommanderTool(
        files,
        PlaybookRepository(book),
        clock=clock,
        sleep=clock.sleep,
        poll_s=0.5,
        wing=wing,
    )
    auto = CommanderAuto(
        tool,
        files,
        client,
        every_s=every_s,
        wait_timeout_s=0.0,
        ask_timeout_s=ask_timeout_s,
        clock=clock,
        sleep=clock.sleep,
        log=(lambda line: log.append(line)) if log is not None else (lambda _line: None),
    )
    return auto, folder


def _log_lines(folder: Path) -> list[dict[str, object]]:
    path = folder / AUTO_LOG
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_extract_bare_and_fenced_json() -> None:
    bare = '{"plan": "hold", "orders": []}'
    fenced = '```json\n{"plan": "hold", "orders": []}\n```'
    assert json.loads(extract_decision(bare) or "") == {"plan": "hold", "orders": []}
    assert json.loads(extract_decision(fenced) or "") == {"plan": "hold", "orders": []}
    assert extract_decision("not a decision") is None


def test_clip_plan_cuts_to_120_characters() -> None:
    long_plan = "x" * 150
    clipped, cut = clip_plan(json.dumps({"plan": long_plan, "orders": []}))
    assert cut is True
    assert json.loads(clipped)["plan"] == "x" * PLAN_MAX
    same, cut = clip_plan(json.dumps({"plan": "hold", "orders": []}))
    assert cut is False
    assert json.loads(same)["plan"] == "hold"


def test_keep_send_keys_drops_extra_fields() -> None:
    kept, dropped = keep_send_keys(json.dumps({"plan": "hold", "orders": [], "reasoning": "quiet"}))
    assert dropped == ["reasoning"]
    assert json.loads(kept) == {"plan": "hold", "orders": []}
    same, dropped = keep_send_keys(json.dumps({"plan": "hold", "orders": []}))
    assert dropped == []
    assert json.loads(same) == {"plan": "hold", "orders": []}


def test_prompt_contains_playbook_menu_memory_and_report(tmp_path: Path) -> None:
    clock = _Clock()
    client = _FakeClient([])
    auto, folder = _loop(tmp_path, client, clock)
    _write_request(folder, 4)
    payload = {
        "request_id": 4,
        "tick": 4,
        "plan": "hold the ridge",
        "report": "tick 4\nours a2 line 100%\n",
        "last_result": None,
    }
    system = auto.system_prompt()
    user = auto.user_prompt_for(payload)
    prompt = auto.prompt_for(payload)
    assert "+z is north" in system
    assert "\nmove\n" in system
    assert "JSON only" in system
    assert "no explanation" in system
    assert "plan: one line, at most 100 characters" in system
    assert "8 orders" in system
    assert "trigger" in system
    assert "line_attack" in system
    assert "plan: hold the ridge" in user
    assert "trigger:" in user
    assert "ours a2 line 100%" in user
    assert "+z is north" not in user
    assert "plan: hold the ridge" not in system
    assert system + "\n" + user == prompt
    assert auto.system_prompt() == system


def test_prompt_stays_under_the_limit_for_replay_fixtures(tmp_path: Path) -> None:
    clock = _Clock()
    auto, _folder = _loop(tmp_path, _FakeClient([]), clock)
    folders = sorted(path for path in REPLAY.iterdir() if path.is_dir())
    assert folders
    for folder in folders:
        for path in sorted(folder.glob("*.txt")):
            report = build_report(parse_state(path.read_bytes().decode("ascii")))
            prompt = auto.prompt_for(
                {
                    "request_id": 1,
                    "tick": 1,
                    "plan": "hold the ridge",
                    "report": report,
                    "last_result": {
                        "request_id": 1,
                        "accepted": [],
                        "rejected": [{"order": {"action": "move", "unit": 1}, "reason": "stale"}],
                    },
                }
            )
            assert len(prompt) < PROMPT_LIMIT, f"{path} prompt is {len(prompt)} chars"


def test_memory_keeps_only_the_last_two_decisions(tmp_path: Path) -> None:
    clock = _Clock()
    move1 = _ok('{"plan": "step", "orders": [{"action": "halt", "unit": 1}]}')
    move2 = _ok('{"plan": "step", "orders": [{"action": "halt", "unit": 2}]}')
    move3 = _ok('{"plan": "step", "orders": [{"action": "halt", "unit": 3}]}')
    move4 = _ok('{"plan": "step", "orders": [{"action": "halt", "unit": 4}]}')
    client = _FakeClient([move1, move2, move3, move4])
    auto, folder = _loop(tmp_path, client, clock, every_s=0.0)

    def on_ask(count: int) -> None:
        if count < 4:
            _write_request(folder, count + 1)
        else:
            _write_request(folder, 5, battle_over=True)

    client.on_ask = on_ask
    _write_request(folder, 1)
    assert auto.run() == EXIT_BATTLE_OVER
    fourth = client.prompts[3]
    memory = fourth.split("## Memory", 1)[1].split("## Request", 1)[0]
    assert '"unit": 1' not in memory
    assert '"unit": 2' in memory
    assert '"unit": 3' in memory
    assert '"unit": 4' not in memory
    assert KEEP_DECISIONS == 2
    assert len(auto.memory_text()) <= MEMORY_LIMIT


def test_memory_keeps_the_last_trigger(tmp_path: Path) -> None:
    clock = _Clock()
    wait = _ok(
        '{"plan": "waiting for their cavalry to commit, then line_attack a1.1.4", "orders": []}'
    )
    step = _ok('{"plan": "step", "orders": [{"action": "halt", "unit": 1}]}')
    client = _FakeClient([wait, step])
    auto, folder = _loop(tmp_path, client, clock, every_s=0.0)

    def on_ask(count: int) -> None:
        if count == 1:
            _write_request(folder, 2)
        else:
            _write_request(folder, 3, battle_over=True)

    client.on_ask = on_ask
    _write_request(folder, 1)
    assert auto.run() == EXIT_BATTLE_OVER
    memory = auto.memory_text()
    assert "trigger: (none)" in memory
    assert "waiting for their cavalry to commit" not in memory
    assert len(memory) <= MEMORY_LIMIT


def test_memory_replaces_the_trigger_when_the_plan_names_one(tmp_path: Path) -> None:
    clock = _Clock()
    wait = _ok(
        '{"plan": "waiting for their cavalry to commit, then line_attack a1.1.4", "orders": []}'
    )
    client = _FakeClient([wait])
    auto, folder = _loop(tmp_path, client, clock, every_s=0.0)

    def on_ask(count: int) -> None:
        _write_request(folder, 2, battle_over=True)

    client.on_ask = on_ask
    _write_request(folder, 1)
    assert auto.run() == EXIT_BATTLE_OVER
    memory = auto.memory_text()
    assert "trigger: waiting for their cavalry to commit, then line_attack a1.1.4" in memory
    assert len(memory) <= MEMORY_LIMIT


def test_fenced_and_bare_replies_are_sent(tmp_path: Path) -> None:
    clock = _Clock()
    client = _FakeClient(
        [
            _ok('{"plan": "hold", "orders": []}'),
            _ok('```json\n{"plan": "step", "orders": [{"action": "halt", "unit": 1}]}\n```'),
        ]
    )
    auto, folder = _loop(tmp_path, client, clock, every_s=0.0)

    def on_ask(count: int) -> None:
        if count == 1:
            _write_request(folder, 2)
        else:
            _write_request(folder, 3, battle_over=True)

    client.on_ask = on_ask
    _write_request(folder, 1)
    assert auto.run() == EXIT_BATTLE_OVER
    saved = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
    assert saved["request_id"] == 2
    assert saved["plan"] == "step"
    lines = _log_lines(folder)
    assert [line["sent"] for line in lines] == [True, True]
    assert lines[0]["model"] == "haiku"
    assert lines[0]["system_chars"] > 0
    assert lines[0]["prompt_chars"] > 0
    assert lines[0]["reply_chars"] > 0
    assert "+z is north" in client.system_prompts[0]
    assert "ours a2 line 100%" in client.prompts[0]
    assert "+z is north" not in client.prompts[0]


def test_garbage_timeout_and_nonzero_send_nothing(tmp_path: Path) -> None:
    clock = _Clock()
    client = _FakeClient(
        [
            _ok("I think we should hold"),
            ClaudeCliResult(ok=False, timed_out=True, error="timeout", seconds=30.0),
            ClaudeCliResult(ok=False, exit_code=2, error="exit 2", seconds=0.2),
        ]
    )
    auto, folder = _loop(tmp_path, client, clock, every_s=0.0)

    def on_ask(count: int) -> None:
        if count < 3:
            _write_request(folder, count + 1)
        else:
            _write_request(folder, 4, battle_over=True)

    client.on_ask = on_ask
    _write_request(folder, 1)
    assert auto.run() == EXIT_BATTLE_OVER
    assert not (folder / "decision.json").exists()
    lines = _log_lines(folder)
    assert len(lines) == 3
    assert all(line["sent"] is False for line in lines)
    assert lines[0]["error"] == "reply was not a decision"
    assert lines[1]["error"] == "timeout"
    assert lines[2]["error"] == "exit 2"


def test_every_spacing_waits_between_decisions(tmp_path: Path) -> None:
    clock = _Clock()
    client = _FakeClient(
        [
            _ok('{"plan": "hold", "orders": []}'),
            _ok('{"plan": "hold", "orders": []}'),
        ],
        clock=clock,
    )
    auto, folder = _loop(tmp_path, client, clock, every_s=20.0)

    def on_ask(count: int) -> None:
        if count == 1:
            _write_request(folder, 2)
        else:
            _write_request(folder, 3, battle_over=True)

    client.on_ask = on_ask
    _write_request(folder, 1)
    assert auto.run() == EXIT_BATTLE_OVER
    assert 15.0 in clock.sleeps


def test_stale_requests_are_skipped(tmp_path: Path) -> None:
    clock = _Clock()
    client = _FakeClient(
        [
            _ok('{"plan": "hold", "orders": []}'),
            _ok('{"plan": "later", "orders": []}'),
        ],
        clock=clock,
    )
    auto, folder = _loop(tmp_path, client, clock, every_s=20.0)

    def on_ask(count: int) -> None:
        if count == 1:
            _write_request(folder, 2)
        else:
            _write_request(folder, 6, battle_over=True)

    def sleep(seconds: float) -> None:
        clock.sleep(seconds)
        if (folder / "request.json").is_file():
            payload = json.loads((folder / "request.json").read_text(encoding="utf-8"))
            if payload.get("request_id") == 2:
                _write_request(folder, 5)

    auto._sleep = sleep
    client.on_ask = on_ask
    _write_request(folder, 1)
    assert auto.run() == EXIT_BATTLE_OVER
    saved = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
    assert saved["request_id"] == 5
    assert saved["plan"] == "later"


def test_wing_uses_the_wing_folder_and_wing_playbook(tmp_path: Path) -> None:
    clock = _Clock()
    client = _FakeClient([_ok('{"plan": "hold", "orders": []}')])
    auto, folder = _loop(
        tmp_path,
        client,
        clock,
        wing="left",
        every_s=0.0,
        playbook=packaged_wing_playbook(),
    )
    root = tmp_path / "commander"
    _write_request(
        root,
        9,
        report="general report\n",
    )

    def on_ask(count: int) -> None:
        _write_request(folder, 4, battle_over=True, wing="left", intent="Hold the flank")

    client.on_ask = on_ask
    _write_request(folder, 3, wing="left", intent="Hold the flank", report="wing report\n")
    assert auto.run() == EXIT_BATTLE_OVER
    system = client.system_prompts[0]
    prompt = client.prompts[0]
    assert "You command one wing" in system
    assert "Commanding wings" not in system
    assert "wing report" in prompt
    assert "assign" not in system.split("## Menu", 1)[1]
    assert (folder / "decision.json").is_file()
    assert not (root / "decision.json").exists()
    assert "intent: Hold the flank" in prompt


def test_battle_over_stops_the_loop(tmp_path: Path) -> None:
    clock = _Clock()
    client = _FakeClient([_ok('{"plan": "hold", "orders": []}')])
    auto, folder = _loop(tmp_path, client, clock, every_s=0.0)
    _write_request(folder, 8, battle_over=True)
    assert auto.run() == EXIT_BATTLE_OVER
    assert client.prompts == []
    assert not (folder / "decision.json").exists()


def test_three_wait_timeouts_stop_the_loop(tmp_path: Path) -> None:
    clock = _Clock()
    client = _FakeClient([])
    auto, folder = _loop(tmp_path, client, clock, every_s=0.0)
    logs: list[str] = []
    auto._log = logs.append
    assert auto.run() == EXIT_TIMEOUT
    assert client.prompts == []
    assert not (folder / "decision.json").exists()
    assert any("timed out waiting for a request" in line for line in logs)
    assert any("stopped after 3 timeouts" in line for line in logs)


def test_a_request_resets_the_timeout_count(tmp_path: Path) -> None:
    clock = _Clock()
    client = _FakeClient([_ok('{"plan": "hold", "orders": []}')])
    auto, folder = _loop(tmp_path, client, clock, every_s=0.0)
    waits = {"n": 0}
    real_wait = auto._tool.wait

    def wait(timeout: float) -> tuple[int, str]:
        waits["n"] += 1
        if waits["n"] in (1, 2):
            return EXIT_TIMEOUT, "timed out\n"
        if waits["n"] == 3:
            _write_request(folder, 1)
        elif waits["n"] == 4:
            _write_request(folder, 2, battle_over=True)
        return real_wait(timeout)

    auto._tool.wait = wait  # type: ignore[method-assign]
    assert auto.run() == EXIT_BATTLE_OVER
    assert client.prompts
    saved = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
    assert saved["plan"] == "hold"


def test_a_reply_with_reasoning_still_sends_its_orders(tmp_path: Path) -> None:
    clock = _Clock()
    client = _FakeClient(
        [
            _ok(
                json.dumps(
                    {
                        "plan": "hold",
                        "orders": [{"action": "halt", "unit": 1}],
                        "reasoning": "the ridge is quiet",
                    }
                )
            )
        ]
    )
    auto, folder = _loop(tmp_path, client, clock, every_s=0.0)
    logs: list[str] = []
    auto._log = logs.append

    def on_ask(count: int) -> None:
        _write_request(folder, 2, battle_over=True)

    client.on_ask = on_ask
    _write_request(folder, 1)
    assert auto.run() == EXIT_BATTLE_OVER
    saved = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
    assert saved["plan"] == "hold"
    assert saved["orders"] == [{"action": "halt", "unit": 1}]
    assert "reasoning" not in saved
    line = _log_lines(folder)[0]
    assert line["sent"] is True
    assert line["dropped_keys"] == ["reasoning"]
    assert any("dropped keys: reasoning" in item for item in logs)


def test_a_long_plan_is_cut_and_sent(tmp_path: Path) -> None:
    clock = _Clock()
    long_plan = "hold the ridge and keep the guns firing " + ("x" * 100)
    client = _FakeClient([_ok(json.dumps({"plan": long_plan, "orders": []}))])
    auto, folder = _loop(tmp_path, client, clock, every_s=0.0)
    logs: list[str] = []
    auto._log = logs.append

    def on_ask(count: int) -> None:
        _write_request(folder, 2, battle_over=True)

    client.on_ask = on_ask
    _write_request(folder, 1)
    assert auto.run() == EXIT_BATTLE_OVER
    saved = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
    assert saved["plan"] == long_plan[:PLAN_MAX]
    assert len(saved["plan"]) == PLAN_MAX
    line = _log_lines(folder)[0]
    assert line["sent"] is True
    assert line["plan_cut"] is True
    assert any("plan cut to 120 characters" in item for item in logs)


def test_usage_is_logged_when_the_cli_gives_it(tmp_path: Path) -> None:
    clock = _Clock()
    client = _FakeClient(
        [
            _ok(
                '{"plan": "hold", "orders": []}',
                input_tokens=100,
                output_tokens=20,
                cache_read_tokens=80,
                cache_creation_tokens=20,
                cost_usd=0.01,
            )
        ]
    )
    auto, folder = _loop(tmp_path, client, clock, every_s=0.0)

    def on_ask(count: int) -> None:
        _write_request(folder, 2, battle_over=True)

    client.on_ask = on_ask
    _write_request(folder, 1)
    assert auto.run() == EXIT_BATTLE_OVER
    line = _log_lines(folder)[0]
    assert line["input_tokens"] == 100
    assert line["output_tokens"] == 20
    assert line["cache_read_tokens"] == 80
    assert line["cache_creation_tokens"] == 20
    assert line["cost_usd"] == 0.01
    assert line["seconds"] == 5.0


def test_a_hanging_client_times_out_and_the_loop_carries_on(tmp_path: Path) -> None:
    clock = _Clock()
    hang = threading.Event()
    logs: list[str] = []

    class _HangThenReply:
        def __init__(self) -> None:
            self.calls = 0

        def ask(self, prompt: str, *, model: str, system_prompt: str) -> ClaudeCliResult:
            del prompt, model, system_prompt
            self.calls += 1
            if self.calls == 1:
                hang.wait()
                return ClaudeCliResult(ok=False, error="late")
            return _ok('{"plan": "hold", "orders": []}')

    client = _HangThenReply()
    auto, folder = _loop(
        tmp_path,
        client,  # type: ignore[arg-type]
        clock,
        every_s=0.0,
        ask_timeout_s=0.2,
        log=logs,
    )

    def on_wait() -> None:
        if client.calls == 1:
            _write_request(folder, 2)
        elif client.calls >= 2:
            _write_request(folder, 3, battle_over=True)

    original_wait = auto._tool.wait

    def wait(timeout: float) -> tuple[int, str]:
        on_wait()
        return original_wait(timeout)

    auto._tool.wait = wait  # type: ignore[method-assign]
    _write_request(folder, 1)
    assert auto.run() == EXIT_BATTLE_OVER
    hang.set()
    lines = _log_lines(folder)
    assert len(lines) == 2
    assert lines[0]["sent"] is False
    assert lines[0]["error"] == "timeout"
    assert lines[1]["sent"] is True
    assert any("timeout" in line for line in logs)
    assert (folder / "decision.json").exists()
