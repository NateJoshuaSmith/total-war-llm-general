import re
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    field_validator,
    model_validator,
)

from tw_general.models.decision import OrderIntent

_UNIT_ID = re.compile(r"^a(\d+)\.(\d+)\.(\d+)$")


def parse_unit_id(text: str) -> tuple[int, int, int]:
    """'a2.1.3' (the report's unit ID) -> (alliance, army, index)."""
    match = _UNIT_ID.match(text)
    if match is None:
        raise ValueError(f"unit id must look like a2.1.3, got {text!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


class _Step(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class OrderStep(_Step):
    """Send one order. Units are our army's indexes, as in send_order."""

    order: OrderIntent
    # Test settings, written on the same file as the order.
    reflex_closing_m: float | None = Field(default=None, ge=0, le=50, allow_inf_nan=False)
    reflex_release_m: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)
    reflex_face_m: float | None = Field(default=None, ge=0, le=300, allow_inf_nan=False)


class OrdersStep(_Step):
    """Send several orders as one batch. Each item is what an order step takes."""

    orders: list[OrderIntent] = Field(min_length=1)


class WaitStep(_Step):
    wait: float = Field(gt=0, description="seconds")


class MarkStep(_Step):
    """Remember the battle state now, under a name later checks can compare against."""

    mark: str = Field(min_length=1)


class ScreenshotStep(_Step):
    screenshot: str = Field(pattern=r"^[A-Za-z0-9_-]+$")


class SpeedStep(_Step):
    """Set the battle speed and send no orders. 1 is normal. The slowest is 0.1."""

    speed: float = Field(ge=0.1, le=1, allow_inf_nan=False)


class ReflexClosingStep(_Step):
    """Set how many metres of closing count as a charge, and send no orders.

    A test setting for the cavalry-square reflex. 0 means our own approach counts.
    """

    reflex_closing_m: float = Field(ge=0, le=50, allow_inf_nan=False)


class ReflexReleaseStep(_Step):
    """Set how far cavalry must be before a reflex square is left, and send no orders.

    A test setting. 50 means cavalry at 112 m counts as gone. 350 is the battle default.
    It may also set reflex_closing_m, and both go in the same file.
    """

    reflex_release_m: float = Field(ge=0, le=1000, allow_inf_nan=False)
    reflex_closing_m: float | None = Field(default=None, ge=0, le=50, allow_inf_nan=False)


class ReflexFaceStep(_Step):
    """Set how far the face reflex looks, and send no orders.

    A test setting. 0 turns the reflex off. 150 is the battle default.
    """

    reflex_face_m: float = Field(ge=0, le=300, allow_inf_nan=False)


class PlanStep(_Step):
    """Send this one-line plan and no orders."""

    plan: str = Field(min_length=1, max_length=120)

    @field_validator("plan")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("plan must be one line")
        return value


class _Check(_Step):
    unit: str
    since: str = "start"
    within_s: float = Field(default=0.0, ge=0, description="keep trying this long")

    @field_validator("unit")
    @classmethod
    def _unit_id(cls, value: str) -> str:
        parse_unit_id(value)
        return value


class MovedCheck(_Check):
    """The unit is at least min_m and at most max_m from where it was at `since`."""

    check: Literal["moved"]
    min_m: float | None = Field(default=None, ge=0)
    max_m: float | None = Field(default=None, ge=0)


class CloserCheck(_Check):
    """The unit got at least min_m closer to `to` than it was at `since`."""

    check: Literal["closer"]
    to: str
    min_m: float = Field(gt=0)

    @field_validator("to")
    @classmethod
    def _to_id(cls, value: str) -> str:
        parse_unit_id(value)
        return value


class CountCheck(_Check):
    """Men alive or ammo, compared with `since`: dropped or unchanged."""

    check: Literal["men", "ammo"]
    expect: Literal["dropped", "unchanged"]


class FacingCheck(_Check):
    """The unit faces `degrees`, within tolerance. 0 = +z, clockwise, as bearing."""

    check: Literal["facing"]
    degrees: float = Field(ge=0, lt=360)
    tolerance: float = Field(default=15.0, gt=0, le=90)


class ReflexCheck(_Step):
    """The cavalry-square reflex formed or left square for this unit on this tick.

    The state file carries the line only on the tick it happens, same as the Lua log.
    """

    check: Literal["reflex"]
    unit: str
    action: Literal["square", "unsquare"]
    within_s: float = Field(default=0.0, ge=0)
    # When time runs out, the step passes and the scenario continues.
    optional: bool = False

    @field_validator("unit")
    @classmethod
    def _unit_id(cls, value: str) -> str:
        parse_unit_id(value)
        return value


class _GroupCheck(_Step):
    """Checks that look at several of our units as one line."""

    units: list[str] = Field(min_length=2, max_length=8)
    since: str = "start"
    within_s: float = Field(default=0.0, ge=0, description="keep trying this long")

    @field_validator("units")
    @classmethod
    def _unit_ids(cls, value: list[str]) -> list[str]:
        for unit_id in value:
            parse_unit_id(unit_id)
        if len(set(value)) != len(value):
            raise ValueError("units must be unique")
        return value


class LineSlotsCheck(_GroupCheck):
    """Each unit is within max_m of its slot on the line at x, z, angle and width."""

    check: Literal["line_slots"]
    x: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)
    angle: float = Field(allow_inf_nan=False)
    width: float = Field(gt=0, allow_inf_nan=False)
    max_m: float = Field(default=25.0, gt=0)


