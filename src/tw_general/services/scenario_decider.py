import time
from collections.abc import Callable
from pathlib import Path

from tw_general.models.battle_state import BattleState
from tw_general.models.decision import Decision, OrderIntent
from tw_general.models.scenario import (
    CloserCheck,
    CountCheck,
    FacingCheck,
    MarkStep,
    MovedCheck,
    OrdersStep,
    OrderStep,
    PaceCheck,
    PlanStep,
    ReflexCheck,
    Scenario,
    ScenarioProgress,
    ScreenshotStep,
    SpeedStep,
    StepResult,
    WaitStep,
)
from tw_general.services.scenario_checks import MarkBook, evaluate, evaluate_pace, evaluate_reflex


class ScenarioDecider:
    """Plays a scenario's steps, one battle state at a time, instead of deciding.

    Called once per new state (every ~3 s). It runs steps in order until one has to
    wait for a later state: a wait, a check that isn't true yet, a speed step, a
    plan step, or a second order step. An orders step sends its whole list in this
    tick. A speed step sends a speed-only file. A plan step sends a plan and no
    orders. Progress goes to `save` every call.
    """

    def __init__(
        self,
        scenario: Scenario,
        save: Callable[[ScenarioProgress], None],
        screenshot: Callable[[str], Path | None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._scenario = scenario
        self._save = save
        self._screenshot = screenshot
        self._clock = clock
        self._marks: MarkBook = {}
        self._index = 0
        self._wait_until: float | None = None
        self._check_started: float | None = None
        self.progress = ScenarioProgress(name=scenario.name, total=len(scenario.steps))

    def decide(self, state: BattleState, report: str) -> Decision:
        if "start" not in self._marks:
            self._marks["start"] = (state, self._clock())
        orders: list[OrderIntent] = []
        speed: float | None = None
        plan = ""
        if self.progress.status == "running":
            orders, speed, plan = self._advance(state)
        self.progress.step = self._index
        self._save(self.progress)
        note = f"scenario {self.progress.status}, step {self._index}/{len(self._scenario.steps)}"
        return Decision(orders=orders, speed=speed, plan=plan, note=note)

    def _advance(self, state: BattleState) -> tuple[list[OrderIntent], float | None, str]:
        now = self._clock()
        orders: list[OrderIntent] = []
        speed: float | None = None
        plan = ""
        steps = self._scenario.steps
        while self._index < len(steps):
            step = steps[self._index]
            if isinstance(step, WaitStep):
                if self._wait_until is None:
                    self._wait_until = now + step.wait
                if now < self._wait_until:
                    return orders, speed, plan
                self._wait_until = None
                self._done("wait", True, f"waited {step.wait:g} s")
            elif isinstance(step, MarkStep):
                self._marks[step.mark] = (state, now)
                self._done("mark", True, f"marked {step.mark!r} at tick {state.tick}")
            elif isinstance(step, ScreenshotStep):
                path = self._screenshot(step.screenshot)
                detail = str(path) if path else "screenshot failed (not a scenario failure)"
                self._done("screenshot", True, detail)
            elif isinstance(step, SpeedStep):
                if orders or speed is not None or plan:
                    return orders, speed, plan  # a speed step is its own file
                speed = step.speed
                self._done("speed", True, f"sent speed {step.speed:g}")
                break
            elif isinstance(step, PlanStep):
                if orders or speed is not None or plan:
                    return orders, speed, plan  # a plan step is its own file
                plan = step.plan
                self._done("plan", True, f"sent plan {step.plan!r}")
                break
            elif isinstance(step, OrdersStep):
                if orders or speed is not None or plan:
                    return orders, speed, plan  # one batch per tick
                orders.extend(step.orders)
                self._done("orders", True, f"sent {len(step.orders)} orders")
            elif isinstance(step, OrderStep):
                if orders or speed is not None or plan:
                    return (
                        orders,
                        speed,
                        plan,
                    )  # one order step per tick, so Phase 2 files stay one order
                orders.append(step.order)
                self._done("order", True, f"sent {step.order!r}")
            elif isinstance(step, PaceCheck):
                ok, detail = evaluate_pace(step, self._marks)
                if ok:
                    self._done(step.check, True, detail)
                    continue
                self._fail(step.check, detail)
                return orders, speed, plan
            elif isinstance(step, ReflexCheck):
                ok, detail = evaluate_reflex(step, state)
                if ok:
                    self._check_started = None
                    self._done(step.check, True, detail)
                    continue
                if self._check_started is None:
                    self._check_started = now
                if now - self._check_started >= step.within_s:
                    self._fail(step.check, detail)
                return orders, speed, plan
            else:
                assert isinstance(step, MovedCheck | CloserCheck | CountCheck | FacingCheck)
                marked = self._marks.get(step.since)
                if marked is None:
                    self._fail(step.check, f"no mark named {step.since!r}")
                    return orders, speed, plan
                ok, detail = evaluate(step, state, marked[0])
                if ok:
                    self._check_started = None
                    self._done(step.check, True, detail)
                    continue
                if self._check_started is None:
                    self._check_started = now
                if now - self._check_started >= step.within_s:
                    self._fail(step.check, detail)
                return orders, speed, plan
        if self._index >= len(steps):
            self.progress.status = "passed"
            self.progress.message = "all steps passed"
        return orders, speed, plan

    def _done(self, kind: str, ok: bool, detail: str) -> None:
        self.progress.results.append(StepResult(step=self._index, kind=kind, ok=ok, detail=detail))
        self._index += 1

    def _fail(self, kind: str, detail: str) -> None:
        self.progress.results.append(
            StepResult(step=self._index, kind=kind, ok=False, detail=detail)
        )
        self.progress.status = "failed"
        self.progress.message = f"step {self._index} ({kind}) failed: {detail}"
