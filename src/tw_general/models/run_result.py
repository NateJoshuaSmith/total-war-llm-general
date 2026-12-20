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
    "battle_over",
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
    # Full battles only (test_run --full-battle).
    full_battle: bool = False
    winner: str | None = None  # ours, theirs, or none (2x rule at the time limit)
    end_reason: str | None = None
    minutes_played: float | None = None
    men_start: dict[str, int] = Field(default_factory=dict)  # ours / theirs
    men_end: dict[str, int] = Field(default_factory=dict)
    phases: list[str] = Field(default_factory=list)
    rejections: dict[str, int] = Field(default_factory=dict)
    bridge_errors: int = 0
    # Lua `tick ERR` lines. Full battles keep going; 5 with no state written fail.
    tick_errors: int = 0
    tick_error_first: str | None = None
    decisions_handled: int | None = None
    decision_seconds_p50: float | None = None
    decision_seconds_max: float | None = None
    # Length of the request report, one sample per decision (p50 and max).
    report_chars_p50: float | None = None
    report_chars_max: float | None = None
    silence_fallbacks: int | None = None
    # Wings used in a commander full battle. Empty when the general fought alone.
    wing_count: int | None = None
    wing_decisions: dict[str, int] = Field(default_factory=dict)
    wing_decision_seconds_p50: dict[str, float | None] = Field(default_factory=dict)
    # When Napoleon.exe vanishes: last Lua line, seconds after Deployed, last click.
    crash_last_lua: str | None = None
    crash_seconds_after_deployed: float | None = None
    crash_last_click_s: float | None = None
