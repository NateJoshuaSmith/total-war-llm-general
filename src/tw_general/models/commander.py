from pydantic import BaseModel, ConfigDict, Field, field_validator

from tw_general.models.decision import OrderIntent


class CommanderDecision(BaseModel):
    """The decision.json a live session writes. Orders may be empty (hold)."""

    model_config = ConfigDict(frozen=True)

    request_id: int
    plan: str = Field(default="", max_length=120)
    orders: list[OrderIntent] = Field(default_factory=list)

    @field_validator("plan")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("plan must be one line")
        return value
