import argparse
import shutil
import sys
import time
from pathlib import Path

from tw_general.clients.bridge_process import BridgeProcess
from tw_general.clients.game_client import NapoleonClient
from tw_general.clients.overlay_process import OverlayProcess
from tw_general.controllers.bridge import default_commander_dir
from tw_general.controllers.deploy import deploy_battle
from tw_general.controllers.game_dir import resolve_game_dir, resolve_scripts_dir
from tw_general.models.run_result import RunResult
from tw_general.repositories.battle_files import BattleRepository
from tw_general.repositories.game_files import LogTail
from tw_general.repositories.preferences import PreferencesRepository
from tw_general.repositories.run_files import (
    FullBattleTable,
    MetricsRepository,
    ProgressRepository,
    RunLogs,
    ScenarioRepository,
)
from tw_general.repositories.state_file import StateFileRepository
from tw_general.repositories.user_script import UserScriptRepository
from tw_general.services.battle_result import (
    decision_stats,
    format_wing_metrics,
    silence_fallbacks,
    wing_decision_stats,
)
from tw_general.services.run_service import RunService, Timeouts
from tw_general.services.startup_service import edit_startup_lines
from tw_general.services.windowed_mode import enable_windowed, restore_preferences

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Smoke test in the real game: deploy, launch, start the battle, "
        "check one order moves a unit, then close everything and save the logs."
    )
    parser.add_argument("--battle", default="test1")
    parser.add_argument(
        "--scenario",
        help="Run eval/scenarios/NAME.json instead of the one-order smoke test.",
    )
    parser.add_argument(
        "--decider",
        choices=["scripted", "commander", "vanilla"],
        default="scripted",
        help="scripted moves one unit by itself. commander reads a live session's decision file. "
        "vanilla writes no orders, so the game AI fights our side (full battles only).",
    )
    parser.add_argument(
        "--commander-dir",
        default=None,
        help="Folder the live session reads and writes. Defaults to runs/commander.",
    )
    parser.add_argument("--max-decision-age-s", type=float, default=None)
    parser.add_argument("--silence-s", type=float, default=None)
    parser.add_argument("--runs-dir", default=str(_REPO_ROOT / "runs"))
    parser.add_argument("--game-dir", default=None)
    parser.add_argument("--scripts-dir", default=None)
    parser.add_argument("--total-seconds", type=float, default=420.0)
    parser.add_argument(
        "--full-battle",
        action="store_true",
        help="Play the battle to the end (one side beaten) or --max-minutes, then say who won.",
    )
    parser.add_argument(
        "--max-minutes",
        type=float,
        default=25.0,
        help="Full battle: stop with no winner after this many minutes of battle.",
    )
    parser.add_argument(
        "--windowed",
        action="store_true",
        help="Run Napoleon windowed for this test, then restore the original display setting.",
    )
    parser.add_argument(
        "--overlay",
        action="store_true",
        help="Show the plan and latest orders in a click-through overlay over the game.",
    )
    return parser


def _summary(result: RunResult) -> str:
    verdict = "PASS" if result.passed else "FAIL"
    lines = [
        f"{verdict} at step '{result.step}' after {result.seconds:.0f} s"
        + (f" (scenario {result.scenario})" if result.scenario else ""),
        f"error: {result.error or '-'}",
        *_tick_error_lines(result),
        *([_crash_line(result)] if _crashed(result) else []),
        f"decisions: {result.decisions}, p50 {result.decision_ms_p50} ms, "
        f"p95 {result.decision_ms_p95} ms, max {result.decision_ms_max} ms",
        f"orders sent: {result.orders_sent}, invalid: {result.invalid_orders}, "
        f"unit moved: {result.unit_moved_m} m, API cost: ${result.api_cost_usd:.2f}",
        f"logs: {result.run_dir}",
    ]
    if result.full_battle:
        lines[-1:-1] = _full_battle_lines(result)
    return "\n".join(lines)


def _tick_error_lines(result: RunResult) -> list[str]:
    lines = [f"tick errors: {result.tick_errors}"]
    if result.tick_errors > 0 and result.tick_error_first:
        lines.append(f"first tick error: {result.tick_error_first}")
    return lines


def _crashed(result: RunResult) -> bool:
    return bool(result.error and "exited" in result.error)


def _crash_line(result: RunResult) -> str:
    last = result.crash_last_lua or "-"
    after = (
        "-"
        if result.crash_seconds_after_deployed is None
        else f"{result.crash_seconds_after_deployed} s"
    )
    click = "-" if result.crash_last_click_s is None else f"{result.crash_last_click_s} s"
    return f"crash: last lua: {last}; {after} after Deployed; last click at {click}"


