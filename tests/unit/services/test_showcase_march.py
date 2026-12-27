import xml.etree.ElementTree as ET
from pathlib import Path

from tw_general.controllers.deploy import deploy_battle
from tw_general.models.battle import BattleSide, BattleUnit, DeploymentZone
from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.repositories.battle_files import BattleRepository, UnitCatalogueRepository
from tw_general.services.battle_service import build_battle_xml
from tw_general.services.situation import situation_line

_REPO = Path(__file__).resolve().parents[3]
_BATTLE = _REPO / "eval" / "battles" / "showcase_march.json"
_CATALOGUE = UnitCatalogueRepository(
    _REPO / "src" / "tw_general" / "data" / "napoleon_units.json"
).read()
_LINE = "Inf_Line_"


def _inside(unit: BattleUnit, zone: DeploymentZone) -> bool:
    half_w = zone.width / 2
    half_h = zone.height / 2
    return abs(unit.x - zone.x) <= half_w and abs(unit.z - zone.z) <= half_h


def _line_units(side: BattleSide) -> list[BattleUnit]:
    return [unit for unit in side.units if unit.type.startswith(_LINE)]


def test_showcase_march_loads_and_builds() -> None:
    battle = BattleRepository().read(_BATTLE)
    xml = build_battle_xml(battle, _CATALOGUE)
    root = ET.fromstring(xml)
    sides = []
    for alliance in root.findall("alliance"):
        types = [element.attrib["type"] for element in alliance.findall("./army/unit/unit_type")]
        sides.append(types)
    assert battle.name == "showcase_march"
    assert battle.map == "BattleTerrain/presets/nap_mp_grassy_flatlands/"
    assert battle.climate == "lc_eu_central_humid"
    assert battle.opponent == "ai"
    assert battle.our_side == 0
    assert battle.our_alliance == 1
    assert battle.timeout_winner == 1
    assert [len(side) for side in sides] == [5, 5]
    ours, theirs = battle.sides
    assert ours.units[0].general is not None
    assert theirs.units[0].general is not None
    our_line = _line_units(ours)
    their_line = _line_units(theirs)
    assert len(our_line) == 4
    assert len(their_line) == 4
    assert {unit.type for unit in our_line} == {"Inf_Line_Austrian_German_Fusiliers"}
    assert {unit.type for unit in their_line} == {"Inf_Line_French_Fusiliers"}
    assert [unit.experience for unit in our_line] == [unit.experience for unit in their_line]
    assert all(not unit.type.startswith(("Cav_", "Art_")) for unit in ours.units[1:])
    assert all(not unit.type.startswith(("Cav_", "Art_")) for unit in theirs.units[1:])
    our_z = [unit.z for unit in our_line]
    assert max(our_z) - min(our_z) >= 10
    assert all(abs(unit.z - 350) <= 20 for unit in our_line)
    assert [unit.z for unit in their_line] == [100, 100, 100, 100]
    assert 230 <= sum(our_z) / len(our_z) - 100 <= 270
    their_x = [unit.x for unit in their_line]
    assert their_x == sorted(their_x)
    gaps = [their_x[i + 1] - their_x[i] for i in range(len(their_x) - 1)]
    assert max(gaps) - min(gaps) < 1e-6
    assert ours.units[0].z > max(our_z)
    assert theirs.units[0].z < min(unit.z for unit in their_line)
    for side in battle.sides:
        for unit in side.units:
            assert _inside(unit, side.zone)


def test_showcase_march_deploys(tmp_path: Path) -> None:
    written = deploy_battle("showcase_march", tmp_path)
    xml_path, script_path = written
    assert xml_path == tmp_path / "data" / "twllm_battles" / "showcase_march" / "showcase_march.xml"
    assert script_path.name == "showcase_march.battle_script"
    xml = xml_path.read_text(encoding="utf-8")
    root = ET.fromstring(xml)
    timeout = root.find("./battle_description/timeout_winning_alliance_index")
    assert timeout is not None
    assert timeout.text is not None
    assert timeout.text.strip() == "1"
    alliances = root.findall("alliance")
    assert len(alliances) == 2
    for alliance in alliances:
        generals = [unit.find("general") is not None for unit in alliance.findall("./army/unit")]
        assert generals[0] is True
        assert generals.count(True) == 1
    script = script_path.read_bytes()
    assert script.startswith(b'TWLLM_OUR_ALLIANCE = 1\nTWLLM_OPPONENT = "ai"\n')


def test_showcase_march_situation_says_waiting_does_not_win() -> None:
    battle = BattleRepository().read(_BATTLE)
    state = BattleState(
        tick=10,
        units=[
            Unit(
                alliance=1,
                army=1,
                index=1,
                x=0.0,
                z=0.0,
                men=640,
                initial_men=640,
                type=UnitType.inf,
            ),
            Unit(
                alliance=2,
                army=1,
                index=1,
                x=0.0,
                z=0.0,
                men=640,
                initial_men=640,
                type=UnitType.inf,
            ),
        ],
    )
    line = situation_line(
        state,
        battle.our_alliance,
        timeout_winner=battle.timeout_winner,
        our_side=battle.our_side,
    )
    assert "clock favours enemy" in line
    assert "waiting does not win" in line
