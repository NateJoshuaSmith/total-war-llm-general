"""Replay real state snapshots from game runs through the bridge, without the game.

Snapshots come from runs/<run>/snapshots/ (saved by the bridge during test_run) and are
copied into tests/fixtures/replay/<battle>/. Each test feeds them, in tick order,
through the real BridgeService and orders file. Deciders are fakes, including a fake
general that writes decision.json for the commander decider. No test calls an API.
"""

import json
import logging
import time
from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState
from tw_general.models.decision import Decision, MoveIntent
from tw_general.repositories.orders_file import OrdersFileRepository
from tw_general.repositories.run_files import MetricsRepository
from tw_general.services.bridge_service import BridgeService
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.deciders import ScriptedDecider
from tw_general.services.order_service import OrderService
from tw_general.services.state_parser import parse_state

REPLAY_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "replay"
BATTLES = sorted(p for p in REPLAY_DIR.iterdir() if p.is_dir())
DECISION_LIMIT_MS = 5000.0


class _Replay:
    """Stands in for the state file: returns the next snapshot on each read."""

    def __init__(self, folder: Path) -> None:
        self.texts = [p.read_bytes().decode("ascii") for p in sorted(folder.glob("*.txt"))]
        self._next = 0

    def read(self) -> str | None:
        if self._next >= len(self.texts):
            return self.texts[-1]
        text = self.texts[self._next]
        self._next += 1
        return text


class _CannedReplyDecider:
    """Pretends to be Claude: turns a canned JSON reply into orders, like structured output."""

    def __init__(self, reply: str, delay_s: float = 0.0) -> None:
        self._reply = reply
        self._delay_s = delay_s

    def decide(self, state: BattleState, report: str) -> Decision:
        assert report  # the bridge builds the report from the snapshot
        time.sleep(self._delay_s)
        return Decision.model_validate(json.loads(self._reply))


def _read_orders_file(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="ascii").splitlines()
    assert lines[-1] == "end"
    return dict(line.split("=", 1) for line in lines[:-1])


def _run(folder: Path, decider, tmp_path: Path) -> tuple[BridgeService, list[dict[str, str]]]:
    replay = _Replay(folder)
    orders_path = tmp_path / "twllm_orders.txt"
    service = BridgeService(
        replay,
        OrderService(OrdersFileRepository(orders_path)),
        decider,
        logging.getLogger("replay"),
        metrics_file=MetricsRepository(tmp_path / "metrics.json"),
    )
    written = []
    for _ in replay.texts:
        before = orders_path.read_bytes() if orders_path.exists() else None
        service.tick()
        if orders_path.exists() and orders_path.read_bytes() != before:
            written.append(_read_orders_file(orders_path))
    return service, written


def _our_unit_count(folder: Path) -> int:
    first = sorted(folder.glob("*.txt"))[0].read_bytes().decode("ascii")
    return sum(1 for u in parse_state(first).units if u.alliance == 2)


@pytest.mark.parametrize("folder", BATTLES, ids=lambda p: p.name)
def test_every_snapshot_parses_cleanly(folder: Path) -> None:
    for path in sorted(folder.glob("*.txt")):
        state = parse_state(path.read_bytes().decode("ascii"))
        assert state.skipped_lines == 0, path.name
        assert {u.alliance for u in state.units} == {1, 2}, path.name


@pytest.mark.parametrize("folder", BATTLES, ids=lambda p: p.name)
def test_scripted_decider_sends_one_valid_order(folder: Path, tmp_path: Path) -> None:
    service, written = _run(folder, ScriptedDecider(), tmp_path)
    assert len(written) == 1
    order = written[0]
    assert 1 <= int(order["unit"]) <= _our_unit_count(folder)
    assert order["run"] in ("0", "1")
    float(order["x"]), float(order["z"])  # finite numbers, or this raises
    assert service.metrics.decisions == len(_Replay(folder).texts)
    assert max(service.metrics.decision_ms) < DECISION_LIMIT_MS


