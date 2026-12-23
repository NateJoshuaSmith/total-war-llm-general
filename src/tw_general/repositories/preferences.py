import os
import time
from pathlib import Path

_ATTEMPTS = 10
_RETRY_WAIT_S = 0.05


class PreferencesRepository:
    """Napoleon's preferences.script.txt: UTF-16 LE with a BOM."""

    def __init__(self, scripts_dir: Path) -> None:
        self._path = Path(scripts_dir) / "preferences.script.txt"
        self._backup = Path(str(self._path) + ".twllm-backup")

    @property
    def path(self) -> Path:
        return self._path

    def read_bytes(self) -> bytes | None:
        if not self._path.is_file():
            return None
        return self._path.read_bytes()

    def write_bytes(self, data: bytes) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(str(self._path) + ".tmp")
        temporary.write_bytes(data)
        for attempt in range(1, _ATTEMPTS + 1):
            try:
                os.replace(temporary, self._path)
                return
            except PermissionError:
                if attempt == _ATTEMPTS:
                    raise
                time.sleep(_RETRY_WAIT_S)

    def backup_once(self, original: bytes) -> None:
        if self._backup.exists():
            return
        self._backup.write_bytes(original)
