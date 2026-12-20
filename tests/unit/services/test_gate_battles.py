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
    battle, sides = _built("test1")
    assert battle.opponent == "none"
    assert battle.our_side == 1
    assert battle.our_alliance == 2
    assert battle.timeout_winner == 1
    assert all(side.aggression is None for side in battle.sides)
    assert len(sides) == 2
    for name in ("test2", "test3", "test4"):
        battle, sides = _built(name)
        assert battle.name == name
        assert battle.opponent == "ai"
        # Claude commands the player. The clock is his, so the AI has to attack.
        assert battle.our_side == 0
        assert battle.our_alliance == 1
        assert battle.timeout_winner == 0
        assert all(side.aggression is None for side in battle.sides)
        assert len(sides) == 2
        assert sides[0] and sides[1]


def test_test1_units_stay_as_they_were() -> None:
    _, sides = _built("test1")
    assert sides[0] == _TEST1_FRENCH
    assert sides[1] == _TEST1_AUSTRIAN


def test_ai_attacks_is_test1_with_the_commander_on_the_french() -> None:
    attacks, attack_sides = _built("ai_attacks")
    assert attacks.opponent == "ai"
    assert attacks.our_side == 0
    assert attacks.timeout_winner == 0
    assert [side.aggression for side in attacks.sides] == [None, 1]
    assert attack_sides == [_TEST1_FRENCH, _TEST1_AUSTRIAN]


def test_test2_enemy_is_cavalry_heavy() -> None:
    _, sides = _built("test2")
    assert all(6 <= len(side) <= 7 for side in sides)
    assert _count(sides[0], "Cav_") == 0
    assert 2 <= _count(sides[1], "Cav_") <= 3


def test_test3_gives_the_enemy_the_guns() -> None:
    _, sides = _built("test3")
    assert all(6 <= len(side) <= 7 for side in sides)
    our_guns = _count(sides[0], "Art_")
    enemy_guns = _count(sides[1], "Art_")
    assert enemy_guns > our_guns
    assert our_guns == 0


def test_test4_is_a_full_army_with_a_normal_mix() -> None:
    _, sides = _built("test4")
    assert [len(side) for side in sides] == [20, 20]
    for side in sides:
        assert _count(side, "Inf_Line_") >= 1
        assert _count(side, "Art_") >= 1
    assert _count(sides[1], "Cav_") >= 2
    assert _count(sides[1], "Inf_Line_French_Revolutionary_Infantry") >= 1
    assert _count(sides[0], "Inf_Light_") >= 1
    # The catalogue has no Austrian cavalry regiment. The general is our horse.
    assert sides[0][0] == "Gen_Johann_Beaulieu"


def test_test6_is_evenly_matched() -> None:
    battle, sides = _built("test6")
    assert battle.name == "test6"
    assert battle.opponent == "ai"
    assert battle.our_side == 0
    assert battle.our_alliance == 1
    assert battle.timeout_winner == 0
    assert [len(side) for side in sides] == [6, 6]
    assert sides[0] == [
        "Gen_Johann_Beaulieu",
        "Inf_Line_Austrian_German_Fusiliers",
        "Inf_Line_Austrian_German_Fusiliers",
        "Inf_Gren_Austrian_German_Grenadiers",
        "Inf_Line_Austrian_German_Fusiliers",
        "Inf_Line_Austrian_German_Fusiliers",
    ]
    assert sides[1] == [
        "Gen_Early_Napoleon",
        "Inf_Line_French_Fusiliers",
        "Inf_Line_French_Fusiliers",
        "Inf_Gren_French_Grenadiers",
        "Inf_Line_French_Fusiliers",
        "Inf_Line_French_Fusiliers",
    ]
    ours, theirs = battle.sides
    assert [unit.experience for unit in ours.units] == [unit.experience for unit in theirs.units]
    assert ours.units[0].general is not None
    assert theirs.units[0].general is not None
    assert ours.units[0].general.experience == theirs.units[0].general.experience
    assert [(unit.x, unit.z) for unit in ours.units] == [
        (0, 450),
        (-160, 360),
        (-80, 360),
        (0, 360),
        (80, 360),
        (160, 360),
    ]
    assert [(unit.x, unit.z) for unit in theirs.units] == [
        (0, -450),
        (-160, -360),
        (-80, -360),
        (0, -360),
        (80, -360),
        (160, -360),
    ]


_EVEN_GUNS_OURS = [
    "Gen_Johann_Beaulieu",
    "Inf_Line_Austrian_German_Fusiliers",
    "Inf_Line_Austrian_German_Fusiliers",
    "Inf_Gren_Austrian_German_Grenadiers",
    "Inf_Line_Austrian_German_Fusiliers",
    "Inf_Line_Austrian_German_Fusiliers",
    "Art_Foot_Austrian_12_lber",
    "Cav_Heavy_Austrian_Dragoons",
]
_EVEN_GUNS_THEIRS = [
    "Gen_Early_Napoleon",
    "Inf_Line_French_Fusiliers",
    "Inf_Line_French_Fusiliers",
    "Inf_Gren_French_Grenadiers",
    "Inf_Line_French_Fusiliers",
    "Inf_Line_French_Fusiliers",
    "Art_Foot_French_12_lber",
    "Cav_Heavy_French_Dragoons",
]
_EVEN_GUNS_OURS_POS = [
    (0, 450),
    (-160, 360),
    (-80, 360),
    (0, 360),
    (80, 360),
    (160, 360),
    (0, 440),
    (200, 420),
]
_EVEN_GUNS_THEIRS_POS = [
    (0, -450),
    (-160, -360),
    (-80, -360),
    (0, -360),
    (80, -360),
    (160, -360),
    (0, -440),
    (-200, -420),
]


def _assert_even_guns(name: str, timeout_winner: int) -> None:
    battle, sides = _built(name)
    assert battle.name == name
    assert battle.opponent == "ai"
    assert battle.our_side == 0
    assert battle.our_alliance == 1
    assert battle.timeout_winner == timeout_winner
    assert [len(side) for side in sides] == [8, 8]
    assert sides[0] == _EVEN_GUNS_OURS
    assert sides[1] == _EVEN_GUNS_THEIRS
    ours, theirs = battle.sides
    assert [unit.experience for unit in ours.units] == [unit.experience for unit in theirs.units]
    assert [unit.experience for unit in ours.units] == [1, 0, 0, 1, 0, 0, 0, 1]
    assert ours.units[0].general is not None
    assert theirs.units[0].general is not None
    assert ours.units[0].general.experience == theirs.units[0].general.experience
    assert [(unit.x, unit.z) for unit in ours.units] == _EVEN_GUNS_OURS_POS
    assert [(unit.x, unit.z) for unit in theirs.units] == _EVEN_GUNS_THEIRS_POS


def test_test7_is_evenly_matched_and_we_defend() -> None:
    _assert_even_guns("test7", 0)


def test_test8_is_evenly_matched_and_we_attack() -> None:
    _assert_even_guns("test8", 1)


def test_french_probe_has_the_french_types_the_gate_battles_use() -> None:
    probe, sides = _built("french_probe")
    assert probe.our_side == 0
    assert probe.our_alliance == 1
    # The AI still wins by waiting, so it holds while the probe orders abilities.
    assert probe.timeout_winner == 1
    used: set[str] = set()
    for name in ("test2", "test3", "test4"):
        _, gate_sides = _built(name)
        used.update(unit_type for unit_type in gate_sides[1] if "Austrian" not in unit_type)
    assert used
    assert used <= set(sides[0])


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
