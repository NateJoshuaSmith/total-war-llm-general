import math

import pytest
from pydantic import ValidationError

from tw_general.models.order import (
    AbilityName,
    AbilityOrder,
    AttackOrder,
    CameraOrder,
    GroupMoveOrder,
    HaltOrder,
    MoveOrder,
    ReleaseOrder,
    ToggleAction,
    ToggleOrder,
)


def test_valid_order() -> None:
    order = MoveOrder(seq=1730400000000, unit=1, x=536.0, z=363.0, run=True)
    assert order.seq == 1730400000000
    assert order.unit == 1
    assert order.x == 536.0
    assert order.z == 363.0
    assert order.run is True
    with pytest.raises(ValidationError):
        order.seq = 2


def test_rejects_seq_zero() -> None:
    with pytest.raises(ValidationError):
        MoveOrder(seq=0, unit=1, x=0.0, z=0.0, run=True)


def test_rejects_unit_zero() -> None:
    with pytest.raises(ValidationError):
        MoveOrder(seq=1, unit=0, x=0.0, z=0.0, run=False)


def test_move_with_angle_and_width() -> None:
    order = MoveOrder(seq=1, unit=3, x=0.0, z=-200.0, run=True, angle=0.0, width=80.0)
    assert order.angle == 0.0
    assert order.width == 80.0
    turned = MoveOrder(seq=1, unit=3, x=0.0, z=-200.0, run=False, angle=-89.07, width=40.0)
    assert turned.angle == pytest.approx(-89.07)


def test_move_without_facing_leaves_both_unset() -> None:
    order = MoveOrder(seq=1, unit=1, x=1.0, z=2.0, run=True)
    assert order.angle is None
    assert order.width is None


