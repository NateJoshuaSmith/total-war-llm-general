from pydantic import BaseModel, Field

# Steps of a smoke test, in the order a good run reaches them.
STEPS = [
    "start",
    "bridge_started",
    "game_launched",
    "script_loaded",
    "deployment",
    "battle_started",
    "state_written",
    "order_sent",
    "order_applied",
    "unit_moved",
    "scenario_passed",
]


class RunResult(BaseModel):
    passed: bool = False
    step: str = "start"
    error: str | None = None
    started_at: str = ""
    seconds: float = 0.0
    step_seconds: dict[str, float] = Field(default_factory=dict)
    decisions: int = 0
    decision_ms_p50: float | None = None
    decision_ms_p95: float | None = None
    decision_ms_max: float | None = None
    orders_sent: int = 0
    invalid_orders: int = 0
    invalid_order_rate: float | None = None
    unit_moved_m: float | None = None
    api_cost_usd: float = 0.0
    run_dir: str = ""
    scenario: str | None = None
