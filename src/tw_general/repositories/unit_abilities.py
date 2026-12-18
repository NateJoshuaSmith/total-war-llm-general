"""The ability table: which special abilities each unit type was shown to have."""

import json
from pathlib import Path
from typing import get_args

from tw_general.models.order import AbilityName

# Menu order. The report and the table both use this, not the order in the file.
MENU_ABILITIES: tuple[str, ...] = get_args(AbilityName)
_ABILITY_NAMES = frozenset(MENU_ABILITIES)


def packaged_unit_abilities() -> Path:
    return Path(__file__).resolve().parents[1] / "data" / "unit_abilities.json"


class UnitAbilitiesRepository:
    """Read unit_abilities.json. An empty object means nothing has been probed yet.

    A key that starts with ``_`` is a note, not a unit type.
    """

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def read(self) -> dict[str, tuple[str, ...]]:
        raw = json.loads(self._path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("unit abilities file must be an object")
        table: dict[str, tuple[str, ...]] = {}
        for key, value in raw.items():
            if isinstance(key, str) and key.startswith("_"):
                continue
            if not isinstance(key, str) or not key:
                raise ValueError("unit type keys must be text")
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise ValueError(f"{key}: abilities must be a list of names")
            unknown = [item for item in value if item not in _ABILITY_NAMES]
            if unknown:
                raise ValueError(f"{key}: unknown ability {unknown[0]}")
            present = set(value)
            table[key] = tuple(name for name in MENU_ABILITIES if name in present)
        return table
