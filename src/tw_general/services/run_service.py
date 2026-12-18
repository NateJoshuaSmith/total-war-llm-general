import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from tw_general.models.decision import BridgeMetrics
from tw_general.models.run_result import STEPS, RunResult
from tw_general.models.scenario import ScenarioProgress
from tw_general.services.state_parser import parse_state

# seq or seq/n. A single order logs seq. A batch logs seq/n, n being the o= line.
_APPLIED_AT = re.compile(r"order seq=(\d+)(?:/\d+)? unit (\d+) at \((-?[\d.]+), (-?[\d.]+)\)")
_ORDER_REJECTED = re.compile(r"order seq=\S+ rejected:")
_FATAL = ("tick ERR", "baseline ERR", "empire_battle:new() ok=false")


def _order_line(line: str, seq: str, marker: str) -> bool:
    return re.search(rf"order seq={re.escape(seq)}(?:/\d+)? {re.escape(marker)}", line) is not None


class Game(Protocol):
    def launch(self) -> None: ...
    def pids(self) -> list[int]: ...
    def kill(self, pid: int) -> None: ...
    def click_start_battle(self) -> bool: ...


class Bridge(Protocol):
    def start(self) -> None: ...
    def is_running(self) -> bool: ...
    def stop(self) -> None: ...


class LuaLog(Protocol):
    def skip_existing(self) -> None: ...
    def read_new(self) -> list[str]: ...


@dataclass
class Timeouts:
    launch_s: float = 90.0  # Steam -> Napoleon.exe exists
    load_s: float = 240.0  # Napoleon.exe -> our script logs "loaded"
    silence_s: float = 60.0  # no new Lua log line once the script is running
    click_every_s: float = 10.0  # retry Start Battle while still in deployment
    total_s: float = 420.0
    relaunch_s: float = 10.0  # a vanished game process may come back under a new ID
    min_move_m: float = 10.0


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return ordered[index]


class SmokeTestFailed(Exception):
    pass


