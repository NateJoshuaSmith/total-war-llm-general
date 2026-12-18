import argparse
import shutil
import sys
import time
from pathlib import Path

from tw_general.clients.bridge_process import BridgeProcess
from tw_general.clients.game_client import NapoleonClient
from tw_general.controllers.deploy import deploy_battle
from tw_general.controllers.game_dir import resolve_game_dir, resolve_scripts_dir
from tw_general.models.run_result import RunResult
from tw_general.repositories.game_files import LogTail
from tw_general.repositories.run_files import MetricsRepository
from tw_general.repositories.state_file import StateFileRepository
from tw_general.repositories.user_script import UserScriptRepository
from tw_general.services.run_service import RunService, Timeouts
from tw_general.services.startup_service import edit_startup_lines

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Smoke test in the real game: deploy, launch, start the battle, "
        "check one order moves a unit, then close everything and save the logs."
    )
    parser.add_argument("--battle", default="test1")
    parser.add_argument("--decider", choices=["scripted"], default="scripted")
    parser.add_argument("--runs-dir", default=str(_REPO_ROOT / "runs"))
    parser.add_argument("--game-dir", default=None)
    parser.add_argument("--scripts-dir", default=None)
    parser.add_argument("--total-seconds", type=float, default=420.0)
    return parser


def _summary(result: RunResult) -> str:
    verdict = "PASS" if result.passed else "FAIL"
    lines = [
        f"{verdict} at step '{result.step}' after {result.seconds:.0f} s",
        f"error: {result.error or '-'}",
        f"decisions: {result.decisions}, p50 {result.decision_ms_p50} ms, "
        f"p95 {result.decision_ms_p95} ms, max {result.decision_ms_max} ms",
        f"orders sent: {result.orders_sent}, invalid: {result.invalid_orders}, "
        f"unit moved: {result.unit_moved_m} m, API cost: ${result.api_cost_usd:.2f}",
        f"logs: {result.run_dir}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    game_dir = resolve_game_dir(args.game_dir)
    if not game_dir.is_dir():
        print(f"Game directory does not exist: {game_dir}", file=sys.stderr)
        raise SystemExit(2)
    started_at = time.strftime("%Y-%m-%d %H:%M:%S")
    run_dir = Path(args.runs_dir) / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.battle}"
    run_dir.mkdir(parents=True, exist_ok=True)
    print(f"Run folder: {run_dir}")

    for path in deploy_battle(args.battle, game_dir):
        print(f"Deployed {path}")
    state_path = game_dir / "twllm_state.txt"
    if state_path.exists():  # a state left from an earlier battle must not reach the bridge
        shutil.move(state_path, run_dir / "previous_state.txt")

    user_script = UserScriptRepository(resolve_scripts_dir(args.scripts_dir))
    original = user_script.read_lines() or []
    user_script.write_lines(edit_startup_lines(original, args.battle))

    game = NapoleonClient()
    bridge = BridgeProcess(run_dir, game_dir, args.decider)
    metrics = MetricsRepository(run_dir / "metrics.json")
    service = RunService(
        game,
        bridge,
        LogTail(game_dir / "twllm_bridge_log.txt"),
        StateFileRepository(state_path).read,
        metrics.read,
        Timeouts(total_s=args.total_seconds),
    )
    try:
        result = service.run()
    finally:
        bridge.stop()
        if service.pid is not None:
            game.kill(service.pid)
        user_script.write_lines(edit_startup_lines(user_script.read_lines() or [], None))
        (run_dir / "lua_log.txt").write_text("\n".join(service.lua_lines) + "\n", "utf-8")
        if state_path.exists():
            shutil.copy2(state_path, run_dir / "last_state.txt")

    result.started_at = started_at
    result.run_dir = str(run_dir)
    (run_dir / "result.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
    summary = _summary(result)
    (run_dir / "summary.txt").write_text(summary + "\n", encoding="utf-8")
    print(summary)
    raise SystemExit(0 if result.passed else 1)


if __name__ == "__main__":
    main()
