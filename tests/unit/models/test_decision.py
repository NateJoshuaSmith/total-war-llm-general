import math

import pytest
from pydantic import ValidationError

from tw_general.models.decision import (
    AbilityIntent,
    Decision,
    GroupMoveIntent,
    LineIntent,
    MoveIntent,
)


def test_move_intent_with_angle_and_width() -> None:
    intent = MoveIntent(unit=3, x=0.0, z=-200.0, angle=0.0, width=80.0)
    assert intent.angle == 0.0
    assert intent.width == 80.0
    assert intent.run is True


def test_move_intent_without_facing_leaves_both_unset() -> None:
    intent = MoveIntent(unit=1, x=1.0, z=2.0)
    assert intent.angle is None
    assert intent.width is None


@pytest.mark.parametrize("extra", [{"angle": 90.0}, {"width": 40.0}])
def test_move_intent_rejects_angle_or_width_alone(extra: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        MoveIntent(unit=1, x=0.0, z=0.0, **extra)


@pytest.mark.parametrize("width", [0.0, -1.0])
def test_move_intent_rejects_width_that_is_not_positive(width: float) -> None:
    with pytest.raises(ValidationError):
        MoveIntent(unit=1, x=0.0, z=0.0, angle=0.0, width=width)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_move_intent_rejects_non_finite_facing(bad: float) -> None:
    with pytest.raises(ValidationError):
        MoveIntent(unit=1, x=0.0, z=0.0, angle=bad, width=80.0)
    with pytest.raises(ValidationError):
        MoveIntent(unit=1, x=0.0, z=0.0, angle=0.0, width=bad)


def test_group_move_intent_round_trip() -> None:
    decision = Decision.model_validate(
        {
            "orders": [
                {
                    "action": "group_move",
                    "units": [3, 5, 6, 7],
                    "x": 0,
                    "z": -210,
                    "angle": 0,
                    "width": 280,
                    "run": False,
                }
            ]
        }
    )
    assert decision.orders == [
        GroupMoveIntent(units=[3, 5, 6, 7], x=0, z=-210, angle=0, width=280, run=False)
    ]


@pytest.mark.parametrize("units", [[3], [3, 4, 5, 6, 7, 8, 9, 10, 11], [3, 3]])
def test_group_move_intent_rejects_bad_unit_lists(units: list[int]) -> None:
    with pytest.raises(ValidationError):
        GroupMoveIntent(units=units, x=0, z=0, angle=0, width=80)


def test_line_intent_defaults() -> None:
    intent = LineIntent(z=200)
    assert intent.x_center == 0
    assert intent.spacing == 82
    decision = Decision.model_validate({"orders": [{"action": "line", "z": 200}]})
    assert decision.orders == [LineIntent(z=200)]


def test_ability_intent_round_trip() -> None:
    decision = Decision.model_validate(
        {"orders": [{"action": "ability", "unit": 3, "name": "square_formation"}]}
    )
    assert decision.orders == [AbilityIntent(unit=3, name="square_formation")]


@pytest.mark.parametrize("name", ["inspire_unit", "square formation", "wedge", ""])
def test_ability_intent_rejects_unknown_names(name: str) -> None:
    with pytest.raises(ValidationError):
        AbilityIntent(unit=3, name=name)  # type: ignore[arg-type]
