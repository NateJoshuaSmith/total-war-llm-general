from pathlib import Path

from tw_general.services.battle_over import battle_over, beaten_alliances
from tw_general.services.battle_result import (
    decision_stats,
    end_phase,
    men_by_side,
    silence_fallbacks,
    winner,
)
from tw_general.services.state_parser import parse_state

FIXTURE = Path(__file__).parents[2] / "fixtures" / "state_v1_test1_tick21_gate.txt"


def _rout_alliance(text: str, alliance: int) -> str:
    """Mark every unit of one alliance as routing (field 10 = 1)."""
    lines = []
    for line in text.splitlines():
        if line.startswith(f"u={alliance},"):
            fields = line.split(",")
            fields[9] = "1"
            line = ",".join(fields)
        lines.append(line)
    return "\n".join(lines) + "\n"


def test_the_real_gate_state_is_not_over() -> None:
    state = parse_state(FIXTURE.read_text(encoding="utf-8"))
    assert not battle_over(state)
    assert winner(state, our_alliance=2) == "none"


def test_enemy_all_routing_means_we_won() -> None:
    state = parse_state(_rout_alliance(FIXTURE.read_text(encoding="utf-8"), 1))
    assert battle_over(state)
    assert beaten_alliances(state) == {1}
    assert winner(state, our_alliance=2) == "ours"


def test_us_all_routing_means_they_won() -> None:
    state = parse_state(_rout_alliance(FIXTURE.read_text(encoding="utf-8"), 2))
    assert winner(state, our_alliance=2) == "theirs"


def test_both_sides_beaten_is_no_winner() -> None:
    text = _rout_alliance(_rout_alliance(FIXTURE.read_text(encoding="utf-8"), 1), 2)
    assert winner(parse_state(text), our_alliance=2) == "none"


def test_men_by_side_counts_both_sides() -> None:
    state = parse_state(FIXTURE.read_text(encoding="utf-8"))
    men = men_by_side(state, our_alliance=2)
    assert men["theirs"] == 588
    assert men["ours"] > 0


def test_decision_stats_counts_decisions_and_seconds() -> None:
    records = [
        {"kind": "request", "id": 1},
        {"kind": "decision", "id": 1, "seconds": 12.0},
        {"kind": "decision", "id": 2, "seconds": 4.0},
        {"kind": "decision", "id": 3, "seconds": None},
        {"kind": "decision", "id": 4, "seconds": 30.5},
    ]
    assert decision_stats(records) == (4, 12.0, 30.5)


def test_decision_stats_with_no_decisions() -> None:
    assert decision_stats([{"kind": "request", "id": 1}]) == (0, None, None)


def test_silence_fallbacks_are_counted_from_the_bridge_log() -> None:
    lines = [
        "2026-12-18 00:00:00.000 INFO general silent: 3 units handed to the game AI",
        "2026-12-18 00:00:03.000 INFO state read: tick=4",
        "2026-12-18 00:02:00.000 INFO general silent: 1 units handed to the game AI",
    ]
    assert silence_fallbacks(lines) == 2


def test_end_phase_lines() -> None:
    assert end_phase("2026-12-18 00:00:00 phase: VictoryCountdown") == "VictoryCountdown"
    assert end_phase("2026-12-18 00:00:00 phase: Complete") == "Complete"
    assert end_phase("2026-12-18 00:00:00 phase: Deployed") is None
