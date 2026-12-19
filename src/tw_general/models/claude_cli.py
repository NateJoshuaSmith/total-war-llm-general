from pydantic import BaseModel, ConfigDict


class ClaudeCliResult(BaseModel):
    """One print-mode Claude CLI call. Tests hand this back from a fake client."""

    model_config = ConfigDict(frozen=True)

    ok: bool
    text: str = ""
    seconds: float = 0.0
    exit_code: int | None = None
    timed_out: bool = False
    error: str = ""
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
    cost_usd: float | None = None
