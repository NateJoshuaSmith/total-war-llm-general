import math

import pytest
from pydantic import ValidationError

from tw_general.models.order import AttackOrder, HaltOrder, MoveOrder, ReleaseOrder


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


@pytest.mark.parametrize("field", ["x", "z"])
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_rejects_non_finite_coordinates(field: str, bad: float) -> None:
    values: dict[str, object] = {"seq": 1, "unit": 1, "x": 0.0, "z": 0.0, "run": True}
    values[field] = bad
    with pytest.raises(ValidationError):
        MoveOrder(**values)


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
