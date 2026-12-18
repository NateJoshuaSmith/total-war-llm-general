import json
import os
import shutil
import time
from pathlib import Path

_ATTEMPTS = 10
_RETRY_WAIT_S = 0.05

REQUEST_FILE = "request.json"
DECISION_FILE = "decision.json"
RESULT_FILE = "result.json"
DECISION_LOG = "decisions.jsonl"


class CommanderFiles:
    """request.json, decision.json and result.json for one live session."""

    def __init__(self, folder: Path) -> None:
        self._folder = Path(folder)

    def prepare(self) -> None:
        """Empty the folder. The bridge does this when it starts."""
        folder = self._folder
        if (folder / "pyproject.toml").is_file() or (folder / ".git").exists():
            raise RuntimeError(f"refusing to empty {folder}")
        folder.mkdir(parents=True, exist_ok=True)
        for child in list(folder.iterdir()):
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()

    def write_json(self, name: str, payload: object) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        path = self._folder / name
        temporary = Path(str(path) + ".tmp")
        temporary.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        _replace(temporary, path)

    def read_decision(self) -> str | None:
        path = self._folder / DECISION_FILE
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8")

    def move_decision(self, target: Path) -> None:
        """Keep decision.json by moving it. A missing file is left missing."""
        source = self._folder / DECISION_FILE
        if not source.is_file():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        _replace(source, target)


class DecisionLog:
    """runs/<run>/decisions.jsonl and the kept decision files."""

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = Path(run_dir)

    def append(self, record: dict[str, object]) -> None:
        self._run_dir.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with (self._run_dir / DECISION_LOG).open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()

    def archive_path(self, request_id: int | None) -> Path:
        folder = self._run_dir / "decisions"
        stem = "unreadable" if request_id is None else str(request_id)
        path = folder / f"{stem}.json"
        suffix = 2
        while path.exists():
            path = folder / f"{stem}-{suffix}.json"
            suffix += 1
        return path


def _replace(temporary: Path, path: Path) -> None:
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt == _ATTEMPTS:
                raise
            time.sleep(_RETRY_WAIT_S)
