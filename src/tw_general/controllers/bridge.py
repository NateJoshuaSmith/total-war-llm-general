import argparse
import logging
import sys
import time
from pathlib import Path

from pydantic import ValidationError

from tw_general.clients.screenshot import ScreenshotClient
from tw_general.controllers.game_dir import resolve_game_dir
from tw_general.models.battle import Battle
from tw_general.repositories.battle_files import BattleRepository
from tw_general.repositories.game_files import LogTail
from tw_general.repositories.orders_file import OrdersFileRepository
from tw_general.repositories.run_files import (
    MetricsRepository,
    ProgressRepository,
    ScenarioRepository,
    SnapshotRepository,
)
from tw_general.repositories.square_units_file import SquareUnitsFileRepository
from tw_general.repositories.state_file import StateFileRepository
from tw_general.repositories.unit_abilities import UnitAbilitiesRepository, packaged_unit_abilities
from tw_general.services.bridge_service import BridgeService, Decider
from tw_general.services.deciders import ScriptedDecider, VanillaDecider
from tw_general.services.line_advance import enemy_wins_on_time
from tw_general.services.order_service import OrderService
from tw_general.services.order_validator import OrderValidator
from tw_general.services.scenario_decider import ScenarioDecider
from tw_general.services.situation import DEFAULT_TIME_CAP_S
from tw_general.services.square_units import SquareUnitsPublisher
from tw_general.services.unit_abilities import AbilityBook, types_for_alliance
from tw_general.services.wing_loops import WingLoops

