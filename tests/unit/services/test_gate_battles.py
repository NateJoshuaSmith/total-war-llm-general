import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from pydantic import ValidationError

from tw_general.models.battle import Battle
from tw_general.repositories.battle_files import BattleRepository, UnitCatalogueRepository
from tw_general.services.battle_service import build_battle_xml

_REPO = Path(__file__).resolve().parents[3]
_BATTLES = _REPO / "eval" / "battles"
_CATALOGUE = UnitCatalogueRepository(
    _REPO / "src" / "tw_general" / "data" / "napoleon_units.json"
).read()

# test1's units, the same list as on main.
_TEST1_FRENCH = [
    "Gen_Early_Napoleon",
    "Cav_Heavy_French_Dragoons",
    "Inf_Gren_French_Grenadiers",
    "Inf_Line_French_Fusiliers",
    "Inf_Line_French_Revolutionary_Infantry",
    "Art_Horse_French_6_lber",
]
_TEST1_AUSTRIAN = [
    "Gen_Johann_Beaulieu",
    "Art_Foot_Austrian_12_lber",
    "Inf_Line_Austrian_German_Fusiliers",
    "Inf_Light_Austrian_Grenzers",
    "Inf_Line_Austrian_German_Fusiliers",
    "Inf_Gren_Austrian_German_Grenadiers",
    "Inf_Militia_Austrian_Landwehr",
]


def _built(name: str) -> tuple[Battle, list[list[str]]]:
    battle = BattleRepository().read(_BATTLES / f"{name}.json")
    xml = build_battle_xml(battle, _CATALOGUE)
    sides = []
    for alliance in ET.fromstring(xml).findall("alliance"):
        types = [element.attrib["type"] for element in alliance.findall("./army/unit/unit_type")]
        sides.append(types)
    return battle, sides


def _count(types: list[str], prefix: str) -> int:
    return sum(1 for name in types if name.startswith(prefix))


def test_gate_battles_parse_and_build() -> None:
    for name in ("test1", "test2", "test3", "test4"):
        battle, sides = _built(name)
        assert battle.name == name
        # test1 matches main. The other three still ask for position logging only.
        assert battle.opponent == ("none" if name == "test1" else "ai")
        # Not a probe setting: our side is the AI, holds, and wins when time runs out.
        assert battle.ai_alliances == [1]
        assert battle.timeout_winner == 1
        assert all(side.aggression is None for side in battle.sides)
        assert len(sides) == 2
        assert sides[0] and sides[1]


def test_test1_units_stay_as_they_were() -> None:
    _, sides = _built("test1")
    assert sides[0] == _TEST1_FRENCH
    assert sides[1] == _TEST1_AUSTRIAN


def test_probe_battles_are_test1_with_an_ai_setting() -> None:
    both, both_sides = _built("probe_ai_both")
    assert both.opponent == "ai"
    assert both.ai_alliances == [0, 1]
    assert both.timeout_winner == 1
    assert [side.aggression for side in both.sides] == [1, 1]
    assert both_sides == [_TEST1_FRENCH, _TEST1_AUSTRIAN]

    french, french_sides = _built("probe_ai_french")
    assert french.opponent == "ai"
    assert french.ai_alliances == [0]
    assert french.timeout_winner == 1
    assert [side.aggression for side in french.sides] == [1, None]
    assert french_sides == [_TEST1_FRENCH, _TEST1_AUSTRIAN]

    attacks, attack_sides = _built("probe_ai_attacks")
    assert attacks.opponent == "none"
    assert attacks.ai_alliances == [1]
    assert attacks.timeout_winner == 0
    assert [side.aggression for side in attacks.sides] == [None, 1]
    assert attack_sides == [_TEST1_FRENCH, _TEST1_AUSTRIAN]


def test_test2_is_small_and_cavalry_heavy() -> None:
    _, sides = _built("test2")
    assert all(6 <= len(side) <= 7 for side in sides)
    assert 2 <= _count(sides[0], "Cav_") <= 3


def test_test3_gives_the_enemy_the_guns() -> None:
    _, sides = _built("test3")
    assert all(6 <= len(side) <= 7 for side in sides)
    french_guns = _count(sides[0], "Art_")
    our_guns = _count(sides[1], "Art_")
    assert french_guns > our_guns
    assert our_guns == 0


def test_test4_is_a_full_army_with_a_normal_mix() -> None:
    _, sides = _built("test4")
    assert [len(side) for side in sides] == [20, 20]
    for side in sides:
        assert _count(side, "Inf_Line_") >= 1
        assert _count(side, "Art_") >= 1
    assert _count(sides[0], "Cav_") >= 2
    assert _count(sides[0], "Inf_Line_French_Revolutionary_Infantry") >= 1
    assert _count(sides[1], "Inf_Light_") >= 1
    # The catalogue has no Austrian cavalry regiment. The general is that side's horse.
    assert sides[1][0] == "Gen_Johann_Beaulieu"


def test_opponent_must_be_none_or_ai() -> None:
    payload = {
        "name": "tiny",
        "opponent": "both",
        "map": "BattleTerrain/presets/nap_mp_grassy_flatlands/",
        "climate": "lc_eu_central_humid",
        "sides": [
            {
                "faction": "ita_french_republic",
                "zone": {"x": 0, "z": 0, "width": 10, "height": 10},
                "facing": 0,
                "units": [{"type": "Gen_Early_Napoleon", "x": 0, "z": 1, "experience": 0}],
            },
            {
                "faction": "ita_austrian_alliance",
                "zone": {"x": 0, "z": -10, "width": 10, "height": 10},
                "facing": 0,
                "units": [{"type": "Gen_Johann_Beaulieu", "x": 0, "z": -1, "experience": 0}],
            },
        ],
    }
    with pytest.raises(ValidationError):
        Battle.model_validate(payload)
