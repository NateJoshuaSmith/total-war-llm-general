import math

import pytest
from pydantic import ValidationError

from tw_general.models.battle import Battle


def _unit(**overrides: object) -> dict[str, object]:
    unit: dict[str, object] = {"type": "Gen_Early_Napoleon", "x": 0, "z": 450, "experience": 2}
    unit.update(overrides)
    return unit


def _side(**overrides: object) -> dict[str, object]:
    side: dict[str, object] = {
        "faction": "ita_french_republic",
        "zone": {"x": 0, "z": 400, "width": 800, "height": 200},
        "facing": 3.14,
        "units": [_unit()],
    }
    side.update(overrides)
    return side


def _battle(**overrides: object) -> dict[str, object]:
    battle: dict[str, object] = {
        "name": "test1",
        "map": "BattleTerrain/presets/nap_mp_grassy_flatlands/",
        "climate": "lc_eu_central_humid",
        "sides": [_side(), _side(faction="ita_austrian_alliance")],
    }
    battle.update(overrides)
    return battle


def test_timeout_winner_defaults_to_alliance_1() -> None:
    battle = Battle.model_validate(_battle())
    assert battle.timeout_winner == 1
    assert battle.our_side == 1
    assert battle.our_alliance == 2
    assert [side.aggression for side in battle.sides] == [None, None]


def test_our_side_0_is_lua_alliance_1() -> None:
    battle = Battle.model_validate(_battle(our_side=0))
    assert battle.our_alliance == 1


@pytest.mark.parametrize("side", [2, -1])
def test_rejects_an_our_side_that_is_not_an_alliance(side: int) -> None:
    with pytest.raises(ValidationError) as caught:
        Battle.model_validate(_battle(our_side=side))
    assert "our_side" in str(caught.value)


@pytest.mark.parametrize("winner", [2, -1])
def test_rejects_a_timeout_winner_that_is_not_an_alliance(winner: int) -> None:
    with pytest.raises(ValidationError) as caught:
        Battle.model_validate(_battle(timeout_winner=winner))
    assert "timeout_winner" in str(caught.value)


def test_rejects_ai_alliances() -> None:
    with pytest.raises(ValidationError) as caught:
        Battle.model_validate(_battle(ai_alliances=[0, 1]))
    assert "ai_alliances" in str(caught.value)


def test_rejects_an_aggression_other_than_0_or_1() -> None:
    with pytest.raises(ValidationError) as caught:
        Battle.model_validate(_battle(sides=[_side(aggression=2), _side()]))
    assert "aggression" in str(caught.value)


def test_rejects_a_name_that_leaves_the_battle_folder() -> None:
    with pytest.raises(ValidationError) as caught:
        Battle.model_validate(_battle(name="../../escape"))
    assert "letters, digits and _" in str(caught.value)


def test_rejects_a_missing_side() -> None:
    with pytest.raises(ValidationError) as caught:
        Battle.model_validate(_battle(sides=[_side()]))
    assert "exactly two sides" in str(caught.value)


@pytest.mark.parametrize("field", ["x", "z"])
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_rejects_a_non_finite_position(field: str, bad: float) -> None:
    sides = [_side(units=[_unit(**{field: bad})]), _side()]
    with pytest.raises(ValidationError) as caught:
        Battle.model_validate(_battle(sides=sides))
    assert "finite" in str(caught.value)


def test_rejects_a_side_with_no_units() -> None:
    with pytest.raises(ValidationError) as caught:
        Battle.model_validate(_battle(sides=[_side(units=[]), _side()]))
    assert "at least one unit" in str(caught.value)


@pytest.mark.parametrize("field", ["width", "height"])
@pytest.mark.parametrize("bad", [0, -10])
def test_rejects_a_non_positive_zone_size(field: str, bad: int) -> None:
    zone = {"x": 0, "z": 0, "width": 800, "height": 200, field: bad}
    with pytest.raises(ValidationError) as caught:
        Battle.model_validate(_battle(sides=[_side(zone=zone), _side()]))
    assert "greater than 0" in str(caught.value)
