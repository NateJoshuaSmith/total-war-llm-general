import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from tw_general.models.battle_state import BattleState
from tw_general.models.decision import BridgeMetrics
from tw_general.models.run_result import STEPS, RunResult
from tw_general.models.scenario import ScenarioProgress
from tw_general.services.battle_over import battle_over
from tw_general.services.battle_result import (
    end_phase,
    men_by_side,
    percentile,
    timeout_winner,
    winner,
)
from tw_general.services.state_parser import parse_state

# seq or seq/n. A single order logs seq. A batch logs seq/n, n being the o= line.
_APPLIED_AT = re.compile(r"order seq=(\d+)(?:/\d+)? unit (\d+) at \((-?[\d.]+), (-?[\d.]+)\)")
_ORDER_REJECTED = re.compile(r"order seq=\S+ rejected:")
_FATAL = ("tick ERR", "baseline ERR", "empire_battle:new() ok=false")
_TICK_DONE = re.compile(r"tick \d+ state (?:written|NOT written)")
_TICK_ERR_STREAK = 5


def _order_line(line: str, seq: str, marker: str) -> bool:
    return re.search(rf"order seq={re.escape(seq)}(?:/\d+)? {re.escape(marker)}", line) is not None


def _unsupported_failure(line: str) -> bool:
    """The game refused an ability. Other FAILED lines still fail the run."""
    return " FAILED" in line and "does not support" in line


def _fatal_line(line: str, record_unsupported: bool, full_battle: bool = False) -> bool:
    """Probe and full battles keep going after a tick error. A refusal can cause one."""
    if "tick ERR" in line and (record_unsupported or full_battle):
        return False
    return any(marker in line for marker in _FATAL)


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
    max_battle_s: float = 25 * 60.0  # full battle: stop with no winner after this


__all__ = ["RunService", "SmokeTestFailed", "Timeouts", "percentile"]


class SmokeTestFailed(Exception):
    pass


