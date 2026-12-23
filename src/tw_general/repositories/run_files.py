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


class RunLogs:
    """Read-only view of a run folder's logs: decisions.jsonl and bridge_log.txt."""

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = Path(run_dir)

    def decision_records(self) -> list[dict[str, object]]:
        path = self._run_dir / "decisions.jsonl"
        if not path.is_file():
            return []
        records: list[dict[str, object]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict):
                records.append(record)
        return records

    def decision_text(self) -> str:
        """Raw decisions.jsonl text. Missing or unreadable files are empty."""
        path = self._run_dir / "decisions.jsonl"
        if not path.is_file():
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def append_overlay_focus(self, line: str) -> None:
        path = self._run_dir / "overlay_focus.txt"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def overlay_stop_requested(self) -> bool:
        return (self._run_dir / "overlay_stop").is_file()

    def request_overlay_stop(self) -> None:
        self._run_dir.mkdir(parents=True, exist_ok=True)
        (self._run_dir / "overlay_stop").write_text("stop\n", encoding="ascii")

    def bridge_lines(self) -> list[str]:
        path = self._run_dir / "bridge_log.txt"
        if not path.is_file():
            return []
        return path.read_text(encoding="utf-8", errors="replace").splitlines()


_FULL_BATTLES_COLUMNS = [
    "Date",
    "Battle",
    "Decider",
    "Result",
    "Winner",
    "Minutes",
    "Men ours (start -> end)",
    "Men theirs (start -> end)",
    "Decisions",
    "Decision s p50 / max",
    "Report chars p50 / max",
    "Orders sent",
    "Rejected",
    "Silence fallbacks",
    "Bridge errors",
    "Wings",
]
_FULL_BATTLES_HEADER = (
    "\n## Full battles\n\n"
    "One row per `test_run --full-battle`, added by the run itself. "
    "Report chars is how long that decision's request was. "
    "Decision s is how long the general took.\n\n"
    + "| "
    + " | ".join(_FULL_BATTLES_COLUMNS)
    + " |\n"
    + "|"
    + " --- |" * len(_FULL_BATTLES_COLUMNS)
    + "\n"
)


class FullBattleTable:
    """The full-battle table at the end of eval/metrics.md."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def append(self, cells: list[str]) -> None:
        text = self._path.read_text(encoding="utf-8") if self._path.is_file() else "# Metrics\n"
        if "## Full battles" not in text:
            text = text.rstrip("\n") + "\n" + _FULL_BATTLES_HEADER
        row = "| " + " | ".join(cell.replace("|", "/") for cell in cells) + " |\n"
        self._path.write_text(text.rstrip("\n") + "\n" + row, encoding="utf-8")