@pytest.mark.parametrize(
    "extra",
    [
        {"angle": 0.0},
        {"width": 80.0},
    ],
)
def test_move_rejects_angle_or_width_alone(extra: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        MoveOrder(seq=1, unit=1, x=0.0, z=0.0, run=True, **extra)


@pytest.mark.parametrize("width", [0.0, -1.0])
def test_move_rejects_width_that_is_not_positive(width: float) -> None:
    with pytest.raises(ValidationError):
        MoveOrder(seq=1, unit=1, x=0.0, z=0.0, run=True, angle=0.0, width=width)


@pytest.mark.parametrize("field", ["angle", "width"])
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_move_rejects_non_finite_facing(field: str, bad: float) -> None:
    values: dict[str, object] = {
        "seq": 1,
        "unit": 1,
        "x": 0.0,
        "z": 0.0,
        "run": True,
        "angle": 0.0,
        "width": 80.0,
    }
    values[field] = bad
    with pytest.raises(ValidationError):
        MoveOrder(**values)


@pytest.mark.parametrize("field", ["x", "z"])
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_rejects_non_finite_coordinates(field: str, bad: float) -> None:
    values: dict[str, object] = {"seq": 1, "unit": 1, "x": 0.0, "z": 0.0, "run": True}
    values[field] = bad
    with pytest.raises(ValidationError):
        MoveOrder(**values)


def test_group_move_order() -> None:
    order = GroupMoveOrder(
        seq=1, units=(3, 5, 6, 7), x=0.0, z=-210.0, angle=0.0, width=280.0, run=False
    )
    assert order.units == (3, 5, 6, 7)
    assert order.run is False


@pytest.mark.parametrize("units", [(3,), (3, 4, 5, 6, 7, 8, 9, 10, 11)])
def test_group_move_rejects_one_or_nine_units(units: tuple[int, ...]) -> None:
    with pytest.raises(ValidationError):
        GroupMoveOrder(seq=1, units=units, x=0.0, z=0.0, angle=0.0, width=80.0, run=False)


def test_group_move_rejects_duplicate_units() -> None:
    with pytest.raises(ValidationError):
        GroupMoveOrder(seq=1, units=(3, 5, 3), x=0.0, z=0.0, angle=0.0, width=80.0, run=False)


def test_release_order() -> None:
    order = ReleaseOrder(seq=1793600000000, unit=1)
    assert order.seq == 1793600000000
    assert order.unit == 1
    with pytest.raises(ValidationError):
        order.unit = 2


def test_release_rejects_unit_zero() -> None:
    with pytest.raises(ValidationError):
        ReleaseOrder(seq=1, unit=0)


def test_halt_order() -> None:
    order = HaltOrder(seq=1793700000000, unit=1)
    assert order.seq == 1793700000000
    assert order.unit == 1
    with pytest.raises(ValidationError):
        order.unit = 2


def test_halt_rejects_unit_zero() -> None:
    with pytest.raises(ValidationError):
        HaltOrder(seq=1, unit=0)


def test_attack_order() -> None:
    order = AttackOrder(seq=1793800000000, unit=2, target=4, run=True)
    assert order.seq == 1793800000000
    assert order.unit == 2
    assert order.target == 4
    assert order.run is True
    with pytest.raises(ValidationError):
        order.target = 1


def test_attack_rejects_target_zero() -> None:
    with pytest.raises(ValidationError):
        AttackOrder(seq=1, unit=1, target=0, run=True)


def test_attack_rejects_fractional_target() -> None:
    with pytest.raises(ValidationError):
        AttackOrder(seq=1, unit=1, target=2.5, run=True)  # type: ignore[arg-type]


def test_attack_rejects_unit_zero() -> None:
    with pytest.raises(ValidationError):
        AttackOrder(seq=1, unit=0, target=1, run=False)


@pytest.mark.parametrize("action", ["fire_at_will", "skirmish", "melee"])
def test_toggle_order(action: ToggleAction) -> None:
    order = ToggleOrder(seq=1793900000000, unit=3, action=action, on=False)
    assert order.seq == 1793900000000
    assert order.unit == 3
    assert order.action == action
    assert order.on is False
    with pytest.raises(ValidationError):
        order.on = True


@pytest.mark.parametrize("action", ["move", "halt", "attack", "guard", "change_melee", ""])
def test_toggle_rejects_other_action_names(action: str) -> None:
    with pytest.raises(ValidationError):
        ToggleOrder(seq=1, unit=1, action=action, on=True)  # type: ignore[arg-type]


def test_toggle_rejects_unit_zero() -> None:
    with pytest.raises(ValidationError):
        ToggleOrder(seq=1, unit=0, action="melee", on=True)


def test_camera_order() -> None:
    order = CameraOrder(seq=1794000000000, unit=3)
    assert order.seq == 1794000000000
    assert order.unit == 3
    with pytest.raises(ValidationError):
        order.unit = 1


def test_camera_rejects_unit_zero() -> None:
    with pytest.raises(ValidationError):
        CameraOrder(seq=1, unit=0)


def test_camera_rejects_seq_zero() -> None:
    with pytest.raises(ValidationError):
        CameraOrder(seq=0, unit=1)


@pytest.mark.parametrize(
    "name",
    [
        "square_formation",
        "fire_and_advance",
        "wedge_formation",
        "unlimber",
        "rally",
        "light_infantry_behaviour",
    ],
)
def test_ability_order(name: AbilityName) -> None:
    order = AbilityOrder(seq=1794100000000, unit=3, name=name)
    assert order.seq == 1794100000000
    assert order.unit == 3
    assert order.name == name
    with pytest.raises(ValidationError):
        order.name = "rally"


@pytest.mark.parametrize("name", ["inspire_unit", "square formation", "square", "wedge", ""])
def test_ability_rejects_unknown_names(name: str) -> None:
    with pytest.raises(ValidationError):
        AbilityOrder(seq=1, unit=3, name=name)  # type: ignore[arg-type]


def test_ability_rejects_unit_zero() -> None:
    with pytest.raises(ValidationError):
        AbilityOrder(seq=1, unit=0, name="square_formation")


def test_ability_rejects_seq_zero() -> None:
    with pytest.raises(ValidationError):
        AbilityOrder(seq=0, unit=1, name="unlimber")
