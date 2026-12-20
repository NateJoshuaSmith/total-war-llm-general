"""Win, loss and draw counts for the Phase 4 gate, from the full-battle table."""

from collections.abc import Mapping, Sequence

# Winner cells that count. Anything else (a crash, a dash) is left out.
_OUTCOME = {"ours": 0, "theirs": 1, "none": 2}
_DECIDERS = ("vanilla", "commander")


def parse_full_battle_rows(text: str) -> list[dict[str, str]]:
    """Rows of the Full battles table. Cells are keyed by the header."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "## Full battles"), None)
    if start is None:
        return []
    header: list[str] | None = None
    rows: list[dict[str, str]] = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if cells and all(set(cell) <= set("-: ") and cell != "" for cell in cells):
            continue
        rows.append(dict(zip(header, cells, strict=False)))
    return rows


def gate_counts(
    rows: Sequence[Mapping[str, str]],
    battles: Sequence[str],
) -> dict[str, dict[str, list[int]]]:
    """For each battle, vanilla and commander as [wins, losses, draws].

    A win is Winner ``ours``, a loss is ``theirs``, a draw is ``none``
    (the time limit with neither side 2x the other).
    Battles with no counted rows stay at zero. A battle that only appears in the
    table is listed after the names we were given.
    """
    names = list(battles)
    counts = {name: {decider: [0, 0, 0] for decider in _DECIDERS} for name in names}
    for row in rows:
        battle = row.get("Battle", "")
        decider = row.get("Decider", "")
        slot = _OUTCOME.get(row.get("Winner", ""))
        if not battle or decider not in _DECIDERS or slot is None:
            continue
        if battle not in counts:
            names.append(battle)
            counts[battle] = {decider_name: [0, 0, 0] for decider_name in _DECIDERS}
        counts[battle][decider][slot] += 1
    return {name: counts[name] for name in names}


def format_gate_report(text: str, battles: Sequence[str]) -> str:
    """The table a person reads. One line per battle, wins-losses-draws."""
    counts = gate_counts(parse_full_battle_rows(text), battles)
    lines = [
        "Wins-losses-draws. A draw is the time limit with neither side 2x the other. "
        "A crash is not counted.",
        f"{'Battle':<8} {'vanilla':<16} commander",
    ]
    for battle, sides in counts.items():
        vanilla = _wld(sides["vanilla"])
        commander = _wld(sides["commander"])
        lines.append(f"{battle:<8} {vanilla:<16} {commander}")
    return "\n".join(lines)


def _wld(triple: list[int]) -> str:
    return f"{triple[0]}-{triple[1]}-{triple[2]}"
