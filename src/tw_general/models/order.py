from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ToggleAction = Literal["fire_at_will", "skirmish", "melee"]


class MoveOrder(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int = Field(gt=0)
    unit: int = Field(ge=1)
    x: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)
    run: bool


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
