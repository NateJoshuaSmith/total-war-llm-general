from pathlib import Path

from tw_general.repositories.square_units_file import SquareUnitsFileRepository


def test_writes_one_square_line(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_square_units.txt"
    SquareUnitsFileRepository(destination).write("square=3,5,6")
    assert destination.read_bytes() == b"square=3,5,6\n"
    assert not Path(str(destination) + ".tmp").exists()


def test_writes_an_empty_list(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_square_units.txt"
    SquareUnitsFileRepository(destination).write("square=")
    assert destination.read_text(encoding="ascii") == "square=\n"
