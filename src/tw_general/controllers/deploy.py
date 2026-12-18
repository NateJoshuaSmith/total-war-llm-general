import argparse
import sys
from pathlib import Path

from tw_general.controllers.game_dir import resolve_game_dir
from tw_general.repositories.battle_files import (
    BattleOutputRepository,
    BattleRepository,
    UnitCatalogueRepository,
)
from tw_general.repositories.game_files import BackupRepository
from tw_general.services.battle_service import BattleService

_REPO_ROOT = Path(__file__).resolve().parents[3]
_BATTLES_DIR = _REPO_ROOT / "eval" / "battles"
_CATALOGUE_PATH = Path(__file__).resolve().parents[1] / "data" / "napoleon_units.json"
_SCRIPT_SOURCE = _REPO_ROOT / "game" / "napoleon" / "lodi_battle.battle_script"


def deploy_battle(battle_name: str, game_dir: Path) -> list[Path]:
    """Write the battle XML and our Lua script into the game, backing up what they replace.

    Our test battles are loose files under data/twllm_battles/, so no .pack is built.
    """
    battle = BattleRepository().read(_BATTLES_DIR / f"{battle_name}.json")
    if battle.name != battle_name:
        raise ValueError(f"battle name {battle.name!r} does not match {battle_name!r}")
    output_dir = game_dir / "data" / "twllm_battles" / battle.name
    backups = BackupRepository(game_dir)
    for target in (output_dir / f"{battle.name}.xml", output_dir / f"{battle.name}.battle_script"):
        saved = backups.backup_once(target)
        if saved is not None:
            print(f"Backed up {target} -> {saved}")
    service = BattleService(UnitCatalogueRepository(_CATALOGUE_PATH), BattleOutputRepository())
    xml_path, script_path = service.write(battle, _SCRIPT_SOURCE, output_dir)
    return [xml_path, script_path]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Copy a test battle and our Lua into the game.")
    parser.add_argument("--battle", default="test1")
    parser.add_argument("--game-dir", default=None)
    args = parser.parse_args(argv)
    game_dir = resolve_game_dir(args.game_dir)
    if not game_dir.is_dir():
        print(f"Game directory does not exist: {game_dir}", file=sys.stderr)
        raise SystemExit(2)
    for path in deploy_battle(args.battle, game_dir):
        print(f"Wrote {path}")


if __name__ == "__main__":
    main()
