import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import get_args

from pydantic import TypeAdapter

from tw_general.models.commander import AssignOrder, CommanderDecision, IntentOrder
from tw_general.models.decision import OrderIntent
from tw_general.repositories.commander_files import CommanderFiles
from tw_general.repositories.playbook import (
    PlaybookRepository,
    packaged_playbook,
    packaged_wing_playbook,
)
from tw_general.services.commander_menu import menu_text
from tw_general.services.commander_tool import (
    EXIT_BAD_DECISION,
    EXIT_BATTLE_OVER,
    EXIT_OK,
    EXIT_TIMEOUT,
    POLL_S,
    CommanderTool,
)
from tw_general.services.order_validator import MAX_WIDTH_M, MIN_WIDTH_M

_SRC = Path(__file__).resolve().parents[3] / "src" / "tw_general"


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _tool(
    tmp_path: Path,
    *,
    clock: Callable[[], float] | None = None,
    now: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
    poll_s: float | None = None,
) -> tuple[CommanderTool, Path]:
    folder = tmp_path / "commander"
    folder.mkdir()
    book = tmp_path / "playbook.md"
    book.write_text("keep the line\n", encoding="utf-8")
    tool = CommanderTool(
        CommanderFiles(folder),
        PlaybookRepository(book),
        clock=time.monotonic if clock is None else clock,
        now=time.time if now is None else now,
        sleep=time.sleep if sleep is None else sleep,
        poll_s=POLL_S if poll_s is None else poll_s,
    )
    return tool, folder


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


def _model_actions() -> list[str]:
    union = get_args(OrderIntent)[0]
    return [str(get_args(member)[1].tag) for member in get_args(union)]


