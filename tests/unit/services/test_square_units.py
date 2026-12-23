from pathlib import Path

from tw_general.repositories.battle_files import BattleRepository
from tw_general.repositories.square_units_file import SquareUnitsFileRepository
from tw_general.repositories.unit_abilities import UnitAbilitiesRepository, packaged_unit_abilities
from tw_general.services.square_units import SquareUnitsPublisher, square_units_line
from tw_general.services.unit_abilities import types_for_alliance

_REPO = Path(__file__).resolve().parents[3]


class _File:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def write(self, line: str) -> None:
        self.lines.append(line)

    def remove(self) -> None:
        self.lines.clear()


def test_test5_lists_only_units_whose_type_has_square() -> None:
    battle = BattleRepository().read(_REPO / "eval" / "battles" / "test5.json")
    table = UnitAbilitiesRepository(packaged_unit_abilities()).read()
    types = types_for_alliance(battle, battle.our_alliance)
    assert square_units_line(table, types) == "square=3,5,6"
    assert types[4] == "Inf_Light_Austrian_Grenzers"
    assert types[7] == "Inf_Militia_Austrian_Landwehr"


def test_an_army_with_no_square_gives_square_equals() -> None:
    table = {"Inf_Light_Austrian_Grenzers": ("light_infantry_behaviour",)}
    types = {1: "Gen_Johann_Beaulieu", 2: "Inf_Light_Austrian_Grenzers"}
    assert square_units_line(table, types) == "square="
    assert square_units_line(table, {}) == "square="


def test_file_is_written_once_then_again_only_when_the_mapping_changes() -> None:
    destination = _File()
    table = {
        "Inf_Line_Austrian_German_Fusiliers": ("square_formation",),
        "Inf_Light_Austrian_Grenzers": ("light_infantry_behaviour",),
    }
    publisher = SquareUnitsPublisher(
        destination,
        table,
        {3: "Inf_Line_Austrian_German_Fusiliers", 4: "Inf_Light_Austrian_Grenzers"},
    )
    assert publisher.publish() is True
    assert publisher.publish() is False
    assert destination.lines == ["square=3"]
    publisher.set_mapping(
        {
            3: "Inf_Line_Austrian_German_Fusiliers",
            5: "Inf_Line_Austrian_German_Fusiliers",
        }
    )
    assert publisher.publish() is True
    assert publisher.publish() is False
    assert destination.lines == ["square=3", "square=3,5"]


def test_empty_table_writes_nothing_and_removes_an_old_file(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_square_units.txt"
    destination.write_text("square=1,2,3\n", encoding="ascii")
    publisher = SquareUnitsPublisher(
        SquareUnitsFileRepository(destination),
        {},
        {3: "Inf_Line_Austrian_German_Fusiliers"},
    )
    assert publisher.publish() is False
    assert not destination.exists()


def test_empty_mapping_writes_nothing_and_removes_an_old_file(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_square_units.txt"
    destination.write_text("square=1,2,3\n", encoding="ascii")
    publisher = SquareUnitsPublisher(
        SquareUnitsFileRepository(destination),
        {"Inf_Line_Austrian_German_Fusiliers": ("square_formation",)},
        {},
    )
    assert publisher.publish() is False
    assert not destination.exists()


def test_a_normal_mapping_still_writes_the_square_list(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_square_units.txt"
    table = {
        "Inf_Line_Austrian_German_Fusiliers": ("square_formation",),
        "Inf_Gren_Austrian_German_Grenadiers": ("square_formation",),
        "Inf_Light_Austrian_Grenzers": ("light_infantry_behaviour",),
    }
    publisher = SquareUnitsPublisher(
        SquareUnitsFileRepository(destination),
        table,
        {
            3: "Inf_Line_Austrian_German_Fusiliers",
            4: "Inf_Light_Austrian_Grenzers",
            5: "Inf_Line_Austrian_German_Fusiliers",
            6: "Inf_Gren_Austrian_German_Grenadiers",
            7: "Inf_Line_Austrian_German_Fusiliers",
        },
    )
    assert publisher.publish() is True
    assert destination.read_text(encoding="ascii") == "square=3,5,6,7\n"


def test_start_removes_an_old_file_before_writing(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_square_units.txt"
    destination.write_text("square=9\n", encoding="ascii")
    publisher = SquareUnitsPublisher(
        SquareUnitsFileRepository(destination),
        {"Inf_Line_Austrian_German_Fusiliers": ("square_formation",)},
        {3: "Inf_Line_Austrian_German_Fusiliers"},
    )
    assert publisher.start() is True
    assert destination.read_text(encoding="ascii") == "square=3\n"
