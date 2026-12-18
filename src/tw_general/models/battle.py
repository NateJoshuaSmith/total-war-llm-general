from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class General(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    experience: int = Field(ge=0)
    portrait: str = Field(min_length=1)
    category: str | None = Field(default=None, min_length=1)


class BattleUnit(BaseModel):
    """One unit on the field. `x` and `z` are game metres; XML writes them as x/y."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: str = Field(min_length=1)
    x: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)
    experience: int = Field(ge=0)
    width: float | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False,
        description="Formation width in metres. Omit to use the catalogue width.",
    )
    general: General | None = None


class DeploymentZone(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    x: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)
    width: float = Field(gt=0, allow_inf_nan=False)
    height: float = Field(gt=0, allow_inf_nan=False)


class BattleSide(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    faction: str = Field(min_length=1)
    zone: DeploymentZone
    facing: float = Field(allow_inf_nan=False)
    # 0 or 1. Omit to keep that side's value from the battle that already works:
    # 1 on the first side, 0 on the second.
    aggression: Literal[0, 1] | None = None
    units: list[BattleUnit]

    @model_validator(mode="after")
    def _at_least_one_unit(self) -> "BattleSide":
        if len(self.units) < 1:
            raise ValueError("each side needs at least one unit")
        return self


class Battle(BaseModel):
    """Alliance 0 is the first side and alliance 1 is the second, the army we command.

    Who the game's AI plays is ``ai_alliances``. The default is alliance 1.
    ``timeout_winner`` is the alliance that wins when time runs out. The default is 1.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    map: str = Field(min_length=1)
    climate: str = Field(min_length=1)
    # "ai" asks the script to log the player side's positions. "none" logs that
    # logging is off. Napoleon has no AI planner, so this does not move anyone.
    opponent: Literal["none", "ai"] = "none"
    # Alliance ids that get <non_playable />, so the game's AI plays that side.
    # [1] is today's file: the second side is the AI, the first is the player.
    ai_alliances: list[int] = Field(default_factory=lambda: [1])
    # Alliance that wins when the clock runs out. 1 is today's file: our side
    # wins by waiting, so the AI can hold. 0 gives the clock to the player side.
    timeout_winner: Literal[0, 1] = 1
    sides: list[BattleSide]

    @field_validator("ai_alliances")
    @classmethod
    def _alliance_ids(cls, ids: list[int]) -> list[int]:
        if any(alliance_id not in (0, 1) for alliance_id in ids):
            raise ValueError("ai_alliances ids must be 0 or 1")
        if len(ids) != len(set(ids)):
            raise ValueError("ai_alliances ids must not repeat")
        return ids

    @field_validator("name")
    @classmethod
    def _plain_name(cls, name: str) -> str:
        if not all(c.isascii() and (c.isalnum() or c == "_") for c in name):
            raise ValueError("name may only contain letters, digits and _")
        return name

    @model_validator(mode="after")
    def _exactly_two_sides(self) -> "Battle":
        if len(self.sides) != 2:
            raise ValueError("a battle needs exactly two sides")
        return self
