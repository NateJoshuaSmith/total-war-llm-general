from tw_general.controllers.test_run import _metrics_row, _summary
from tw_general.models.run_result import RunResult


def _result() -> RunResult:
    return RunResult(
        passed=True,
        step="battle_over",
        started_at="2026-12-18 01:00:00",
        full_battle=True,
        winner="ours",
        end_reason="one side beaten",
        minutes_played=12.5,
        men_start={"ours": 816, "theirs": 588},
        men_end={"ours": 600, "theirs": 120},
        phases=["Deployment", "Deployed"],
        rejections={"dead": 2, "off_map": 1},
        orders_sent=40,
        decisions_handled=30,
        decision_seconds_p50=11.0,
        decision_seconds_max=28.0,
        report_chars_p50=400,
        report_chars_max=900,
        silence_fallbacks=0,
    )


def test_summary_has_the_full_battle_lines() -> None:
    text = _summary(_result())
    assert "winner: ours (one side beaten), 12.5 min of battle" in text
    assert "men ours: 816 -> 600, theirs: 588 -> 120" in text
    assert "decisions handled: 30, request to decision: p50 11.0 s, max 28.0 s" in text
    assert "report chars: p50 400, max 900" in text
    assert "orders rejected: 3 (dead 2, off_map 1), bridge tick errors: 0" in text
    assert "tick errors: 0" in text
    assert text.splitlines()[-1].startswith("logs:")


def test_summary_time_limit_names_the_2x_rule() -> None:
    result = _result()
    result.end_reason = "time limit (20 min)"
    result.minutes_played = 20.0
    text = _summary(result)
    assert "winner: ours (time limit 20 min, 2x rule)" in text


def test_smoke_summary_has_no_full_battle_lines() -> None:
    assert "winner:" not in _summary(RunResult(passed=True, step="unit_moved"))
    assert "tick errors: 0" in _summary(RunResult(passed=True, step="unit_moved"))


def test_summary_shows_the_tick_error_count_and_the_first_line() -> None:
    text = _summary(
        RunResult(
            passed=True,
            step="battle_over",
            full_battle=True,
            tick_errors=2,
            tick_error_first="tick ERR: 'for' limit must be a number",
        )
    )
    assert "tick errors: 2" in text
    assert "first tick error: tick ERR: 'for' limit must be a number" in text


def test_crash_summary_names_the_last_lua_line_deployed_gap_and_click() -> None:
    text = _summary(
        RunResult(
            passed=False,
            step="state_written",
            error="Napoleon.exe exited (crash or closed)",
            crash_last_lua="2026-12-18 18:24:17 opponent: positions 1=(-319.9,-328.5)",
            crash_seconds_after_deployed=48.0,
            crash_last_click_s=31.7,
        )
    )
    assert (
        "crash: last lua: 2026-12-18 18:24:17 opponent: positions 1=(-319.9,-328.5); "
        "48.0 s after Deployed; last click at 31.7 s"
    ) in text
    assert "crash:" not in _summary(RunResult(passed=True, step="unit_moved"))


def test_metrics_row() -> None:
    row = _metrics_row(_result(), "test1", "commander")
    assert row[:6] == ["2026-12-18", "test1", "commander", "PASS", "ours", "12.5"]
    assert row[6:8] == ["816 -> 600", "588 -> 120"]
    assert row[9] == "11.0 / 28.0"
    assert row[10] == "400 / 900"
    assert row[12] == "3"
    assert row[-1] == "-"


def test_summary_and_metrics_include_each_wing() -> None:
    result = _result()
    result.wing_count = 2
    result.wing_decisions = {"left": 12, "right": 11}
    result.wing_decision_seconds_p50 = {"left": 4.5, "right": 5.0}
    text = _summary(result)
    assert "wings: 2" in text
    assert "wing left: 12 decisions, p50 4.5 s" in text
    assert "wing right: 11 decisions, p50 5.0 s" in text
    row = _metrics_row(result, "test4", "commander")
    assert row[-1] == "2; left 12 p50 4.5; right 11 p50 5.0"
