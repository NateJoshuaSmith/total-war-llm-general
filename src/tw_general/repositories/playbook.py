from pathlib import Path


class PlaybookRepository:
    """The tactics page a live session reads before it gives orders."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def text(self) -> str:
        return self._path.read_text(encoding="utf-8")


def packaged_playbook() -> Path:
    return Path(__file__).resolve().parents[1] / "prompts" / "playbook.md"


def packaged_wing_playbook() -> Path:
    return Path(__file__).resolve().parents[1] / "prompts" / "wing_playbook.md"
