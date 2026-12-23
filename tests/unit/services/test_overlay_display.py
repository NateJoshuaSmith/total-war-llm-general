from pathlib import Path

from tw_general.services.overlay_display import (
    HEADER,
    ORDERS_HEADING,
    SIGNATURE,
    STUDYING,
    SUBTITLE,
    SURVEYING,
    describe_order,
    format_decisions,
)

_FIXTURE = (
    Path(__file__).resolve().parents[2] / "fixtures" / "commander_gate_run" / "decisions.jsonl"
)
_PLAN = "Last fresh regiment forms square against their cavalry; rally everyone"


def test_fixture_latest_decision_becomes_quoted_plan_and_order_lines() -> None:
    view = format_decisions(_FIXTURE.read_text(encoding="utf-8"))
    assert view.surveying is False
    assert view.header == HEADER
    assert view.subtitle == SUBTITLE
    assert view.plan == f"\u201c{_PLAN}\u201d"
    assert view.signature == SIGNATURE
    assert view.orders_heading == ORDERS_HEADING
    assert view.orders == (
        "Unit 4: square formation",
        "Unit 3: rally",
        "Unit 5: rally",
        "Unit 6: rally",
        "Unit 7: rally",
    )
    assert view.rejected == ()
    assert view.status == "Decided in 9 s"
    assert view.studying == STUDYING
    assert SIGNATURE in view.lines()
    assert STUDYING in view.lines()


def test_fixture_rejected_order_is_shown_with_its_reason() -> None:
    lines = _FIXTURE.read_text(encoding="utf-8").splitlines()
    cut = next(i for i, line in enumerate(lines) if '"id": 155' in line and '"decision"' in line)
    view = format_decisions("\n".join(lines[: cut + 1]) + "\n")
    assert view.plan == (
        "\u201cCavalry charge on our right: form square; rallied regiment returns as reserve\u201d"
    )
    assert view.orders == (
        "Unit 3: rally",
        "Unit 3: rally",
        "Unit 6: move to (45, 318), walking",
        "Unit 3: rally",
        "Unit 3: move to (-60, 250), walking",
    )
    assert view.rejected == (
        "Refused by the staff: Unit 7: square formation - "
        "unit 7: routing (only release, camera, or rally)",
    )
    assert view.status == "Decided in 9 s"
    assert view.studying == STUDYING


def test_empty_file_surveys_the_battlefield() -> None:
    view = format_decisions("")
    assert view.surveying is True
    assert view.header == HEADER
    assert view.status == SURVEYING
    assert view.studying == ""
    assert view.lines() == (HEADER, SUBTITLE, SURVEYING)


def test_request_only_file_surveys_the_battlefield() -> None:
    view = format_decisions('{"kind": "request", "id": 1, "tick": 1}\n')
    assert view.surveying is True
    assert view.status == SURVEYING
    assert view.studying == ""
    assert view.plan == ""


def test_half_written_last_line_keeps_the_last_complete_decision() -> None:
    text = _FIXTURE.read_text(encoding="utf-8") + '{"kind": "decision", "id": 999, "plan": "cut'
    view = format_decisions(text)
    assert view.surveying is False
    assert view.plan == f"\u201c{_PLAN}\u201d"
    assert view.status == "Decided in 9 s"
    assert view.studying == STUDYING


def test_half_written_only_line_surveys() -> None:
    view = format_decisions('{"kind": "decision", "plan": "Hold')
    assert view.surveying is True
    assert view.status == SURVEYING
    assert view.studying == ""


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
    assert view.plan == "\u201cWait\u201d"
    assert view.signature == SIGNATURE
    assert view.orders_heading == ORDERS_HEADING
    assert view.orders == (
        "Unit 3: move to (-120, -20), running",
        "Unit 4: move to (0, -20), running",
        "Unit 5: move to (120, -20), running",
        "Unit 3: halt",
        "Unit 4: halt",
    )
    assert view.status == "Decided in 4 s"
    assert view.studying == ""


def test_one_newer_request_keeps_decided_without_studying() -> None:
    text = "\n".join(
        [
            '{"kind": "request", "id": 1, "tick": 1}',
            '{"kind": "decision", "id": 1, "plan": "Hold the ridge", "accepted": [], '
            '"rejected": [], "seconds": 6.033}',
            '{"kind": "request", "id": 2, "tick": 2}',
        ]
    )
    view = format_decisions(text)
    assert view.plan == "\u201cHold the ridge\u201d"
    assert view.status == "Decided in 6 s"
    assert view.studying == ""