class RunService:
    """Drives one smoke test: launch, start the battle, wait for an order to move a unit."""

    def __init__(
        self,
        game: Game,
        bridge: Bridge,
        lua_log: LuaLog,
        read_state: Callable[[], str | None],
        read_metrics: Callable[[], BridgeMetrics | None],
        timeouts: Timeouts | None = None,
        our_alliance: int = 2,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        say: Callable[[str], None] = print,
        read_scenario: Callable[[], ScenarioProgress | None] | None = None,
    ) -> None:
        self._read_scenario = read_scenario
        self._game = game
        self._bridge = bridge
        self._lua_log = lua_log
        self._read_state = read_state
        self._read_metrics = read_metrics
        self._t = timeouts or Timeouts()
        self._our_alliance = our_alliance
        self._clock = clock
        self._sleep = sleep
        self._say = say
        self.lua_lines: list[str] = []
        self.result = RunResult()
        self._t0 = 0.0
        self.pid: int | None = None
        self._last_line_at = 0.0
        self._order_seq: str | None = None
        self._start_pos: tuple[int, float, float] | None = None

    # -- public -------------------------------------------------------------

    def run(self) -> RunResult:
        self._t0 = self._clock()
        try:
            if self._game.pids():
                raise SmokeTestFailed("Napoleon is already running; close it first")
            self._lua_log.skip_existing()
            self._bridge.start()
            self._reach("bridge_started")
            self._game.launch()
            self._wait_for_process()
            self._watch()
            self.result.passed = True
        except SmokeTestFailed as exc:
            self.result.error = str(exc)
        finally:
            self._finish()
        return self.result

    # -- steps --------------------------------------------------------------

    def _reach(self, step: str) -> None:
        if STEPS.index(step) <= STEPS.index(self.result.step):
            return
        self.result.step = step
        elapsed = round(self._clock() - self._t0, 1)
        self.result.step_seconds[step] = elapsed
        self._say(f"[{elapsed:6.1f}s] {step}")

    def _wait_for_process(self) -> None:
        deadline = self._clock() + self._t.launch_s
        while self._clock() < deadline:
            pids = self._game.pids()
            if pids:
                self.pid = pids[0]
                self._reach("game_launched")
                return
            self._sleep(1.0)
        raise SmokeTestFailed(f"Napoleon.exe did not start within {self._t.launch_s:.0f} s")

    def _watch(self) -> None:
        launched = self._clock()
        self._last_line_at = launched
        last_click = None
        while True:
            now = self._clock()
            scenario = self._read_scenario is not None
            if not scenario and self._order_seq is None and self._at_least("state_written"):
                self._check_metrics()
            for line in self._lua_log.read_new():
                self._last_line_at = now
                self.lua_lines.append(line)
                self._on_lua_line(line)
            if scenario:
                if self._at_least("state_written") and self._scenario_done():
                    return
            else:
                if self.result.step == "order_applied":
                    self._check_moved()
                if self.result.step == "unit_moved":
                    return

            if self.result.step == "deployment" and (
                last_click is None or now - last_click >= self._t.click_every_s
            ):
                last_click = now
                clicked = self._game.click_start_battle()
                self._say(f"clicked Start Battle: {clicked}")

            if self.pid is not None and self.pid not in self._game.pids():
                self._follow_relaunch()
            if not self._bridge.is_running():
                raise SmokeTestFailed("bridge process exited")
            if STEPS.index(self.result.step) < STEPS.index("script_loaded"):
                if now - launched > self._t.load_s:
                    raise SmokeTestFailed(
                        f"battle script did not load within {self._t.load_s:.0f} s"
                    )
            elif now - self._last_line_at > self._t.silence_s:
                raise SmokeTestFailed(
                    f"no new Lua log line for {self._t.silence_s:.0f} s (frozen?)"
                )
            if now - self._t0 > self._t.total_s:
                raise SmokeTestFailed(f"smoke test not done after {self._t.total_s:.0f} s")
            self._sleep(1.0)

    def _follow_relaunch(self) -> None:
        """Steam sometimes starts Napoleon, closes it and starts it again under a new ID."""
        deadline = self._clock() + self._t.relaunch_s
        while self._clock() < deadline:
            pids = self._game.pids()
            if pids:
                self._say(f"Napoleon restarted: process {self.pid} -> {pids[0]}")
                self.pid = pids[0]
                return
            self._sleep(1.0)
        raise SmokeTestFailed("Napoleon.exe exited (crash or closed)")

    def _on_lua_line(self, line: str) -> None:
        if any(marker in line for marker in _FATAL):
            raise SmokeTestFailed(f"Lua error: {line}")
        if "battle script loaded" in line:
            self._reach("script_loaded")
        elif "phase: Deployment" in line:
            self._reach("deployment")
        elif "phase: Deployed" in line:
            self._reach("battle_started")
        elif "state written" in line:
            self._reach("battle_started")
            self._reach("state_written")
        elif self._read_scenario is not None and (
            " FAILED" in line or _ORDER_REJECTED.search(line)
        ):
            raise SmokeTestFailed(f"order failed in game: {line}")
        elif self._order_seq and (
            _order_line(line, self._order_seq, "FAILED")
            or _order_line(line, self._order_seq, "rejected:")
        ):
            raise SmokeTestFailed(f"order failed in game: {line}")
        else:
            match = _APPLIED_AT.search(line)
            if match and match.group(1) == self._order_seq:
                unit, x, z = int(match.group(2)), float(match.group(3)), float(match.group(4))
                self._start_pos = (unit, x, z)
            if self._order_seq and _order_line(line, self._order_seq, "applied"):
                self._reach("order_applied")

    def _scenario_done(self) -> bool:
        assert self._read_scenario is not None
        progress = self._read_scenario()
        if progress is None:
            return False
        if progress.status == "failed":
            raise SmokeTestFailed(f"scenario {progress.name}: {progress.message}")
        if progress.status != "passed":
            return False
        # Pass only once Lua has applied every order the bridge sent.
        metrics = self._read_metrics()
        sent = metrics.orders_sent if metrics else 0
        applied = sum(1 for line in self.lua_lines if "order seq=" in line and " applied" in line)
        if applied < sent:
            return False
        self._reach("scenario_passed")
        return True

    def _check_metrics(self) -> None:
        metrics = self._read_metrics()
        if metrics and metrics.first_order_seq:
            self._order_seq = metrics.first_order_seq
            self._reach("order_sent")

    def _at_least(self, step: str) -> bool:
        return STEPS.index(self.result.step) >= STEPS.index(step)

    def _check_moved(self) -> None:
        if self._start_pos is None:
            return
        text = self._read_state()
        if text is None:
            return
        try:
            state = parse_state(text)
        except ValueError:
            return
        unit_index, x0, z0 = self._start_pos
        for unit in state.units:
            if unit.alliance == self._our_alliance and unit.index == unit_index:
                moved = math.hypot(unit.x - x0, unit.z - z0)
                self.result.unit_moved_m = round(moved, 1)
                if moved >= self._t.min_move_m:
                    self._reach("unit_moved")
                return

    def _finish(self) -> None:
        self.result.seconds = round(self._clock() - self._t0, 1)
        metrics = self._read_metrics()
        if metrics is not None:
            times = metrics.decision_ms
            self.result.decisions = metrics.decisions
            self.result.decision_ms_p50 = percentile(times, 0.5)
            self.result.decision_ms_p95 = percentile(times, 0.95)
            self.result.decision_ms_max = max(times) if times else None
            self.result.orders_sent = metrics.orders_sent
            self.result.invalid_orders = metrics.invalid_orders
            total = metrics.orders_sent + metrics.invalid_orders
            self.result.invalid_order_rate = (
                round(metrics.invalid_orders / total, 3) if total else None
            )
        for line in self._lua_log.read_new():
            self.lua_lines.append(line)
