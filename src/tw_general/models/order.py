from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ToggleAction = Literal["fire_at_will", "skirmish", "melee"]

# Names CA's scripts pass to perform_special_ability, and the ones in our battle XML.
AbilityName = Literal[
    "square_formation",
    "fire_and_advance",
    "wedge_formation",
    "unlimber",
    "rally",
    "light_infantry_behaviour",
]


class MoveOrder(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int = Field(gt=0)
    unit: int = Field(ge=1)
    x: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)
    run: bool
    # Degrees. 0 faces +z (north); clockwise, the same convention as bearing.
    angle: float | None = Field(default=None, allow_inf_nan=False)
    width: float | None = Field(default=None, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _angle_and_width_together(self) -> "MoveOrder":
        if (self.angle is None) != (self.width is None):
            raise ValueError("angle and width must both be set, or neither")
        return self


class GroupMoveOrder(BaseModel):
    """Move several of our units as one group, like a player's drag."""

    model_config = ConfigDict(frozen=True)

    seq: int = Field(gt=0)
    units: tuple[int, ...] = Field(min_length=2, max_length=8)
    x: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)
    angle: float = Field(allow_inf_nan=False)
    width: float = Field(gt=0, allow_inf_nan=False)
    run: bool

    @model_validator(mode="after")
    def _units_are_ours_and_unique(self) -> "GroupMoveOrder":
        if any(unit < 1 for unit in self.units):
            raise ValueError("each unit id must be >= 1")
        if len(set(self.units)) != len(self.units):
            raise ValueError("units must be unique")
        return self


class ReleaseOrder(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int = Field(gt=0)
    unit: int = Field(ge=1)


class HaltOrder(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int = Field(gt=0)
    unit: int = Field(ge=1)


class AttackOrder(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int = Field(gt=0)
    unit: int = Field(ge=1)
    target: int = Field(ge=1)
    run: bool


class ToggleOrder(BaseModel):
    """Fire at will, skirmish or melee, on or off."""

    model_config = ConfigDict(frozen=True)

    seq: int = Field(gt=0)
    unit: int = Field(ge=1)
    action: ToggleAction
    on: bool


class CameraOrder(BaseModel):
    """Point the camera at one of our units. Does not take control of it."""

    model_config = ConfigDict(frozen=True)

    seq: int = Field(gt=0)
    unit: int = Field(ge=1)


class AbilityOrder(BaseModel):
    """Form square, fire and advance, wedge, unlimber artillery, rally, or light infantry mode."""

    model_config = ConfigDict(frozen=True)

    seq: int = Field(gt=0)
    unit: int = Field(ge=1)
    name: AbilityName


Order = (
    MoveOrder
    | GroupMoveOrder
    | ReleaseOrder
    | HaltOrder
    | AttackOrder
    | ToggleOrder
    | CameraOrder
    | AbilityOrder
)


class BattleSpeed(BaseModel):
    """Battle clock. 1 is normal. The slowest is 0.1. There is no pause."""

    model_config = ConfigDict(frozen=True)

    speed: float = Field(ge=0.1, le=1, allow_inf_nan=False)
