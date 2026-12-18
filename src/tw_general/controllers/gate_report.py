import argparse
from pathlib import Path

from tw_general.services.gate_report import format_gate_report

_REPO_ROOT = Path(__file__).resolve().parents[3]

# Claude's record against the attacking AI. test1 stays in the folder for scenarios.
_GATE_BATTLES = frozenset({"ai_attacks", "test2", "test3", "test4"})


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Print wins, losses and draws for the gate battles."
    )
    parser.add_argument(
        "--metrics",
        default=str(_REPO_ROOT / "eval" / "metrics.md"),
        help="The metrics file whose Full battles table is counted.",
    )
    parser.add_argument(
        "--battles-dir",
        default=str(_REPO_ROOT / "eval" / "battles"),
        help="Folder of battle JSON files. test2, test3, test4 and ai_attacks each get a row.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    metrics = Path(args.metrics)
    text = metrics.read_text(encoding="utf-8") if metrics.is_file() else ""
    folder = Path(args.battles_dir)
    names = []
    if folder.is_dir():
        names = sorted(path.stem for path in folder.glob("*.json") if path.stem in _GATE_BATTLES)
    print(format_gate_report(text, names))


if __name__ == "__main__":
    main()
