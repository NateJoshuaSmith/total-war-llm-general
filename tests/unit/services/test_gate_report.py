from tw_general.controllers.gate_report import main
from tw_general.services.gate_report import format_gate_report, parse_full_battle_rows

_TABLE = """
# Metrics

## Full battles

One row per full battle.

| Date | Battle | Decider | Result | Winner | Minutes |
| --- | --- | --- | --- | --- | --- |
| 2026-12-18 | test1 | scripted | PASS | none | 25.0 |
| 2026-12-18 | test1 | commander | PASS | ours | 8.4 |
| 2026-12-18 | test1 | commander | PASS | theirs | 10.0 |
| 2026-12-18 | test1 | commander | PASS | none | 25.0 |
| 2026-12-18 | test1 | commander | FAIL (crash) | - | 5.1 |
| 2026-12-18 | test1 | vanilla | PASS | ours | 12.0 |
| 2026-12-18 | test1 | vanilla | PASS | none | 25.0 |
| 2026-12-18 | test2 | vanilla | PASS | theirs | 9.0 |
| 2026-12-18 | extra | commander | PASS | ours | 4.0 |
"""


def test_rows_come_from_the_full_battle_table() -> None:
    rows = parse_full_battle_rows(_TABLE)
    assert rows[0]["Decider"] == "scripted"
    assert rows[1]["Winner"] == "ours"
    assert len(rows) == 9


def test_gate_report_counts_wins_losses_and_draws() -> None:
    text = format_gate_report(_TABLE, ["test1", "test2", "test3"])
    lines = text.splitlines()
    assert lines[0].startswith("Wins-losses-draws")
    assert "neither side 2x the other" in lines[0]
    by_battle = {line.split()[0]: line for line in lines[2:]}
    # test1 vanilla is one win and one draw. Commander is one of each. The crash is left out.
    assert by_battle["test1"].split()[1:] == ["1-0-1", "1-1-1"]
    assert by_battle["test2"].split()[1:] == ["0-1-0", "0-0-0"]
    assert by_battle["test3"].split()[1:] == ["0-0-0", "0-0-0"]
    assert by_battle["extra"].split()[1:] == ["0-0-0", "1-0-0"]


def test_only_the_attacking_battles_are_gate_rows(tmp_path, capsys) -> None:
    metrics = tmp_path / "metrics.md"
    metrics.write_text("", encoding="utf-8")
    battles = tmp_path / "battles"
    battles.mkdir()
    for name in ("test1", "test2", "ai_attacks", "probe_ai_both"):
        (battles / f"{name}.json").write_text("{}", encoding="utf-8")
    main(["--metrics", str(metrics), "--battles-dir", str(battles)])
    out = capsys.readouterr().out
    assert "test2" in out
    assert "ai_attacks" in out
    assert "test1" not in out
    assert "probe_ai_both" not in out


def test_gate_report_command_reads_a_file(tmp_path, capsys) -> None:
    metrics = tmp_path / "metrics.md"
    metrics.write_text(_TABLE, encoding="utf-8")
    battles = tmp_path / "battles"
    battles.mkdir()
    (battles / "test1.json").write_text("{}", encoding="utf-8")
    main(["--metrics", str(metrics), "--battles-dir", str(battles)])
    out = capsys.readouterr().out
    assert "test1" in out
    assert "1-0-1" in out
