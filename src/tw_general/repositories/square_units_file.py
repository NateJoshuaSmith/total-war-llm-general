"""The square-units file Lua reads so the reflex never asks a unit that cannot form square."""

import os
import time
from pathlib import Path

_ATTEMPTS = 10
_RETRY_WAIT_S = 0.05


class SquareUnitsFileRepository:
    """Writes ``twllm_square_units.txt`` in the game root, atomically."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def write(self, line: str) -> None:
        """Write one ``square=...`` line. ``line`` is the full text, without a newline."""
        payload = (line.rstrip("\r\n") + "\n").encode("ascii")
        temporary = Path(str(self._path) + ".tmp")
        temporary.write_bytes(payload)
        for attempt in range(1, _ATTEMPTS + 1):
            try:
                os.replace(temporary, self._path)
                return
            except PermissionError:
                if attempt == _ATTEMPTS:
                    raise
                time.sleep(_RETRY_WAIT_S)

    def remove(self) -> None:
        """Delete the file and any leftover ``.tmp``. A missing file is fine."""
        temporary = Path(str(self._path) + ".tmp")
        for path in (self._path, temporary):
            for attempt in range(1, _ATTEMPTS + 1):
                try:
                    path.unlink()
                    break
                except FileNotFoundError:
                    break
                except PermissionError:
                    if attempt == _ATTEMPTS:
                        raise
                    time.sleep(_RETRY_WAIT_S)