def _winner_line(result: RunResult) -> str:
    """The summary winner line. A time-limit end names the 2x rule."""
    reason = result.end_reason or "no end seen"
    if reason.startswith("time limit"):
        minutes = reason.removeprefix("time limit (").removesuffix(" min)")
        return f"winner: {result.winner or '-'} (time limit {minutes} min, 2x rule)"
    return f"winner: {result.winner or '-'} ({reason}), {result.minutes_played} min of battle"


def _full_battle_lines(result: RunResult) -> list[str]:
    start, end = result.men_start, result.men_end
    rejected = sum(result.rejections.values())
    reasons = ", ".join(f"{kind} {count}" for kind, count in sorted(result.rejections.items()))
    return [
        _winner_line(result),
        f"men ours: {start.get('ours', '-')} -> {end.get('ours', '-')}, "
        f"theirs: {start.get('theirs', '-')} -> {end.get('theirs', '-')}",
        f"decisions handled: {_dash(result.decisions_handled)}, request to decision: "
        f"p50 {_dash(result.decision_seconds_p50)} s, max {_dash(result.decision_seconds_max)} s, "
        f"silence fallbacks: {_dash(result.silence_fallbacks)}",
        "report chars: p50 "
        f"{_count(result.report_chars_p50)}, max {_count(result.report_chars_max)}",
        f"orders rejected: {rejected}"
        + (f" ({reasons})" if reasons else "")
        + f", bridge tick errors: {result.bridge_errors}",
        *_wing_summary_lines(result),
        f"phases: {', '.join(result.phases) or '-'}",
    ]


def _wing_summary_lines(result: RunResult) -> list[str]:
    if result.wing_count is None:
        return []
    lines = [f"wings: {result.wing_count}"]
    for name, count in result.wing_decisions.items():
        p50 = result.wing_decision_seconds_p50.get(name)
        lines.append(f"wing {name}: {count} decisions, p50 {_dash(p50)} s")
    return lines


def _dash(value: object) -> str:
    return "-" if value is None else str(value)


def _count(value: float | None) -> str:
    """A character count. Whole numbers print without a decimal."""
    if value is None:
        return "-"
    rounded = round(value)
    if abs(value - rounded) < 1e-6:
        return str(int(rounded))
    return str(value)


def _add_commander_stats(result: RunResult, logs: RunLogs) -> None:
    records = logs.decision_records()
    handled, p50, worst = decision_stats(records)
    result.decisions_handled = handled
    result.decision_seconds_p50 = p50
    result.decision_seconds_max = worst
    result.silence_fallbacks = silence_fallbacks(logs.bridge_lines())
    wings = wing_decision_stats(records)
    result.wing_count = len(wings)
    result.wing_decisions = {name: count for name, count, _p50 in wings}
    result.wing_decision_seconds_p50 = {name: p50 for name, _count, p50 in wings}


def _metrics_row(result: RunResult, battle: str, decider: str) -> list[str]:
    start, end = result.men_start, result.men_end
    return [
        result.started_at[:10],
        battle,
        decider,
        "PASS" if result.passed else f"FAIL ({result.error})",
        result.winner or "-",
        _dash(result.minutes_played),
        f"{start.get('ours', '-')} -> {end.get('ours', '-')}",
        f"{start.get('theirs', '-')} -> {end.get('theirs', '-')}",
        _dash(result.decisions_handled),
        f"{_dash(result.decision_seconds_p50)} / {_dash(result.decision_seconds_max)}",
        f"{_count(result.report_chars_p50)} / {_count(result.report_chars_max)}",
        str(result.orders_sent),
        str(sum(result.rejections.values())),
        _dash(result.silence_fallbacks),
        str(result.bridge_errors),
        _wings_cell(result),
    ]


def _wings_cell(result: RunResult) -> str:
    if result.wing_count is None:
        return "-"
    stats = [
        (name, result.wing_decisions[name], result.wing_decision_seconds_p50.get(name))
        for name in result.wing_decisions
    ]
    return format_wing_metrics(stats)


def scenario_time_limit(total_seconds: float, time_limit_s: float | None) -> float:
    """A scenario may ask for longer than the default run limit."""
    if time_limit_s is None:
        return total_seconds
    return max(total_seconds, time_limit_s)


