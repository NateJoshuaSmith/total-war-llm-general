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

from tw_general.models.order import AbilityName

LINE_SPACING_DEFAULT = 82.0
LINE_SPACING_MIN = 50.0
LINE_SPACING_MAX = 140.0


class MoveIntent(BaseModel):
    """A move a decider wants. The bridge gives it a seq when it is sent."""

    model_config = ConfigDict(frozen=True)

    action: Literal["move"] = "move"
    unit: int = Field(ge=1)
    x: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)
    run: bool = True
    # Degrees. 0 faces +z (north); clockwise, the same convention as bearing.
    angle: float | None = Field(default=None, allow_inf_nan=False)
    width: float | None = Field(default=None, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _angle_and_width_together(self) -> "MoveIntent":
        if (self.angle is None) != (self.width is None):
            raise ValueError("angle and width must both be set, or neither")
        return self


class GroupMoveIntent(BaseModel):
    """Move 2 to 8 of our units as one group. The bridge writes one group_move order."""

    model_config = ConfigDict(frozen=True)

    action: Literal["group_move"] = "group_move"
    units: list[int] = Field(min_length=2, max_length=8)
    x: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)
    angle: float = Field(allow_inf_nan=False)
    width: float = Field(gt=0, allow_inf_nan=False)
    run: bool = False

    @field_validator("units")
    @classmethod
    def _units_are_ours_and_unique(cls, value: list[int]) -> list[int]:
        if any(unit < 1 for unit in value):
            raise ValueError("each unit id must be >= 1")
        if len(set(value)) != len(value):
            raise ValueError("units must be unique")
        return value


class ReleaseIntent(BaseModel):
    """Hand a unit back to the game's AI."""

    model_config = ConfigDict(frozen=True)

    action: Literal["release"] = "release"
    unit: int = Field(ge=1)


class HaltIntent(BaseModel):
    """Stop a unit where it is. It stays under our control."""

    model_config = ConfigDict(frozen=True)

    action: Literal["halt"] = "halt"
    unit: int = Field(ge=1)


class AttackIntent(BaseModel):
    """Attack one enemy unit. target is the enemy army's unit index (a1.1.N in the report)."""

    model_config = ConfigDict(frozen=True)

    action: Literal["attack"] = "attack"
    unit: int = Field(ge=1)
    target: int = Field(ge=1)
    run: bool = True


class ToggleIntent(BaseModel):
    """Turn fire at will, skirmish or melee on or off. The unit stays under our control."""

    model_config = ConfigDict(frozen=True)

    action: Literal["fire_at_will", "skirmish", "melee"]
    unit: int = Field(ge=1)
    on: bool


class CameraIntent(BaseModel):
    """Point the camera at one of our units. Does not take control of it."""

    model_config = ConfigDict(frozen=True)

    action: Literal["camera"] = "camera"
    unit: int = Field(ge=1)


class AbilityIntent(BaseModel):
    """Form square, fire and advance, wedge, unlimber artillery, rally, or light infantry mode."""

    model_config = ConfigDict(frozen=True)

    action: Literal["ability"] = "ability"
    unit: int = Field(ge=1)
    name: AbilityName


class LineIntent(BaseModel):
    """Place our infantry in one row. The bridge turns this into walk moves."""

    model_config = ConfigDict(frozen=True)

    action: Literal["line"] = "line"
    z: float = Field(allow_inf_nan=False)
    x_center: float = Field(default=0, allow_inf_nan=False)
    spacing: float = Field(default=LINE_SPACING_DEFAULT, allow_inf_nan=False)

    @field_validator("spacing")
    @classmethod
    def _spacing_range(cls, value: float) -> float:
        if not LINE_SPACING_MIN <= value <= LINE_SPACING_MAX:
            shown = str(int(value)) if value == int(value) else f"{value:g}"
            raise ValueError(
                f"spacing {shown} is outside {LINE_SPACING_MIN:g} to {LINE_SPACING_MAX:g} m"
            )
        return value


def _action_of(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("action", "move"))
    return str(getattr(value, "action", "move"))


# Every order a decider can give. A new order type (#41-#45, #54) adds a model
# here and one entry in BridgeService's dispatch table.
OrderIntent = Annotated[
    Annotated[MoveIntent, Tag("move")]
    | Annotated[ReleaseIntent, Tag("release")]
    | Annotated[HaltIntent, Tag("halt")]
    | Annotated[AttackIntent, Tag("attack")]
    | Annotated[ToggleIntent, Tag("fire_at_will")]
    | Annotated[ToggleIntent, Tag("skirmish")]
    | Annotated[ToggleIntent, Tag("melee")]
    | Annotated[CameraIntent, Tag("camera")]
    | Annotated[AbilityIntent, Tag("ability")]
    | Annotated[LineIntent, Tag("line")]
    | Annotated[GroupMoveIntent, Tag("group_move")],
    Discriminator(_action_of),
]


class Decision(BaseModel):
    model_config = ConfigDict(frozen=True)

    orders: list[OrderIntent] = Field(default_factory=list)
    # 1 is normal speed. The slowest is 0.1. None leaves the speed alone.
    speed: float | None = Field(default=None, ge=0.1, le=1, allow_inf_nan=False)
    # One line of the plan. Empty means the orders file gets no plan=.
    plan: str = ""
    # Test setting for how many metres of closing form square. None leaves it alone.
    reflex_closing_m: float | None = Field(default=None, ge=0, le=50, allow_inf_nan=False)
    # Test setting for how far cavalry must be before square is left. None leaves it alone.
    reflex_release_m: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)
    # Test setting for how far the face reflex looks. 0 turns it off. None leaves it alone.
    reflex_face_m: float | None = Field(default=None, ge=0, le=300, allow_inf_nan=False)
    note: str = ""


def intent_units(order: OrderIntent) -> tuple[int, ...]:
    """Unit ids this order names. A line order names none until it is expanded."""
    if isinstance(order, GroupMoveIntent):
        return tuple(order.units)
    unit = getattr(order, "unit", None)
    if isinstance(unit, int):
        return (unit,)
    return ()


class BridgeMetrics(BaseModel):
    """Counters for one bridge run, written to metrics.json after every decision."""

    states_read: int = 0
    decisions: int = 0
    decision_ms: list[float] = Field(default_factory=list)
    # Characters in the request report, one number per decision.
    report_chars: list[int] = Field(default_factory=list)
    orders_sent: int = 0
    invalid_orders: int = 0
    # How many orders the validator turned down, by reason kind (no_such_unit, dead, ...).
    rejections: dict[str, int] = Field(default_factory=dict)
    dropped_orders: int = 0
    errors: int = 0
    first_order_seq: str | None = None
