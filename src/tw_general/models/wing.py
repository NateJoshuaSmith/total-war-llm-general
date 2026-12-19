import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# A folder name: one word, not a path. "general" is the owner of units with no wing.
_WING_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}\Z")

WING_NAME_ERROR = (
    "wing name must be one word (a letter, then letters, digits, _ or -), and not general"
)


def is_wing_name(value: str) -> bool:
    """A wing folder name. ``general`` is not a wing."""
    return value != "general" and _WING_NAME.fullmatch(value) is not None


def is_owner_name(value: str) -> bool:
    """A wing name, or ``general`` for units the general keeps."""
    return value == "general" or is_wing_name(value)


class Wing(BaseModel):
    """One wing: the units it owns, and the intent the general gave it."""

    model_config = ConfigDict(frozen=True)

    name: str
    units: list[int] = Field(default_factory=list)
    intent: str = Field(default="", max_length=200)

    @field_validator("name")
    @classmethod
    def _safe_name(cls, value: str) -> str:
        if not is_wing_name(value):
            raise ValueError(WING_NAME_ERROR)
        return value

    @field_validator("units")
    @classmethod
    def _units_once(cls, value: list[int]) -> list[int]:
        if any(unit < 1 for unit in value):
            raise ValueError("unit indexes start at 1")
        if len(value) != len(set(value)):
            raise ValueError("a unit is listed twice")
        return sorted(value)

    @field_validator("intent")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("intent must be one line")
        return value


class WingRoster(BaseModel):
    """Which wing owns which of our units. A unit not listed belongs to the general."""

    model_config = ConfigDict(frozen=True)

    wings: list[Wing] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_owner(self) -> "WingRoster":
        names = [wing.name for wing in self.wings]
        if len(names) != len(set(names)):
            raise ValueError("wing names must be unique")
        seen: set[int] = set()
        for wing in self.wings:
            for unit in wing.units:
                if unit in seen:
                    raise ValueError(f"unit {unit} is in more than one wing")
                seen.add(unit)
        return self

    def owner(self, unit: int) -> str:
        """The wing that owns this unit, or ``general``."""
        for wing in self.wings:
            if unit in wing.units:
                return wing.name
        return "general"

    def owners(self) -> dict[int, str]:
        found: dict[int, str] = {}
        for wing in self.wings:
            for unit in wing.units:
                found[unit] = wing.name
        return found

    def units_of(self, name: str) -> list[int]:
        for wing in self.wings:
            if wing.name == name:
                return list(wing.units)
        return []

    def intent_of(self, name: str) -> str:
        for wing in self.wings:
            if wing.name == name:
                return wing.intent
        return ""
