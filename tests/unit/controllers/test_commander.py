import json
from pathlib import Path

import pytest

from tw_general.controllers import commander


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    with pytest.raises(SystemExit) as caught:
        commander.main(argv)
    code = caught.value.code
    assert isinstance(code, int)
    return code, capsys.readouterr().out


def test_wait_command_prints_the_request(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "commander"
    folder.mkdir()
    payload = {
        "request_id": 3,
        "battle_over": False,
        "report": "tick 3\n",
        "plan": "",
        "last_result": None,
    }
    (folder / "request.json").write_text(json.dumps(payload), encoding="utf-8")
    code, text = _run(
        ["wait", "--commander-dir", str(folder), "--timeout", "0"],
        capsys,
    )
    assert code == 0
    assert "request_id: 3" in text
    assert "plan: (none)" in text
    assert (folder / "last_seen").read_text(encoding="utf-8") == "3\n"


def test_send_file_uses_the_request_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "commander"
    folder.mkdir()
    decision = tmp_path / "decision.json"
    decision.write_text(json.dumps({"plan": "hold", "orders": []}), encoding="utf-8")
    code, text = _run(
        [
            "send",
            "--commander-dir",
            str(folder),
            "--request",
            "6",
            "--file",
            str(decision),
        ],
        capsys,
    )
    assert code == 0
    assert text == "sent: 0 orders for request 6\n"
    saved = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
    assert saved["request_id"] == 6


def test_send_refuses_camera_from_the_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "commander"
    folder.mkdir()
    raw = json.dumps({"request_id": 1, "plan": "look", "orders": [{"action": "camera", "unit": 1}]})
    code, text = _run(["send", "--commander-dir", str(folder), raw], capsys)
    assert code == 2
    assert "camera is for tests only" in text
    assert not (folder / "decision.json").exists()


def test_send_wants_json_or_a_file_not_both(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, text = _run(["send", "--commander-dir", str(tmp_path), "--file", "x", "{}"], capsys)
    assert code == 2
    assert "not both" in text

    code, text = _run(["send", "--commander-dir", str(tmp_path)], capsys)
    assert code == 2
    assert "--file" in text


def test_menu_playbook_and_status_commands(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, text = _run(["menu", "--commander-dir", str(tmp_path)], capsys)
    assert code == 0
    assert "\nmove\n" in text
    assert "\ncamera\n" not in text
    assert "camera" not in text

    code, text = _run(["playbook", "--commander-dir", str(tmp_path)], capsys)
    assert code == 0
    assert "+z is north" in text
    assert "30%" in text

    code, text = _run(["status", "--commander-dir", str(tmp_path)], capsys)
    assert code == 0
    assert "bridge not running?" in text
