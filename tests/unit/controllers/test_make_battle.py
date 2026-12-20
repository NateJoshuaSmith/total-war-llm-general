import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tw_general.controllers.make_battle import main

_REPO = Path(__file__).resolve().parents[3]
_SCRIPT = _REPO / "game" / "napoleon" / "lodi_battle.battle_script"
_FIXTURE = _REPO / "tests" / "fixtures" / "battles" / "test1.xml"


def _signature(element: ET.Element) -> tuple[object, ...]:
    text = (element.text or "").strip()
    attributes = tuple(element.attrib.items())
    children = tuple(_signature(child) for child in element)
    return (element.tag, attributes, text, children)


def test_writes_xml_and_a_script_that_names_the_opponent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["--battle", "test1", "--game-dir", str(tmp_path)])
    folder = tmp_path / "data" / "twllm_battles" / "test1"
    xml_path = folder / "test1.xml"
    script_path = folder / "test1.battle_script"
    assert script_path.read_bytes() == (
        b'TWLLM_OUR_ALLIANCE = 2\nTWLLM_OPPONENT = "none"\n' + _SCRIPT.read_bytes()
    )
    written = xml_path.read_text(encoding="utf-8")
    expected = _FIXTURE.read_text(encoding="utf-8")
    assert _signature(ET.fromstring(written)) == _signature(ET.fromstring(expected))
    message = capsys.readouterr().out
    assert str(xml_path) in message
    assert str(script_path) in message


def _alliances(path: Path) -> list[ET.Element]:
    return ET.fromstring(path.read_text(encoding="utf-8")).findall("alliance")


def _aggression(alliance: ET.Element) -> str:
    hints = alliance.find("./army/campaign_ai_battle_hints")
    assert hints is not None
    return hints.attrib["aggression"]


def _timeout_winner(path: Path) -> str:
    element = ET.fromstring(path.read_text(encoding="utf-8")).find(
        "./battle_description/timeout_winning_alliance_index"
    )
    assert element is not None
    assert element.text is not None
    return element.text.strip()


def test_ai_attacks_has_the_commander_play_the_french(tmp_path: Path) -> None:
    main(["--battle", "ai_attacks", "--game-dir", str(tmp_path)])
    folder = tmp_path / "data" / "twllm_battles" / "ai_attacks"
    alliances = _alliances(folder / "ai_attacks.xml")
    # The tag stays on alliance 1, the same as the file that works. The JSON cannot move it.
    assert [alliance.find("non_playable") is not None for alliance in alliances] == [False, True]
    assert [_aggression(alliance) for alliance in alliances] == ["1", "1"]
    assert _timeout_winner(folder / "ai_attacks.xml") == "0"
    script = (folder / "ai_attacks.battle_script").read_bytes()
    assert script.startswith(b'TWLLM_OUR_ALLIANCE = 1\nTWLLM_OPPONENT = "ai"\n')


def test_mismatched_name_exits_1_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    battles = tmp_path / "battles"
    battles.mkdir()
    payload = json.loads((_REPO / "eval" / "battles" / "test1.json").read_text(encoding="utf-8"))
    payload["name"] = "other"
    (battles / "test1.json").write_text(json.dumps(payload), encoding="utf-8")
    game = tmp_path / "game"
    game.mkdir()
    monkeypatch.setattr("tw_general.controllers.make_battle._BATTLES_DIR", battles)

    with pytest.raises(SystemExit) as caught:
        main(["--battle", "test1", "--game-dir", str(game)])

    assert caught.value.code == 1
    message = capsys.readouterr().err
    assert "other" in message
    assert "test1" in message
    assert list(game.iterdir()) == []


def test_missing_game_dir_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = tmp_path / "no-such-game"
    with pytest.raises(SystemExit) as caught:
        main(["--battle", "test1", "--game-dir", str(missing)])
    assert caught.value.code == 2
    assert "does not exist" in capsys.readouterr().err
    assert not (tmp_path / "data").exists()


def test_missing_battle_file_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--battle", "no-such-battle", "--game-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert "no-such-battle.json" in capsys.readouterr().err
    assert not (tmp_path / "data").exists()
