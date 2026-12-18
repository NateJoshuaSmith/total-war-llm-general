import shutil
from pathlib import Path


class BackupRepository:
    """Copies a game file aside the first time we are about to overwrite it.

    Backups go to <game>/twllm_backups/<same relative path>. A file that already
    has a backup is left alone, so the backup always holds the original.
    """

    def __init__(self, game_dir: Path, backup_dir: Path | None = None) -> None:
        self._game_dir = Path(game_dir)
        self._backup_dir = Path(backup_dir) if backup_dir else self._game_dir / "twllm_backups"

    def backup_once(self, path: Path) -> Path | None:
        path = Path(path)
        if not path.is_file():
            return None
        target = self._backup_dir / path.relative_to(self._game_dir)
        if target.exists():
            return None
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        return target


class LogTail:
    """Reads lines added to a text file since the last call (the Lua log)."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._offset = 0
        self._partial = b""

    def skip_existing(self) -> None:
        try:
            self._offset = self._path.stat().st_size
        except OSError:
            self._offset = 0

    def read_new(self) -> list[str]:
        try:
            with self._path.open("rb") as handle:
                handle.seek(0, 2)
                size = handle.tell()
                if size < self._offset:  # file was replaced or truncated
                    self._offset = 0
                handle.seek(self._offset)
                data = handle.read()
                self._offset = handle.tell()
        except OSError:
            return []
        data = self._partial + data
        lines = data.split(b"\n")
        self._partial = lines.pop()
        return [line.decode("latin-1").rstrip("\r") for line in lines]
