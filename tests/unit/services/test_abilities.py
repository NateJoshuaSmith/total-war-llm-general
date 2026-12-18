import pytest

from tw_general.services.abilities import unit_has_ability

_LINE_INFANTRY = (
    "Inf_Line_French_Fusiliers",
    "Inf_Line_French_Revolutionary_Infantry",
    "Inf_Line_Austrian_German_Fusiliers",
)
_ARTILLERY = (
    "Art_Horse_French_6_lber",
    "Art_Foot_Austrian_12_lber",
)


@pytest.mark.parametrize("unit_type", _LINE_INFANTRY)
def test_line_infantry_can_form_square(unit_type: str) -> None:
    assert unit_has_ability(unit_type, "square_formation") is True
    assert unit_has_ability(unit_type, "unlimber") is False


@pytest.mark.parametrize("unit_type", _ARTILLERY)
def test_artillery_cannot_form_square(unit_type: str) -> None:
    assert unit_has_ability(unit_type, "square_formation") is False
    assert unit_has_ability(unit_type, "unlimber") is True


def test_unknown_unit_type_has_no_ability() -> None:
    assert unit_has_ability("Inf_Line_Not_A_Unit", "square_formation") is False
