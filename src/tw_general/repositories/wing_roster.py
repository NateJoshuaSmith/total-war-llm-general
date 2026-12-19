import json
import os
import time
from pathlib import Path

from tw_general.models.wing import WingRoster

_ATTEMPTS = 10
_RETRY_WAIT_S = 0.05


class WingRosterRepository:
    """Load and save ``roster.json``. A missing file is an empty roster."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def load(self) -> WingRoster:
        if not self._path.is_file():
            return WingRoster()
        return WingRoster.model_validate_json(self._path.read_text(encoding="utf-8"))

    def save(self, roster: WingRoster) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(str(self._path) + ".tmp")
        text = json.dumps(roster.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"
        temporary.write_text(text, encoding="utf-8")
        _replace(temporary, self._path)


def _replace(temporary: Path, path: Path) -> None:
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt == _ATTEMPTS:
                raise
            time.sleep(_RETRY_WAIT_S)
