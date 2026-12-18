import argparse
import logging
import sys
import time
from pathlib import Path

from tw_general.clients.screenshot import ScreenshotClient
from tw_general.controllers.game_dir import resolve_game_dir
from tw_general.repositories.orders_file import OrdersFileRepository
from tw_general.repositories.run_files import (
    MetricsRepository,
    ProgressRepository,
    ScenarioRepository,
    SnapshotRepository,
)
from tw_general.repositories.state_file import StateFileRepository
from tw_general.services.bridge_service import BridgeService, Decider
from tw_general.services.commander_decider import CommanderDecider
from tw_general.services.deciders import ScriptedDecider
from tw_general.services.order_service import OrderService
from tw_general.services.scenario_decider import ScenarioDecider

_REPO_ROOT = Path(__file__).resolve().parents[3]
SCENARIOS_DIR = _REPO_ROOT / "eval" / "scenarios"

STOP_FILE = "stop"


def default_commander_dir() -> Path:
    """The folder a live session reads and writes. Git-ignored."""
    return _REPO_ROOT / "runs" / "commander"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the bridge: read the battle state, decide, write orders."
    )
    parser.add_argument("--run-dir", required=True, help="Folder for the log, metrics, snapshots.")
    parser.add_argument(
        "--decider",
        choices=["scripted", "scenario", "commander"],
        default="scripted",
    )
    parser.add_argument(
        "--scenario", help="Scenario name in eval/scenarios/ (with --decider scenario)."
    )
    parser.add_argument("--interval", type=float, default=0.5, help="Seconds between checks.")
    parser.add_argument("--max-seconds", type=float, default=None)
    parser.add_argument("--our-alliance", type=int, default=2)
    parser.add_argument(
        "--game-dir",
        default=None,
        help="Napoleon install folder. Defaults to TWLLM_GAME_DIR, else the Steam path.",
    )
    parser.add_argument(
        "--commander-dir",
        default=None,
        help="Folder the live session reads and writes. Defaults to runs/commander.",
    )
    parser.add_argument(
        "--max-decision-age-s",
        type=float,
        default=45.0,
        help="Refuse a decision older than this many seconds of battle time.",
    )
    parser.add_argument(
        "--silence-s",
        type=float,
        default=60.0,
        help="Hand units back to the game AI after this many real seconds without a decision.",
    )
    parser.add_argument(
        "--display",
        choices=("plan", "off"),
        default="plan",
        help="Write the general's plan into the orders file, or not. The default is plan.",
    )
    return parser


def _logger(path: Path) -> logging.Logger:
    logger = logging.getLogger("tw_general.bridge")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    formatter = logging.Formatter(
        "%(asctime)s.%(msecs)03d %(levelname)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
    for handler in (logging.FileHandler(path, encoding="utf-8"), logging.StreamHandler()):
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    return logger


def _close_logger(logger: logging.Logger) -> None:
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)


def _make_decider(args: argparse.Namespace, run_dir: Path, log: logging.Logger) -> Decider:
    if args.decider == "scenario":
        if not args.scenario:
            print("--decider scenario needs --scenario NAME", file=sys.stderr)
            raise SystemExit(2)
        return ScenarioDecider(
            ScenarioRepository(SCENARIOS_DIR).read(args.scenario),
            ProgressRepository(run_dir / "scenario.json").write,
            ScreenshotClient(run_dir / "screenshots").take,
        )
    if args.decider == "commander":
        if args.scenario:
            print("--decider commander does not use --scenario", file=sys.stderr)
            raise SystemExit(2)
        folder = Path(args.commander_dir) if args.commander_dir else default_commander_dir()
        decider = CommanderDecider(
            folder,
            run_dir,
            our_alliance=args.our_alliance,
            max_decision_age_s=args.max_decision_age_s,
            silence_s=args.silence_s,
            logger=log,
        )
        decider.prepare()
        log.info("commander folder: %s", folder)
        return decider
    return ScriptedDecider(our_alliance=args.our_alliance)


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    game_dir = resolve_game_dir(args.game_dir)
    if not game_dir.is_dir():
        print(f"Game directory does not exist: {game_dir}", file=sys.stderr)
        raise SystemExit(2)
    run_dir = Path(args.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    log = _logger(run_dir / "bridge_log.txt")
    try:
        decider = _make_decider(args, run_dir, log)
        service = BridgeService(
            StateFileRepository(game_dir / "twllm_state.txt"),
            OrderService(OrdersFileRepository(game_dir / "twllm_orders.txt")),
            decider,
            log,
            snapshots=SnapshotRepository(run_dir / "snapshots"),
            metrics_file=MetricsRepository(run_dir / "metrics.json"),
            our_alliance=args.our_alliance,
            display=args.display,
        )
        log.info(
            "bridge started: decider=%s scenario=%s display=%s game_dir=%s",
            args.decider,
            args.scenario or "-",
            args.display,
            game_dir,
        )
        started = time.monotonic()
        stop = run_dir / STOP_FILE
        while not stop.exists():
            if args.max_seconds is not None and time.monotonic() - started > args.max_seconds:
                log.info("bridge stopping: max seconds reached")
                break
            service.tick()
            time.sleep(args.interval)
        else:
            log.info("bridge stopping: stop file found")
        log.info("bridge stopped")
    finally:
        _close_logger(log)


if __name__ == "__main__":
    main()
