import json
from pathlib import Path

from tw_general.repositories.run_files import FullBattleTable, RunLogs


def test_run_logs_read_decisions_and_bridge_lines(tmp_path: Path) -> None:
    (tmp_path / "decisions.jsonl").write_text(
        json.dumps({"kind": "request", "id": 1})
        + "\nnot json\n"
        + json.dumps({"kind": "decision", "id": 1, "seconds": 3.5})
        + "\n",
        encoding="utf-8",
    )
    (tmp_path / "bridge_log.txt").write_text("a\nb\n", encoding="utf-8")
    logs = RunLogs(tmp_path)
    assert [r["kind"] for r in logs.decision_records()] == ["request", "decision"]
    assert logs.bridge_lines() == ["a", "b"]


def test_run_logs_with_no_files(tmp_path: Path) -> None:
    logs = RunLogs(tmp_path)
    assert logs.decision_records() == []
    assert logs.bridge_lines() == []
    assert logs.decision_text() == ""
    assert logs.overlay_stop_requested() is False


def test_run_logs_keep_half_written_decision_text(tmp_path: Path) -> None:
    raw = '{"kind": "decision", "plan": "Hold the ridge"}\n{"kind": "decision", "plan": "cut'
    (tmp_path / "decisions.jsonl").write_text(raw, encoding="utf-8")
    logs = RunLogs(tmp_path)
    assert logs.decision_text() == raw
    logs.append_overlay_focus("2026-12-22 18:00:00 Napoleon")
    assert (tmp_path / "overlay_focus.txt").read_text(encoding="utf-8") == (
        "2026-12-22 18:00:00 Napoleon\n"
    )
    logs.request_overlay_stop()
    assert logs.overlay_stop_requested() is True


def test_full_battle_table_adds_its_header_once(tmp_path: Path) -> None:
    path = tmp_path / "metrics.md"
    path.write_text("# Metrics\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n", encoding="utf-8")
    table = FullBattleTable(path)
    table.append(["2026-12-18", "test1", "scripted", "PASS", "ours"])
    table.append(["2026-12-18", "test1", "commander", "FAIL (x|y)", "none"])
    text = path.read_text(encoding="utf-8")
    assert text.count("## Full battles") == 1
    assert text.startswith("# Metrics\n\n| a | b |")
    assert text.endswith("| 2026-12-18 | test1 | commander | FAIL (x/y) | none |\n")
    assert "| 2026-12-18 | test1 | scripted | PASS | ours |\n" in text