class RunService:
    """Drives one run: launch, start the battle, then one of three endings.

    Smoke test: wait for an order to move a unit. Scenario: wait for the scenario to pass.
    Full battle: wait until one side is beaten, the game ends the battle, or time runs out.
    """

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
        full_battle: bool = False,
        record_unsupported: bool = False,
    ) -> None:
        self._full = full_battle
        self._read_scenario = read_scenario
        self._record_unsupported = record_unsupported
        self._unsupported = 0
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
        self._battle_started_at: float | None = None
        self._deployed_at: float | None = None
        self._last_click_at: float | None = None
        self._lost_at: float | None = None
        self._last_state_text: str | None = None
        self._last_state: BattleState | None = None
        self._tick_had_error = False
        self._error_tick_streak = 0
        self._last_tick_error_line: str | None = None
        self.result.full_battle = full_battle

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
            smoke = not scenario and not self._full
            if smoke and self._order_seq is None and self._at_least("state_written"):
                self._check_metrics()
            for line in self._lua_log.read_new():
                self._last_line_at = now
                self.lua_lines.append(line)
                self._on_lua_line(line)
            if self._full:
                if self._full_battle_done(now):
                    return
            elif scenario:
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
                self._last_click_at = now
                clicked = self._game.click_start_battle()
                self._say(f"clicked Start Battle: {clicked}")

            if self.pid is not None and self.pid not in self._game.pids():
                self._lost_at = now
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
        if "tick ERR" in line:
            self._on_tick_error(line)
            return
        if _fatal_line(line, self._record_unsupported, self._full):
            raise SmokeTestFailed(f"Lua error: {line}")
        if "phase: " in line:
            self.result.phases.append(line.split("phase: ", 1)[1].strip())
        if "battle script loaded" in line:
            self._reach("script_loaded")
        elif "phase: Deployment" in line:
            self._reach("deployment")
        elif "phase: Deployed" in line:
            self._deployed_at = self._clock()
            self._reach("battle_started")
        elif self._full and (phase := end_phase(line)) is not None:
            self.result.end_reason = f"game phase {phase}"
        elif "state written" in line:
            self._reach("battle_started")
            self._reach("state_written")
        elif self._read_scenario is not None and (
            " FAILED" in line or _ORDER_REJECTED.search(line)
        ):
            # A reflex line is not one of the probe's orders. Counting it would
            # hide a real order that never ran.
            if self._record_unsupported and "reflex:" in line:
                return
            if self._record_unsupported and _unsupported_failure(line):
                self._unsupported += 1
            else:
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
        if self._full:
            self._close_tick(line)

    def _on_tick_error(self, line: str) -> None:
        """Count the error. Smoke tests and scenarios still fail on the first one."""
        self.result.tick_errors += 1
        if self.result.tick_error_first is None:
            self.result.tick_error_first = line
        if self._record_unsupported:
            return
        if not self._full:
            raise SmokeTestFailed(f"Lua error: {line}")
        self._tick_had_error = True
        self._last_tick_error_line = line

    def _close_tick(self, line: str) -> None:
        """A clean tick resets the streak. Five error ticks in a row fail the run."""
        if _TICK_DONE.search(line) is None:
            return
        if self._tick_had_error:
            self._error_tick_streak += 1
            self._tick_had_error = False
            if self._error_tick_streak >= _TICK_ERR_STREAK:
                raise SmokeTestFailed(f"Lua error: {self._last_tick_error_line}")
            return
        self._error_tick_streak = 0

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
        # A refused ability logs FAILED, not applied. The probe counts that as handled.
        if applied + self._unsupported < sent:
            return False
        self._reach("scenario_passed")
        return True

    def _full_battle_done(self, now: float) -> bool:
        """Full battle: done when one side is beaten, the game ends it, or time runs out."""
        if not self._at_least("state_written"):
            return False
        if self._battle_started_at is None:
            self._battle_started_at = now
        state = self._latest_state()
        if state is not None:
            if not self.result.men_start:
                self.result.men_start = men_by_side(state, self._our_alliance)
            self.result.men_end = men_by_side(state, self._our_alliance)
            if self.result.end_reason is None and battle_over(state):
                self.result.end_reason = "one side beaten"
        if self.result.end_reason is not None:
            self.result.winner = self._winner_when_ended()
            self._reach("battle_over")
            return True
        if now - self._battle_started_at > self._t.max_battle_s:
            self.result.end_reason = f"time limit ({self._t.max_battle_s / 60:.0f} min)"
            self.result.winner = self._timeout_winner()
            return True
        return False

    def _winner_when_ended(self) -> str:
        """Beaten sides use winner(); a game end with nobody beaten uses the 2x rule."""
        if self._last_state is None:
            return "none"
        beaten = winner(self._last_state, self._our_alliance)
        if beaten != "none":
            return beaten
        if self.result.end_reason == "one side beaten":
            return "none"
        return self._timeout_winner()

    def _timeout_winner(self) -> str:
        if self._last_state is None:
            return "none"
        return timeout_winner(men_by_side(self._last_state, self._our_alliance))

    def _latest_state(self) -> BattleState | None:
        text = self._read_state()
        if text is None or text == self._last_state_text:
            return self._last_state
        try:
            state = parse_state(text)
        except ValueError:
            return self._last_state
        self._last_state_text = text
        self._last_state = state
        return state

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
        if self._battle_started_at is not None:
            self.result.minutes_played = round((self._clock() - self._battle_started_at) / 60, 1)
        metrics = self._read_metrics()
        if metrics is not None:
            times = metrics.decision_ms
            self.result.decisions = metrics.decisions
            self.result.decision_ms_p50 = percentile(times, 0.5)
            self.result.decision_ms_p95 = percentile(times, 0.95)
            self.result.decision_ms_max = max(times) if times else None
            chars = [float(n) for n in metrics.report_chars]
            self.result.report_chars_p50 = percentile(chars, 0.5)
            self.result.report_chars_max = max(chars) if chars else None
            self.result.orders_sent = metrics.orders_sent
            self.result.invalid_orders = metrics.invalid_orders
            total = metrics.orders_sent + metrics.invalid_orders
            self.result.invalid_order_rate = (
                round(metrics.invalid_orders / total, 3) if total else None
            )
            self.result.rejections = dict(metrics.rejections)
            self.result.bridge_errors = metrics.errors
        for line in self._lua_log.read_new():
            self.lua_lines.append(line)
        if self.result.error and "exited" in self.result.error:
            self._record_crash()

    def _record_crash(self) -> None:
        """Keep the last Lua line and how long after Deployed and the last click the game died."""
        if self.lua_lines:
            self.result.crash_last_lua = self.lua_lines[-1]
        lost = self._lost_at if self._lost_at is not None else self._clock()
        if self._deployed_at is not None:
            self.result.crash_seconds_after_deployed = round(lost - self._deployed_at, 1)
        if self._last_click_at is not None:
            self.result.crash_last_click_s = round(self._last_click_at - self._t0, 1)