def _bridge(args: argparse.Namespace, run_dir: Path, game_dir: Path) -> BridgeProcess:
    if args.scenario:
        return BridgeProcess(
            run_dir,
            game_dir,
            "scenario",
            args.scenario,
            battle=args.battle,
            max_minutes=args.max_minutes,
        )
    return BridgeProcess(
        run_dir,
        game_dir,
        args.decider,
        commander_dir=Path(args.commander_dir) if args.commander_dir else None,
        max_decision_age_s=args.max_decision_age_s,
        silence_s=args.silence_s,
        battle=args.battle,
        max_minutes=args.max_minutes,
    )


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    if args.scenario and args.decider != "scripted":
        print("Use either --scenario or --decider commander, not both.", file=sys.stderr)
        raise SystemExit(2)
    if args.scenario and args.full_battle:
        print("Use either --scenario or --full-battle, not both.", file=sys.stderr)
        raise SystemExit(2)
    if args.decider == "vanilla" and not args.full_battle:
        print("--decider vanilla is the full-battle baseline. Add --full-battle.", file=sys.stderr)
        raise SystemExit(2)
    scenario = None
    if args.scenario:
        scenarios = ScenarioRepository(_REPO_ROOT / "eval" / "scenarios")
        if not scenarios.path(args.scenario).is_file():
            print(f"No scenario file: {scenarios.path(args.scenario)}", file=sys.stderr)
            raise SystemExit(2)
        scenario = scenarios.read(args.scenario)
        args.battle = scenario.battle  # the scenario names its battle
    game_dir = resolve_game_dir(args.game_dir)
    if not game_dir.is_dir():
        print(f"Game directory does not exist: {game_dir}", file=sys.stderr)
        raise SystemExit(2)
    started_at = time.strftime("%Y-%m-%d %H:%M:%S")
    label = args.scenario or args.battle
    run_dir = Path(args.runs_dir) / f"{time.strftime('%Y%m%d-%H%M%S')}-{label}"
    run_dir.mkdir(parents=True, exist_ok=True)
    print(f"Run folder: {run_dir}")
    if args.decider == "commander":
        folder = Path(args.commander_dir) if args.commander_dir else default_commander_dir()
        print(f"Commander folder: {folder}")
        print("The general runs: python -m tw_general.controllers.commander wait")

    battle = BattleRepository().read(_REPO_ROOT / "eval" / "battles" / f"{args.battle}.json")
    for path in deploy_battle(args.battle, game_dir):
        print(f"Deployed {path}")
    state_path = game_dir / "twllm_state.txt"
    if state_path.exists():  # a state left from an earlier battle must not reach the bridge
        shutil.move(state_path, run_dir / "previous_state.txt")

    scripts_dir = resolve_scripts_dir(args.scripts_dir)
    user_script = UserScriptRepository(scripts_dir)
    original = user_script.read_lines() or []
    user_script.write_lines(edit_startup_lines(original, args.battle))

    preferences = PreferencesRepository(scripts_dir)
    original_preferences: bytes | None = None
    overlay: OverlayProcess | None = None
    overlay_failed = False
    game = NapoleonClient()
    if args.scenario:
        read_scenario = ProgressRepository(run_dir / "scenario.json").read
    else:
        read_scenario = None
    bridge = _bridge(args, run_dir, game_dir)
    metrics = MetricsRepository(run_dir / "metrics.json")
    timeouts = Timeouts(
        total_s=scenario_time_limit(
            args.total_seconds, None if scenario is None else scenario.time_limit_s
        )
    )
    if args.full_battle:
        timeouts.max_battle_s = args.max_minutes * 60
        # Loading and deployment come on top of the battle itself.
        timeouts.total_s = max(args.total_seconds, timeouts.max_battle_s + 360)
    service = RunService(
        game,
        bridge,
        LogTail(game_dir / "twllm_bridge_log.txt"),
        StateFileRepository(state_path).read,
        metrics.read,
        timeouts,
        read_scenario=read_scenario,
        our_alliance=battle.our_alliance,
        full_battle=args.full_battle,
        record_unsupported=scenario is not None and scenario.record_unsupported,
    )
    try:
        if args.windowed:
            try:
                original_preferences = enable_windowed(preferences)
            except (OSError, UnicodeError, ValueError) as error:
                print(f"Could not set windowed mode: {error}", file=sys.stderr)
                raise SystemExit(2) from error
        if args.overlay:
            overlay = OverlayProcess(run_dir)
            overlay.start()
        result = service.run()
    finally:
        if overlay is not None:
            overlay_failed = overlay.failed()
            overlay.stop()
        bridge.stop()
        if service.pid is not None:
            game.kill(service.pid)
        user_script.write_lines(edit_startup_lines(user_script.read_lines() or [], None))
        if original_preferences is not None:
            restore_preferences(preferences, original_preferences)
        (run_dir / "lua_log.txt").write_text("\n".join(service.lua_lines) + "\n", "utf-8")
        if state_path.exists():
            shutil.copy2(state_path, run_dir / "last_state.txt")

    result.started_at = started_at
    result.run_dir = str(run_dir)
    result.scenario = args.scenario
    if args.full_battle:
        if args.decider == "commander":
            _add_commander_stats(result, RunLogs(run_dir))
        FullBattleTable(_REPO_ROOT / "eval" / "metrics.md").append(
            _metrics_row(result, args.battle, args.decider)
        )
    (run_dir / "result.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
    summary = _summary(result)
    if overlay_failed:
        summary += "\noverlay failed"
    (run_dir / "summary.txt").write_text(summary + "\n", encoding="utf-8")
    print(summary)
    raise SystemExit(0 if result.passed else 1)


if __name__ == "__main__":
    main()
