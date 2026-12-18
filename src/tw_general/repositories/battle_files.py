import json
from pathlib import Path

from pydantic import TypeAdapter

from tw_general.models.battle import Battle
from tw_general.models.unit_type import UnitType

_CATALOGUE = TypeAdapter(dict[str, UnitType])


class BattleRepository:
    def read(self, path: Path) -> Battle:
        return Battle.model_validate_json(Path(path).read_text(encoding="utf-8"))


class UnitCatalogueRepository:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def read(self) -> dict[str, UnitType]:
        raw = json.loads(self._path.read_text(encoding="utf-8"))
        return _CATALOGUE.validate_python(raw)


class BattleOutputRepository:
    def write(
        self,
        folder: Path,
        name: str,
        xml_text: str,
        script_source: Path,
        opponent: str,
        our_alliance: int,
    ) -> tuple[Path, Path]:
        if opponent not in {"none", "ai"}:
            raise ValueError(f"opponent must be none or ai, not {opponent!r}")
        if our_alliance not in {1, 2}:
            raise ValueError(f"our alliance must be 1 or 2, not {our_alliance!r}")
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        xml_path = folder / f"{name}.xml"
        script_path = folder / f"{name}.battle_script"
        xml_path.write_text(xml_text, encoding="utf-8", newline="\n")
        # The shared script reads these globals. Deploy writes them; the source does not.
        # our_alliance is the Lua index (1 or 2). The battle file's our_side is one less.
        header = (f'TWLLM_OUR_ALLIANCE = {our_alliance}\nTWLLM_OPPONENT = "{opponent}"\n').encode(
            "ascii"
        )
        script_path.write_bytes(header + Path(script_source).read_bytes())
        return xml_path, script_path
