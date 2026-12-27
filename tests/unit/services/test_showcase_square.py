import xml.etree.ElementTree as ET
from pathlib import Path

from tw_general.controllers.deploy import deploy_battle
from tw_general.models.battle import BattleUnit, DeploymentZone
from tw_general.repositories.battle_files import BattleRepository, UnitCatalogueRepository
from tw_general.services.battle_service import build_battle_xml

_REPO = Path(__file__).resolve().parents[3]
_BATTLE = _REPO / "eval" / "battles" / "showcase_square.json"
_CATALOGUE = UnitCatalogueRepository(
    _REPO / "src" / "tw_general" / "data" / "napoleon_units.json"
).read()


def _inside(unit: BattleUnit, zone: DeploymentZone) -> bool:
    return abs(unit.x - zone.x) <= zone.width / 2 and abs(unit.z - zone.z) <= zone.height / 2


def test_showcase_square_is_two_line_infantry_against_one_cavalry() -> None:
    battle = BattleRepository().read(_BATTLE)
    root = ET.fromstring(build_battle_xml(battle, _CATALOGUE))
    assert len(root.findall("alliance")) == 2
    assert battle.name == "showcase_square"
    assert battle.our_side == 0
    assert battle.timeout_winner == 0
    ours, theirs = battle.sides
    assert ours.units[0].general is not None
    assert theirs.units[0].general is not None
    assert [unit.type for unit in ours.units[1:]] == ["Inf_Line_Austrian_German_Fusiliers"] * 2
    assert [unit.type for unit in theirs.units[1:]] == ["Cav_Heavy_French_Dragoons"]
    gap = min(unit.z for unit in ours.units[1:]) - theirs.units[1].z
    assert 200 <= gap <= 300
    assert ours.units[0].z > max(unit.z for unit in ours.units[1:])
    assert theirs.units[0].z < theirs.units[1].z
    for side in battle.sides:
        for unit in side.units:
            assert _inside(unit, side.zone)


def test_showcase_square_deploys(tmp_path: Path) -> None:
    xml_path, script_path = deploy_battle("showcase_square", tmp_path)
    assert xml_path.name == "showcase_square.xml"
    assert script_path.name == "showcase_square.battle_script"
    root = ET.fromstring(xml_path.read_text(encoding="utf-8"))
    timeout = root.find("./battle_description/timeout_winning_alliance_index")
    assert timeout is not None and timeout.text is not None
    assert timeout.text.strip() == "0"