@pytest.mark.parametrize("folder", BATTLES, ids=lambda p: p.name)
def test_bad_orders_in_a_reply_are_dropped_and_counted(folder: Path, tmp_path: Path) -> None:
    reply = json.dumps(
        {"orders": [{"unit": 99, "x": 0, "z": 0}, {"unit": 2, "x": 10, "z": -100, "run": False}]}
    )
    service, written = _run(folder, _CannedReplyDecider(reply), tmp_path)
    ticks = len(_Replay(folder).texts)
    assert service.metrics.invalid_orders == ticks
    assert service.metrics.orders_sent == ticks
    assert {o["unit"] for o in written} == {"2"}
    assert MetricsRepository(tmp_path / "metrics.json").read() == service.metrics


@pytest.mark.parametrize("folder", BATTLES, ids=lambda p: p.name)
def test_decisions_come_back_within_five_seconds(folder: Path, tmp_path: Path) -> None:
    reply = json.dumps({"orders": [{"unit": 1, "x": 0, "z": 0}]})
    service, _ = _run(folder, _CannedReplyDecider(reply, delay_s=0.01), tmp_path)
    assert service.metrics.decision_ms
    assert max(service.metrics.decision_ms) < DECISION_LIMIT_MS


def test_unparseable_reply_does_not_stop_the_bridge(tmp_path: Path) -> None:
    folder = BATTLES[0]
    service, written = _run(folder, _CannedReplyDecider("not json"), tmp_path)
    assert written == []
    assert service.metrics.errors == len(_Replay(folder).texts)


def test_commander_decider_reads_a_decision_written_between_ticks(tmp_path: Path) -> None:
    folder = BATTLES[0]
    replay = _Replay(folder)
    commander_dir = tmp_path / "commander"
    run_dir = tmp_path / "run"
    decider = CommanderDecider(commander_dir, run_dir)
    decider.prepare()
    orders_path = tmp_path / "twllm_orders.txt"
    service = BridgeService(
        replay,
        OrderService(OrdersFileRepository(orders_path)),
        decider,
        logging.getLogger("replay.commander"),
        metrics_file=MetricsRepository(tmp_path / "metrics.json"),
    )

    service.tick()
    assert not orders_path.exists()
    request = json.loads((commander_dir / "request.json").read_text(encoding="utf-8"))
    decision = {
        "request_id": request["request_id"],
        "plan": "Move the cavalry up",
        "orders": [{"action": "move", "unit": 1, "x": 10, "z": -20, "run": True}],
    }
    (commander_dir / "decision.json").write_text(json.dumps(decision), encoding="utf-8")

    service.tick()
    order = _read_orders_file(orders_path)
    assert order["unit"] == "1"
    assert float(order["x"]) == 10
    assert float(order["z"]) == -20
    assert order["run"] == "1"
    kept = orders_path.read_bytes()
    assert not (commander_dir / "decision.json").exists()
    result = json.loads((commander_dir / "result.json").read_text(encoding="utf-8"))
    assert result["accepted"][0]["unit"] == 1
    assert result["rejected"] == []
    handled = json.loads((commander_dir / "request.json").read_text(encoding="utf-8"))
    assert handled["plan"] == "Move the cavalry up"
    assert handled["last_result"]["request_id"] == request["request_id"]

    service.tick()
    assert orders_path.read_bytes() == kept
    later = json.loads((commander_dir / "request.json").read_text(encoding="utf-8"))
    assert later["plan"] == "Move the cavalry up"
    assert later["last_result"]["request_id"] == request["request_id"]
    assert service.metrics.orders_sent == 1
    assert max(service.metrics.decision_ms) < DECISION_LIMIT_MS


def test_moveintent_rejects_nan() -> None:
    with pytest.raises(ValueError):
        MoveIntent(unit=1, x=float("nan"), z=0)