_REPO_ROOT = Path(__file__).resolve().parents[3]
SCENARIOS_DIR = _REPO_ROOT / "eval" / "scenarios"
BATTLES_DIR = _REPO_ROOT / "eval" / "battles"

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
        choices=["scripted", "scenario", "commander", "vanilla"],
        default="scripted",
        help="scripted moves one unit. commander reads a live session. "
        "vanilla writes nothing, so the game AI keeps our side.",
    )
    parser.add_argument(
        "--scenario", help="Scenario name in eval/scenarios/ (with --decider scenario)."
    )
    parser.add_argument("--interval", type=float, default=0.5, help="Seconds between checks.")
    parser.add_argument("--max-seconds", type=float, default=None)
    parser.add_argument(
        "--battle",
        default="test1",
        help="Battle file in eval/battles/. The commander maps our unit indexes to types.",
    )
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
        help=(
            "After this many real seconds without a decision, release the general's "
            "units to the game AI. A wing keeps its orders for this long, then gives "
            "its units back to the general after twice as long."
        ),
    )
    parser.add_argument(
        "--display",
        choices=("plan", "off"),
        default="plan",
        help="Write the general's plan into the orders file, or not. The default is plan.",
    )
    parser.add_argument(
        "--full-report-every",
        type=int,
        default=5,
        help="Commander requests between full reports. The default is 5.",
    )
    parser.add_argument(
        "--max-minutes",
        type=float,
        default=25.0,
        help="Battle time cap used for the situation line. The default is 25.",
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


def _load_battle(battle_name: str, log: logging.Logger) -> Battle | None:
    """The battle file, or nothing when it cannot be read. One warning either way."""
    try:
        return BattleRepository().read(BATTLES_DIR / f"{battle_name}.json")
    except (OSError, ValidationError, ValueError) as exc:
        log.warning("battle %s not loaded: %s", battle_name, exc)
        return None


def _our_alliance(battle: Battle | None, battle_name: str, log: logging.Logger) -> int:
    """Lua alliance from the battle file. A missing file keeps today's side, alliance 2."""
    if battle is None:
        log.warning("our side: %s not loaded, commanding lua alliance 2", battle_name)
        return 2
    log.info("our side: xml %s (lua alliance %s)", battle.our_side, battle.our_alliance)
    return battle.our_alliance


def _must_attack(battle: Battle | None, log: logging.Logger) -> bool:
    """True when the clock gives the win to the other XML alliance.

    ``timeout_winner`` and ``our_side`` are XML ids. Lua alliances are one higher,
    so they are not compared here. A missing battle leaves the advance rule off.
    """
    if battle is None:
        log.info("line advance: off (battle unknown)")
        return False
    on = enemy_wins_on_time(battle.timeout_winner, battle.our_side)
    log.info(
        "line advance: %s (timeout xml %s, our xml %s)",
        "on" if on else "off",
        battle.timeout_winner,
        battle.our_side,
    )
    return on


def _load_ability_table(
    battle: Battle | None,
    battle_name: str,
    alliance: int,
    log: logging.Logger,
) -> tuple[dict[str, tuple[str, ...]], dict[int, str]]:
    """Ability table and our unit types. A missing file leaves that half empty."""
    try:
        table = UnitAbilitiesRepository(packaged_unit_abilities()).read()
    except (OSError, ValueError) as exc:
        log.warning("ability table not loaded: %s", exc)
        table = {}
    types = {} if battle is None else types_for_alliance(battle, alliance)
    log.info(
        "ability table: battle %s, %d types, %d units mapped",
        battle_name,
        len(table),
        len(types),
    )
    return table, types


def _make_decider(
    args: argparse.Namespace,
    run_dir: Path,
    log: logging.Logger,
    abilities: AbilityBook | None,
    our_alliance: int,
    must_attack: bool = False,
    timeout_winner: int | None = None,
    our_side: int | None = None,
    time_cap_s: float | None = None,
) -> Decider:
    if args.decider == "scenario":
        if not args.scenario:
            print("--decider scenario needs --scenario NAME", file=sys.stderr)
            raise SystemExit(2)
        return ScenarioDecider(
            ScenarioRepository(SCENARIOS_DIR).read(args.scenario),
            ProgressRepository(run_dir / "scenario.json").write,
            ScreenshotClient(run_dir / "screenshots").take,
            our_alliance=our_alliance,
            abilities=abilities,
        )
    if args.decider == "commander":
        if args.scenario:
            print("--decider commander does not use --scenario", file=sys.stderr)
            raise SystemExit(2)
        folder = Path(args.commander_dir) if args.commander_dir else default_commander_dir()
        decider = WingLoops(
            folder,
            run_dir,
            our_alliance=our_alliance,
            max_decision_age_s=args.max_decision_age_s,
            silence_s=args.silence_s,
            hand_back_s=args.silence_s * 2,
            logger=log,
            validator=OrderValidator(abilities=abilities),
            abilities=abilities,
            full_report_every=args.full_report_every,
            must_attack=must_attack,
            timeout_winner=timeout_winner,
            our_side=our_side,
            time_cap_s=DEFAULT_TIME_CAP_S if time_cap_s is None else time_cap_s,
        )
        decider.prepare()
        log.info("commander folder: %s", folder)
        return decider
    if args.decider == "vanilla":
        return VanillaDecider()
    return ScriptedDecider(our_alliance=our_alliance)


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
        # The battle file names our side. There is no separate flag to keep in step.
        battle = _load_battle(args.battle, log)
        our_alliance = _our_alliance(battle, args.battle, log)
        must_attack = _must_attack(battle, log)
        timeout_winner = None if battle is None else battle.timeout_winner
        our_side = None if battle is None else battle.our_side
        # The probe orders every ability, including ones the table will later refuse.
        abilities = None
        lua_log = None
        table, types = _load_ability_table(battle, args.battle, our_alliance, log)
        if args.decider in ("commander", "scenario"):
            abilities = AbilityBook(table, types)
        if args.decider == "commander":
            lua_log = LogTail(game_dir / "twllm_bridge_log.txt")
            lua_log.skip_existing()
        square_units = SquareUnitsPublisher(
            SquareUnitsFileRepository(game_dir / "twllm_square_units.txt"),
            table,
            types,
            log,
        )
        # Drop a leftover list first, then write before the first order.
        square_units.start()
        decider = _make_decider(
            args,
            run_dir,
            log,
            abilities,
            our_alliance,
            must_attack,
            timeout_winner,
            our_side,
            args.max_minutes * 60.0,
        )
        service = BridgeService(
            StateFileRepository(game_dir / "twllm_state.txt"),
            OrderService(OrdersFileRepository(game_dir / "twllm_orders.txt")),
            decider,
            log,
            snapshots=SnapshotRepository(run_dir / "snapshots"),
            metrics_file=MetricsRepository(run_dir / "metrics.json"),
            our_alliance=our_alliance,
            display=args.display,
            abilities=abilities,
            lua_log=lua_log,
            square_units=square_units,
        )
        log.info(
            "bridge started: decider=%s scenario=%s display=%s battle=%s game_dir=%s",
            args.decider,
            args.scenario or "-",
            args.display,
            args.battle,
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
