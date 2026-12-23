import time
from collections.abc import Callable
from pathlib import Path

from tw_general.models.battle_state import BattleState
from tw_general.models.decision import Decision, OrderIntent
from tw_general.models.scenario import (
    ArrivedTogetherCheck,
    CloserCheck,
    CountCheck,
    FacingCheck,
    LineOrderCheck,
    LineSlotsCheck,
    MarkStep,
    MinGapCheck,
    MovedCheck,
    OrdersStep,
    OrderStep,
    PaceCheck,
    PlanStep,
    ReflexCheck,
    ReflexClosingStep,
    ReflexFaceStep,
    ReflexReleaseStep,
    Scenario,
    ScenarioProgress,
    ScreenshotStep,
    SpeedStep,
    StepResult,
    WaitStep,
)
from tw_general.services.scenario_checks import (
    MarkBook,
    evaluate,
    evaluate_line_order,
    evaluate_line_slots,
    evaluate_min_gap,
    evaluate_pace,
    evaluate_reflex,
    slot_gaps,
)
from tw_general.services.scenario_line import ScenarioLine
from tw_general.services.unit_abilities import AbilityBook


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
        *,
        our_alliance: int = 2,
        abilities: AbilityBook | None = None,
    ) -> None:
        self._scenario = scenario
        self._save = save
        self._screenshot = screenshot
        self._clock = clock
        self._line = ScenarioLine(our_alliance=our_alliance, abilities=abilities)
        self._marks: MarkBook = {}
        self._index = 0
        self._wait_until: float | None = None
        self._check_started: float | None = None
        self._arrivals: dict[str, float] = {}
        self.progress = ScenarioProgress(name=scenario.name, total=len(scenario.steps))

    def decide(self, state: BattleState, report: str) -> Decision:
        if "start" not in self._marks:
            self._marks["start"] = (state, self._clock())
        orders: list[OrderIntent] = []
        speed: float | None = None
        plan = ""
        closing: float | None = None
        release: float | None = None
        face: float | None = None
        if self.progress.status == "running":
            orders, speed, plan, closing, release, face = self._advance(state)
            orders = self._line.expand(orders, state)
        self.progress.step = self._index
        self._save(self.progress)
        note = f"scenario {self.progress.status}, step {self._index}/{len(self._scenario.steps)}"
        return Decision(
            orders=orders,
            speed=speed,
            plan=plan,
            reflex_closing_m=closing,
            reflex_release_m=release,
            reflex_face_m=face,
            note=note,
        )

    def _advance(
        self, state: BattleState
    ) -> tuple[list[OrderIntent], float | None, str, float | None, float | None, float | None]:
        now = self._clock()
        orders: list[OrderIntent] = []
        speed: float | None = None
        plan = ""
        closing: float | None = None
        release: float | None = None
        face: float | None = None
        steps = self._scenario.steps

        def pending() -> tuple[
            list[OrderIntent], float | None, str, float | None, float | None, float | None
        ]:
            return orders, speed, plan, closing, release, face

        while self._index < len(steps):
            step = steps[self._index]
            if isinstance(step, WaitStep):
                if self._wait_until is None:
                    self._wait_until = now + step.wait
                if now < self._wait_until:
                    return pending()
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
                if self._busy(orders, speed, plan, closing, release, face):
                    return pending()  # a speed step is its own file
                speed = step.speed
                self._done("speed", True, f"sent speed {step.speed:g}")
                break
            elif isinstance(step, PlanStep):
                if self._busy(orders, speed, plan, closing, release, face):
                    return pending()  # a plan step is its own file
                plan = step.plan
                self._done("plan", True, f"sent plan {step.plan!r}")
                break
            elif isinstance(step, ReflexClosingStep):
                if self._busy(orders, speed, plan, closing, release, face):
                    return pending()  # its own file, like speed
                closing = step.reflex_closing_m
                self._done(
                    "reflex_closing_m",
                    True,
                    f"sent reflex closing {step.reflex_closing_m:g} m",
                )
                break
            elif isinstance(step, ReflexReleaseStep):
                if self._busy(orders, speed, plan, closing, release, face):
                    return pending()  # its own file, like speed
                release = step.reflex_release_m
                detail = f"sent reflex release {step.reflex_release_m:g} m"
                if step.reflex_closing_m is not None:
                    closing = step.reflex_closing_m
                    detail = f"{detail}, reflex closing {step.reflex_closing_m:g} m"
                self._done("reflex_release_m", True, detail)
                break
            elif isinstance(step, ReflexFaceStep):
                if self._busy(orders, speed, plan, closing, release, face):
                    return pending()  # its own file, like speed
                face = step.reflex_face_m
                self._done(
                    "reflex_face_m",
                    True,
                    f"sent reflex face {step.reflex_face_m:g} m",
                )
                break
            elif isinstance(step, OrdersStep):
                if self._busy(orders, speed, plan, closing, release, face):
                    return pending()  # one batch per tick
                orders.extend(step.orders)
                self._done("orders", True, f"sent {len(step.orders)} orders")
            elif isinstance(step, OrderStep):
                if self._busy(orders, speed, plan, closing, release, face):
                    # One order step per tick, so Phase 2 files stay one order.
                    return pending()
                orders.append(step.order)
                if step.reflex_closing_m is not None:
                    closing = step.reflex_closing_m
                if step.reflex_release_m is not None:
                    release = step.reflex_release_m
                if step.reflex_face_m is not None:
                    face = step.reflex_face_m
                detail = f"sent {step.order!r}"
                if step.reflex_closing_m is not None:
                    detail = f"{detail}, reflex closing {step.reflex_closing_m:g} m"
                if step.reflex_release_m is not None:
                    detail = f"{detail}, reflex release {step.reflex_release_m:g} m"
                if step.reflex_face_m is not None:
                    detail = f"{detail}, reflex face {step.reflex_face_m:g} m"
                self._done("order", True, detail)
            elif isinstance(step, PaceCheck):
                ok, detail = evaluate_pace(step, self._marks)
                if ok:
                    self._done(step.check, True, detail)
                    continue
                self._fail(step.check, detail)
                return pending()
            elif isinstance(step, LineSlotsCheck | LineOrderCheck | MinGapCheck):
                marked = self._marks.get(step.since)
                if marked is None:
                    self._fail(step.check, f"no mark named {step.since!r}")
                    return pending()
                if isinstance(step, LineSlotsCheck):
                    ok, detail = evaluate_line_slots(step, state, marked[0])
                elif isinstance(step, MinGapCheck):
                    ok, detail = evaluate_min_gap(step, state, marked[0])
                else:
                    ok, detail = evaluate_line_order(step, state, marked[0])
                if ok:
                    self._check_started = None
                    self._done(step.check, True, detail)
                    continue
                if self._check_started is None:
                    self._check_started = now
                if now - self._check_started >= step.within_s:
                    self._fail(step.check, detail)
                return pending()
            elif isinstance(step, ArrivedTogetherCheck):
                marked = self._marks.get(step.since)
                if marked is None:
                    self._fail(step.check, f"no mark named {step.since!r}")
                    return pending()
                gaps = slot_gaps(step, state, marked[0])
                if isinstance(gaps, str):
                    self._fail(step.check, gaps)
                    return pending()
                for unit_id, gap in gaps.items():
                    if gap <= step.max_m and unit_id not in self._arrivals:
                        self._arrivals[unit_id] = now
                if len(self._arrivals) == len(step.units):
                    times = [self._arrivals[unit_id] for unit_id in step.units]
                    spread = max(times) - min(times)
                    self._arrivals = {}
                    if spread <= step.spread_s:
                        self._check_started = None
                        self._done(
                            step.check,
                            True,
                            f"all arrived within {spread:.1f} s of each other",
                        )
                        continue
                    self._fail(
                        step.check,
                        f"arrivals spread {spread:.1f} s, more than {step.spread_s:g} s",
                    )
                    return pending()
                if self._check_started is None:
                    self._check_started = now
                if now - self._check_started >= step.within_s:
                    missing = [unit_id for unit_id in step.units if unit_id not in self._arrivals]
                    self._arrivals = {}
                    self._fail(step.check, "not arrived: " + ", ".join(missing))
                return pending()
            elif isinstance(step, ReflexCheck):
                ok, detail = evaluate_reflex(step, state)
                if ok:
                    self._check_started = None
                    self._done(step.check, True, detail)
                    continue
                if self._check_started is None:
                    self._check_started = now
                if now - self._check_started >= step.within_s:
                    if step.optional:
                        self._check_started = None
                        self._done(step.check, True, f"{detail} (optional, continuing)")
                        continue
                    self._fail(step.check, detail)
                return pending()
            else:
                assert isinstance(step, MovedCheck | CloserCheck | CountCheck | FacingCheck)
                marked = self._marks.get(step.since)
                if marked is None:
                    self._fail(step.check, f"no mark named {step.since!r}")
                    return pending()
                ok, detail = evaluate(step, state, marked[0])
                if ok:
                    self._check_started = None
                    self._done(step.check, True, detail)
                    continue
                if self._check_started is None:
                    self._check_started = now
                if now - self._check_started >= step.within_s:
                    self._fail(step.check, detail)
                return pending()
        if self._index >= len(steps):
            self.progress.status = "passed"
            self.progress.message = "all steps passed"
        return pending()

    def _busy(
        self,
        orders: list[OrderIntent],
        speed: float | None,
        plan: str,
        closing: float | None,
        release: float | None,
        face: float | None,
    ) -> bool:
        return (
            bool(orders)
            or speed is not None
            or bool(plan)
            or closing is not None
            or release is not None
            or face is not None
        )

    def _done(self, kind: str, ok: bool, detail: str) -> None:
        self.progress.results.append(StepResult(step=self._index, kind=kind, ok=ok, detail=detail))
        self._index += 1

    def _fail(self, kind: str, detail: str) -> None:
        self.progress.results.append(
            StepResult(step=self._index, kind=kind, ok=False, detail=detail)
        )
        self.progress.status = "failed"
        self.progress.message = f"step {self._index} ({kind}) failed: {detail}"
