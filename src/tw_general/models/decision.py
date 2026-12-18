from pydantic import BaseModel, ConfigDict, Field


class MoveIntent(BaseModel):
    """A move a decider wants. The bridge gives it a seq when it is sent."""

    model_config = ConfigDict(frozen=True)

    unit: int = Field(ge=1)
    x: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)
    run: bool = True


class Decision(BaseModel):
    model_config = ConfigDict(frozen=True)

    orders: list[MoveIntent] = Field(default_factory=list)
    note: str = ""


class BridgeMetrics(BaseModel):
    """Counters for one bridge run, written to metrics.json after every decision."""

    states_read: int = 0
    decisions: int = 0
    decision_ms: list[float] = Field(default_factory=list)
    orders_sent: int = 0
    invalid_orders: int = 0
    dropped_orders: int = 0
    errors: int = 0
    first_order_seq: str | None = None