class LineOrderCheck(_GroupCheck):
    """Left-to-right order across the line matches the order at `since`."""

    check: Literal["line_order"]
    angle: float = Field(allow_inf_nan=False)


class ArrivedTogetherCheck(_GroupCheck):
    """Each unit reached its slot, and the first and last arrival are within spread_s."""

    check: Literal["arrived_together"]
    x: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)
    angle: float = Field(allow_inf_nan=False)
    width: float = Field(gt=0, allow_inf_nan=False)
    max_m: float = Field(default=25.0, gt=0)
    spread_s: float = Field(default=15.0, gt=0)


class MinGapCheck(_GroupCheck):
    """Neighbouring units along the line have centres at least min_m apart."""

    check: Literal["min_gap"]
    min_m: float = Field(gt=0, allow_inf_nan=False)


class PaceCheck(BaseModel):
    """Metres per real second for one unit between two marks.

    With max_ratio, the pace from `from` to `to` must be at most that fraction of the
    pace from baseline_from to baseline_to. With record, the check always passes and
    the detail says whether the unit stopped.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    check: Literal["pace"]
    unit: str
    from_mark: str = Field(alias="from", min_length=1)
    to: str = Field(min_length=1)
    max_ratio: float | None = Field(default=None, gt=0)
    baseline_from: str | None = Field(default=None, min_length=1)
    baseline_to: str | None = Field(default=None, min_length=1)
    record: bool = False

    @field_validator("unit")
    @classmethod
    def _unit_id(cls, value: str) -> str:
        parse_unit_id(value)
        return value

    @model_validator(mode="after")
    def _needs_a_rule(self) -> "PaceCheck":
        if self.max_ratio is None:
            if not self.record:
                raise ValueError("a pace check needs max_ratio or record")
            return self
        if self.baseline_from is None or self.baseline_to is None:
            raise ValueError("max_ratio needs baseline_from and baseline_to")
        return self


def _step_kind(value: Any) -> str:
    keys = value if isinstance(value, dict) else value.__dict__
    # "orders" before "order": the names are different keys, and a batch is its own step.
    # Both settings on one step is the release step. Closing is listed first below.
    if "order" not in keys and "reflex_release_m" in keys and "reflex_closing_m" in keys:
        return "reflex_release_m"
    for kind in (
        "orders",
        "order",
        "wait",
        "mark",
        "screenshot",
        "speed",
        "plan",
        "reflex_closing_m",
        "reflex_release_m",
        "reflex_face_m",
    ):
        if kind in keys:
            return kind
    check = keys.get("check")
    if check in ("men", "ammo"):
        return "count"
    return str(check)


Step = Annotated[
    Annotated[OrdersStep, Tag("orders")]
    | Annotated[OrderStep, Tag("order")]
    | Annotated[WaitStep, Tag("wait")]
    | Annotated[MarkStep, Tag("mark")]
    | Annotated[ScreenshotStep, Tag("screenshot")]
    | Annotated[SpeedStep, Tag("speed")]
    | Annotated[PlanStep, Tag("plan")]
    | Annotated[ReflexClosingStep, Tag("reflex_closing_m")]
    | Annotated[ReflexReleaseStep, Tag("reflex_release_m")]
    | Annotated[ReflexFaceStep, Tag("reflex_face_m")]
    | Annotated[MovedCheck, Tag("moved")]
    | Annotated[CloserCheck, Tag("closer")]
    | Annotated[CountCheck, Tag("count")]
    | Annotated[FacingCheck, Tag("facing")]
    | Annotated[PaceCheck, Tag("pace")]
    | Annotated[ReflexCheck, Tag("reflex")]
    | Annotated[LineSlotsCheck, Tag("line_slots")]
    | Annotated[LineOrderCheck, Tag("line_order")]
    | Annotated[ArrivedTogetherCheck, Tag("arrived_together")]
    | Annotated[MinGapCheck, Tag("min_gap")],
    Discriminator(_step_kind),
]

Check = MovedCheck | CloserCheck | CountCheck | FacingCheck


class Scenario(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    battle: str = "test1"
    description: str = ""
    # Wall-clock seconds for test_run. Left out, the run keeps the 420 s default.
    time_limit_s: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    # ability_probe sets this. A FAILED line that says the unit does not support
    # an ability is recorded and does not fail the run. A tick error and a reflex
    # line do not fail the run either, so a refusal cannot stop the probe.
    record_unsupported: bool = False
    steps: list[Step] = Field(min_length=1)


class StepResult(BaseModel):
    step: int
    kind: str
    ok: bool
    detail: str


class ScenarioProgress(BaseModel):
    """What the scenario decider writes to scenario.json after every state."""

    name: str
    status: Literal["running", "passed", "failed"] = "running"
    step: int = 0
    total: int = 0
    message: str = ""
    results: list[StepResult] = Field(default_factory=list)
