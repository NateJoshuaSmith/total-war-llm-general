import json
import os
from pathlib import Path

from tw_general.models.decision import BridgeMetrics
from tw_general.models.scenario import Scenario, ScenarioProgress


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


class ScenarioRepository:
    """Scenario files in eval/scenarios/, and the progress file the bridge writes."""

    def __init__(self, folder: Path) -> None:
        self._folder = Path(folder)

    def path(self, name: str) -> Path:
        return self._folder / f"{name}.json"

    def read(self, name: str) -> Scenario:
        return Scenario.model_validate_json(self.path(name).read_text(encoding="utf-8"))


class ProgressRepository:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def write(self, progress: ScenarioProgress) -> None:
        temporary = Path(str(self._path) + ".tmp")
        temporary.write_text(progress.model_dump_json(indent=2), encoding="utf-8")
        os.replace(temporary, self._path)

    def read(self) -> ScenarioProgress | None:
        try:
            return ScenarioProgress.model_validate_json(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
