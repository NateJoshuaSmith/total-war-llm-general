import json
import os
from pathlib import Path

from tw_general.models.decision import BridgeMetrics


class SnapshotRepository:
    """Saves every state file the bridge reads, so battles can be replayed in tests."""

    def __init__(self, folder: Path) -> None:
        self._folder = Path(folder)

    def save(self, tick: int, text: str) -> Path:
        self._folder.mkdir(parents=True, exist_ok=True)
        path = self._folder / f"state_tick{tick:05d}.txt"
        path.write_bytes(text.encode("ascii"))
        return path


class MetricsRepository:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def write(self, metrics: BridgeMetrics) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(str(self._path) + ".tmp")
        temporary.write_text(json.dumps(metrics.model_dump(), indent=2), encoding="utf-8")
        os.replace(temporary, self._path)

    def read(self) -> BridgeMetrics | None:
        try:
            return BridgeMetrics.model_validate_json(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