def test_request_two_ids_ahead_adds_studying_under_decided() -> None:
    text = "\n".join(
        [
            '{"kind": "request", "id": 1, "tick": 1}',
            '{"kind": "decision", "id": 1, "plan": "Hold the ridge", "accepted": [], '
            '"rejected": [], "seconds": 6.033}',
            '{"kind": "request", "id": 2, "tick": 2}',
            '{"kind": "request", "id": 3, "tick": 3}',
        ]
    )
    view = format_decisions(text)
    assert view.status == "Decided in 6 s"
    assert view.studying == STUDYING
    assert view.lines()[-2:] == ("Decided in 6 s", STUDYING)


def test_real_request_pattern_shows_studying_only_when_two_ids_ahead() -> None:
    lines = [
        '{"kind": "request", "id": 1, "tick": 1}',
        '{"kind": "decision", "id": 1, "plan": "Hold", "accepted": [], '
        '"rejected": [], "seconds": 6}',
        '{"kind": "request", "id": 2, "tick": 2}',
        '{"kind": "request", "id": 3, "tick": 3}',
        '{"kind": "request", "id": 4, "tick": 4}',
        '{"kind": "request", "id": 5, "tick": 5}',
        '{"kind": "request", "id": 6, "tick": 6}',
        '{"kind": "request", "id": 7, "tick": 7}',
        '{"kind": "decision", "id": 7, "plan": "Advance", "accepted": [], '
        '"rejected": [], "seconds": 5}',
        '{"kind": "request", "id": 8, "tick": 8}',
    ]
    after_first = format_decisions("\n".join(lines[:2]) + "\n")
    assert after_first.status == "Decided in 6 s"
    assert after_first.studying == ""

    after_request_2 = format_decisions("\n".join(lines[:3]) + "\n")
    assert after_request_2.status == "Decided in 6 s"
    assert after_request_2.studying == ""

    after_request_3 = format_decisions("\n".join(lines[:4]) + "\n")
    assert after_request_3.status == "Decided in 6 s"
    assert after_request_3.studying == STUDYING

    after_request_6 = format_decisions("\n".join(lines[:7]) + "\n")
    assert after_request_6.status == "Decided in 6 s"
    assert after_request_6.studying == STUDYING

    after_second = format_decisions("\n".join(lines[:9]) + "\n")
    assert after_second.status == "Decided in 5 s"
    assert after_second.studying == ""

    after_request_8 = format_decisions("\n".join(lines) + "\n")
    assert after_request_8.status == "Decided in 5 s"
    assert after_request_8.studying == ""


def test_decision_without_a_newer_request_rounds_seconds() -> None:
    text = (
        '{"kind": "request", "id": 1}\n'
        '{"kind": "decision", "id": 1, "plan": "Hold", "accepted": [], '
        '"rejected": [], "seconds": 6.033}\n'
    )
    view = format_decisions(text)
    assert view.status == "Decided in 6 s"
    assert view.studying == ""


def test_long_refusal_reason_is_cut_at_about_90_characters() -> None:
    reason = "guns must stay 80-100 m behind the line " + ("and keep clear of the ridge " * 4)
    assert len(reason) > 90
    text = (
        '{"kind": "decision", "plan": "Hold", "accepted": [], "rejected": [{'
        '"order": {"action": "move", "unit": 2, "x": 26, "z": 285, "run": false}, '
        f'"reason": "{reason}"'
        '}], "seconds": 5}'
    )
    view = format_decisions(text)
    assert len(view.rejected) == 1
    line = view.rejected[0]
    assert line.startswith("Refused by the staff: Unit 2: move to (26, 285), walking - ")
    shown_reason = line.split(" - ", 1)[1]
    assert shown_reason == reason[:90].rstrip() + "…"
    assert len(shown_reason) <= 91


def test_plain_english_orders() -> None:
    assert describe_order({"action": "move", "unit": 3, "x": -120.0, "z": -20.0, "run": True}) == (
        "Unit 3: move to (-120, -20), running"
    )
    assert describe_order({"action": "attack", "unit": 5, "target": 12, "run": True}) == (
        "Unit 5: attack unit 12"
    )