def test_wait_prints_a_new_request_and_remembers_it(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    _write_request(folder, 4)
    code, text = tool.wait(0)
    assert code == EXIT_OK
    assert "request_id: 4" in text
    assert "tick: 4" in text
    assert "plan: hold the ridge" in text
    assert "tick 4" in text
    assert "last result: none" in text
    assert "battle over" not in text
    assert (folder / "last_seen").read_text(encoding="utf-8") == "4\n"
    assert not (folder / "decision.json").exists()


def test_wait_prints_each_rejected_order(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    _write_request(
        folder,
        5,
        last_result={
            "request_id": 4,
            "accepted": [{"action": "halt", "unit": 1}],
            "rejected": [
                {"order": {"action": "move", "unit": 3}, "reason": "unit 3: no such unit"},
                {"order": None, "reason": "battle is over"},
            ],
        },
    )
    code, text = tool.wait(0)
    assert code == EXIT_OK
    assert "last result: request 4" in text
    assert "rejected: move unit 3: unit 3: no such unit" in text
    assert "rejected: order: battle is over" in text


def test_wait_exits_when_the_battle_is_over(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    _write_request(folder, 9, battle_over=True, report="tick 9\n")
    code, text = tool.wait(0)
    assert code == EXIT_BATTLE_OVER
    assert text.splitlines()[-1] == "battle over"
    assert "request_id: 9" in text
    assert (folder / "last_seen").read_text(encoding="utf-8") == "9\n"


def test_wait_times_out_when_nothing_is_newer(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    code, text = tool.wait(0)
    assert code == EXIT_TIMEOUT
    assert text == "timed out after 0s (bridge not running?)\n"
    assert not (folder / "last_seen").exists()

    _write_request(folder, 2)
    (folder / "last_seen").write_text("2\n", encoding="utf-8")
    code, text = tool.wait(0)
    assert code == EXIT_TIMEOUT
    assert (folder / "last_seen").read_text(encoding="utf-8") == "2\n"

    (folder / "request.json").write_text("{", encoding="utf-8")
    (folder / "last_seen").unlink()
    code, _text = tool.wait(0)
    assert code == EXIT_TIMEOUT


def test_wait_polls_instead_of_spinning(tmp_path: Path) -> None:
    clock = _Clock()
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock.now += seconds

    tool, _folder = _tool(tmp_path, clock=clock, sleep=sleep, poll_s=0.5)
    code, text = tool.wait(1)
    assert code == EXIT_TIMEOUT
    assert sleeps == [0.5, 0.5]
    assert text == "timed out after 1s (bridge not running?)\n"


def test_wait_returns_a_request_that_arrives_while_polling(tmp_path: Path) -> None:
    clock = _Clock()

    def sleep(seconds: float) -> None:
        clock.now += seconds
        _write_request(tmp_path / "commander", 7)

    tool, folder = _tool(tmp_path, clock=clock, sleep=sleep, poll_s=0.5)
    code, text = tool.wait(5)
    assert code == EXIT_OK
    assert "request_id: 7" in text
    assert (folder / "last_seen").read_text(encoding="utf-8") == "7\n"


def test_send_writes_a_valid_decision(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    raw = json.dumps(
        {
            "request_id": 4,
            "plan": "advance the line",
            "orders": [{"action": "move", "unit": 1, "x": 60, "z": 0, "run": True}],
        }
    )
    code, text = tool.send(raw)
    assert code == EXIT_OK
    assert text == "sent: 1 orders for request 4\n"
    saved = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
    CommanderDecision.model_validate(saved)
    assert saved["request_id"] == 4
    assert saved["orders"][0]["action"] == "move"
    assert not (folder / "decision.json.tmp").exists()


def test_send_hold_and_last_seen_request_id(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    (folder / "last_seen").write_text("8\n", encoding="utf-8")
    code, text = tool.send(json.dumps({"plan": "hold", "orders": []}))
    assert code == EXIT_OK
    assert text == "sent: 0 orders for request 8\n"
    saved = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
    assert saved["request_id"] == 8
    assert saved["orders"] == []


def test_send_request_flag_overrides_the_json(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    raw = json.dumps({"request_id": 1, "plan": "hold", "orders": []})
    code, text = tool.send(raw, request_id=9)
    assert code == EXIT_OK
    assert text == "sent: 0 orders for request 9\n"
    saved = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
    assert saved["request_id"] == 9


def test_send_refuses_a_camera_order(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    raw = json.dumps({"request_id": 1, "plan": "look", "orders": [{"action": "camera", "unit": 1}]})
    code, text = tool.send(raw)
    assert code == EXIT_BAD_DECISION
    assert text.strip() == "order 1: camera is for tests only"
    assert not (folder / "decision.json").exists()


def test_send_refuses_a_camera_order_mixed_with_a_good_one(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    raw = json.dumps(
        {
            "request_id": 1,
            "plan": "look",
            "orders": [
                {"action": "move", "unit": 1, "x": 1, "z": 2},
                {"action": "camera", "unit": 1},
            ],
        }
    )
    code, text = tool.send(raw)
    assert code == EXIT_BAD_DECISION
    assert "order 2: camera is for tests only" in text
    assert not (folder / "decision.json").exists()


def test_send_prints_each_bad_order_and_does_not_write(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    raw = json.dumps(
        {
            "request_id": 1,
            "plan": "go",
            "orders": [
                {"action": "move", "unit": 1},
                {"action": "attack", "unit": 1},
            ],
        }
    )
    code, text = tool.send(raw)
    assert code == EXIT_BAD_DECISION
    assert "order 1 x: Field required" in text
    assert "order 1 z: Field required" in text
    assert "order 2 target: Field required" in text
    assert not (folder / "decision.json").exists()


def test_send_rejects_a_plan_that_is_not_one_line(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    code, text = tool.send(json.dumps({"request_id": 1, "plan": "go\nnow", "orders": []}))
    assert code == EXIT_BAD_DECISION
    assert "plan must be one line" in text
    assert not (folder / "decision.json").exists()


def test_send_refuses_an_unknown_top_level_key(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    raw = json.dumps(
        {
            "request_id": 1,
            "plan": "assign the left",
            "commands": [{"action": "assign", "wing": "left", "units": [3]}],
        }
    )
    code, text = tool.send(raw)
    assert code == EXIT_BAD_DECISION
    assert "unknown key 'commands'" in text
    assert "request_id" in text
    assert "plan" in text
    assert "orders" in text
    assert not (folder / "decision.json").exists()


def test_send_rejects_broken_json_and_a_missing_request(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    code, text = tool.send("{")
    assert code == EXIT_BAD_DECISION
    assert text.startswith("decision:")
    assert not (folder / "decision.json").exists()

    code, text = tool.send("[]")
    assert code == EXIT_BAD_DECISION
    assert "expected an object" in text

    code, text = tool.send(json.dumps({"plan": "hold", "orders": []}))
    assert code == EXIT_BAD_DECISION
    assert "run wait first" in text

    raw = json.dumps({"request_id": 1, "plan": "go", "orders": [{"action": "nope"}]})
    code, text = tool.send(raw)
    assert code == EXIT_BAD_DECISION
    assert "unknown action 'nope'" in text
    assert "camera" not in text


def test_menu_lists_every_action_except_camera() -> None:
    text = menu_text()
    headings = [line for line in text.splitlines() if line and not line.startswith(" ")]
    actions = _model_actions()
    hidden = {"camera", "line_shift", "line_wheel", "detach", "rejoin"}
    assert "camera" in actions
    for action in actions:
        if action in hidden:
            assert action not in headings
        else:
            assert action in headings
    assert "camera" not in text
    examples: list[str] = []
    adapter = TypeAdapter(OrderIntent)
    for line in text.splitlines():
        if "example:" not in line:
            continue
        raw = line.split("example:", 1)[1].strip()
        payload = json.loads(raw)
        if payload["action"] == "assign":
            examples.append(AssignOrder.model_validate(payload).action)
            continue
        if payload["action"] == "intent":
            examples.append(IntentOrder.model_validate(payload).action)
            continue
        order = adapter.validate_json(raw)
        examples.append(order.action)
    assert examples == [action for action in actions if action not in hidden] + [
        "assign",
        "intent",
    ]
    assert ">= 1" in text
    assert "finite" in text
    assert "square_formation" in text
    assert "angle and width must both be set, or neither" in text
    width = next(line for line in text.splitlines() if line.startswith("  width:"))
    assert f"{MIN_WIDTH_M:g} to {MAX_WIDTH_M:g} m" in width
    assert "> 0" not in width


def test_playbook_is_one_page_of_tactics() -> None:
    text = packaged_playbook().read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 80
    assert len(text.split()) <= 850
    for phrase in (
        "+z is north",
        "clockwise",
        "square_formation",
        "toggle",
        "30%",
        "flank",
        "trigger",
        "line_attack",
        "artillery",
        "Commanding wings",
        "Openings are hints",
        "past enemy infantry",
        "within about 150 m of the units you move, run",
        "160 m ahead of where we deployed",
        "closing within 200 m",
        "hold and fire",
    ):
        assert phrase in text
    assert "Pick Z from the enemy front" not in text
    assert "camera is for tests only" in text
    assert "clock is against you" in text


def test_wing_playbook_is_short() -> None:
    text = packaged_wing_playbook().read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 20
    assert len(text.split()) <= 150
    for phrase in ("intent", "neighbour", "square_formation", "assign"):
        assert phrase in text
    assert "Never send" in text


def test_general_menu_lists_assign_and_intent_and_a_wing_menu_does_not() -> None:
    general = menu_text()
    wing = menu_text(for_general=False)
    assert "\nassign\n" in general
    assert "\nintent\n" in general
    assert '{"action": "assign", "wing": "left", "units": [3, 4, 9]}' in general
    assert "hold z=250 west of x=-100, protect the guns, square if cavalry comes" in general
    assert "\nassign\n" not in wing
    assert "\nintent\n" not in wing
    assert "\nline\n" not in wing
    assert "\nmove\n" in wing


def test_send_refuses_an_intent_over_200_characters(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    long_text = "x" * 201
    raw = json.dumps(
        {
            "request_id": 1,
            "plan": "",
            "orders": [{"action": "intent", "wing": "left", "text": long_text}],
        }
    )
    code, text = tool.send(raw)
    assert code == EXIT_BAD_DECISION
    assert "200" in text
    assert not (folder / "decision.json").exists()

    ok = json.dumps(
        {
            "request_id": 1,
            "plan": "",
            "orders": [{"action": "intent", "wing": "left", "text": "x" * 200}],
        }
    )
    code, text = tool.send(ok)
    assert code == EXIT_OK
    saved = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
    assert saved["orders"][0]["text"] == "x" * 200


def test_wait_prints_the_roster_and_a_wings_intent(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    _write_request(
        folder,
        4,
        roster=[{"name": "left", "units": [3, 4], "intent": "Hold the flank"}],
        wing_summaries=["left: men 200/200 at (-50,0); plan: Hold the guns"],
        last_result={
            "request_id": 3,
            "accepted": [{"action": "assign", "wing": "left", "units": [3, 4]}],
            "rejected": [],
        },
    )
    code, text = tool.wait(0)
    assert code == EXIT_OK
    assert "roster:" in text
    assert "left: units 3, 4; intent: Hold the flank" in text
    assert "left: men 200/200 at (-50,0); plan: Hold the guns" in text
    assert "accepted: assign units 3, 4 to left" in text


def test_wait_prints_a_wings_neighbours_and_summary(tmp_path: Path) -> None:
    tool, folder = _tool(tmp_path)
    _write_request(
        folder,
        4,
        wing="left",
        intent="Hold the flank",
        neighbours={"centre": {"x_min": -40.0, "x_max": 40.0}},
        summary="a1.1.2 line 100% (10,-360) enemy\n",
    )
    code, text = tool.wait(0)
    assert code == EXIT_OK
    assert "wing: left" in text
    assert "intent: Hold the flank" in text
    assert "neighbours:" in text
    assert "centre: x -40.0 to 40.0" in text
    assert "summary:" in text
    assert "a1.1.2 line 100% (10,-360) enemy" in text


def test_general_status_lists_each_wing(tmp_path: Path) -> None:
    wall = _Clock()
    tool, folder = _tool(tmp_path, now=wall)
    roster = {
        "wings": [
            {"name": "left", "units": [3, 4, 9], "intent": "Hold the flank"},
            {"name": "reserve", "units": [], "intent": ""},
        ]
    }
    (folder / "roster.json").write_text(json.dumps(roster), encoding="utf-8")
    left = folder / "left"
    left.mkdir()
    result = left / "result.json"
    result.write_text(
        json.dumps({"request_id": 2, "accepted": [], "rejected": []}), encoding="utf-8"
    )
    wall.now = result.stat().st_mtime + 8.4
    text = tool.status()
    assert "wing left: units 3, 4, 9; intent: Hold the flank; last decision 8s ago" in text
    assert "wing reserve: units none; intent: (none); last decision none" in text


def test_status_reports_age_and_counts(tmp_path: Path) -> None:
    wall = _Clock()
    tool, folder = _tool(tmp_path, now=wall)
    assert tool.status() == "request: none (bridge not running?)\nlast decision: none\n"

    request = folder / "request.json"
    request.write_text(json.dumps({"request_id": 21}), encoding="utf-8")
    wall.now = request.stat().st_mtime + 4.2
    result = {
        "request_id": 18,
        "accepted": [{"action": "halt", "unit": 1}, {"action": "halt", "unit": 2}],
        "rejected": [{"order": None, "reason": "stale"}],
    }
    (folder / "result.json").write_text(json.dumps(result), encoding="utf-8")
    (folder / "decision.json").write_text("{}\n", encoding="utf-8")
    text = tool.status()
    assert "request 21, 4s old" in text
    assert "last decision: request 18, accepted 2, rejected 1" in text
    assert "decision.json is waiting" in text


def test_no_module_imports_anthropic() -> None:
    for path in _SRC.rglob("*.py"):
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith(("import ", "from ")):
                assert "anthropic" not in stripped.lower()
