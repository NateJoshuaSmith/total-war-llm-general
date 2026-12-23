from pathlib import Path

from tw_general.services.overlay_display import WAITING, describe_order, format_decisions

_FIXTURE = (
    Path(__file__).resolve().parents[2] / "fixtures" / "commander_gate_run" / "decisions.jsonl"
)


def test_fixture_latest_decision_becomes_plan_and_order_lines() -> None:
    view = format_decisions(_FIXTURE.read_text(encoding="utf-8"))
    assert view.waiting is False
    assert view.plan == "Last fresh regiment forms square against their cavalry; rally everyone"
    assert view.orders == (
        "Unit 4: square formation",
        "Unit 3: rally",
        "Unit 5: rally",
        "Unit 6: rally",
        "Unit 7: rally",
    )
    assert view.rejected == ()
    assert view.seconds == 9.034
    assert "Decision took 9.034 s" in view.lines()


def test_fixture_rejected_order_is_shown_with_its_reason() -> None:
    lines = _FIXTURE.read_text(encoding="utf-8").splitlines()
    cut = next(i for i, line in enumerate(lines) if '"id": 155' in line and '"decision"' in line)
    view = format_decisions("\n".join(lines[: cut + 1]) + "\n")
    assert (
        view.plan == "Cavalry charge on our right: form square; rallied regiment returns as reserve"
    )
    assert view.orders == (
        "Unit 3: rally",
        "Unit 3: rally",
        "Unit 6: move to (45, 318), walking",
        "Unit 3: rally",
        "Unit 3: move to (-60, 250), walking",
    )
    assert view.rejected == (
        "Rejected: Unit 7: square formation (unit 7: routing (only release, camera, or rally))",
    )


def test_empty_file_waits_for_the_general() -> None:
    view = format_decisions("")
    assert view.waiting is True
    assert view.lines() == (WAITING,)


def test_half_written_last_line_keeps_the_last_complete_decision() -> None:
    text = _FIXTURE.read_text(encoding="utf-8") + '{"kind": "decision", "id": 999, "plan": "cut'
    view = format_decisions(text)
    assert view.waiting is False
    assert view.plan == "Last fresh regiment forms square against their cavalry; rally everyone"


def test_half_written_only_line_waits() -> None:
    view = format_decisions('{"kind": "decision", "plan": "Hold')
    assert view.waiting is True
    assert view.lines() == (WAITING,)


def test_empty_later_decision_keeps_the_last_five_orders() -> None:
    text = "\n".join(
        [
            '{"kind": "decision", "plan": "Advance", "accepted": ['
            '{"action": "move", "unit": 3, "x": -120.0, "z": -20.0, "run": true},'
            '{"action": "move", "unit": 4, "x": 0.0, "z": -20.0, "run": true},'
            '{"action": "move", "unit": 5, "x": 120.0, "z": -20.0, "run": true}'
            '], "rejected": [], "seconds": 6}',
            '{"kind": "decision", "plan": "Hold", "accepted": ['
            '{"action": "halt", "unit": 3},'
            '{"action": "halt", "unit": 4}'
            '], "rejected": [], "seconds": 5}',
            '{"kind": "decision", "plan": "Wait", "accepted": [], "rejected": [], "seconds": 4}',
        ]
    )
    view = format_decisions(text)
    assert view.plan == "Wait"
    assert view.orders == (
        "Unit 3: move to (-120, -20), running",
        "Unit 4: move to (0, -20), running",
        "Unit 5: move to (120, -20), running",
        "Unit 3: halt",
        "Unit 4: halt",
    )


def test_plain_english_orders() -> None:
    assert describe_order({"action": "move", "unit": 3, "x": -120.0, "z": -20.0, "run": True}) == (
        "Unit 3: move to (-120, -20), running"
    )
    assert describe_order({"action": "attack", "unit": 5, "target": 12, "run": True}) == (
        "Unit 5: attack unit 12"
    )
