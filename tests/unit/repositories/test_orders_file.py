import os
from pathlib import Path

import pytest
from pydantic import ValidationError

import tw_general.repositories.orders_file as orders_file
from tw_general.models.order import (
    AbilityName,
    AbilityOrder,
    AttackOrder,
    CameraOrder,
    GroupMoveOrder,
    HaltOrder,
    MoveOrder,
    ReleaseOrder,
    ToggleOrder,
)
from tw_general.repositories.orders_file import OrdersFileRepository

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "orders_example.txt"
RELEASE_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "orders_release_example.txt"
HALT_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "orders_halt_example.txt"
ATTACK_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "orders_attack_example.txt"
EXAMPLE = MoveOrder(seq=1730400000000, unit=1, x=536.0, z=363.0, run=True)
RELEASE = ReleaseOrder(seq=1793600000000, unit=1)
HALT = HaltOrder(seq=1793700000000, unit=1)
ATTACK = AttackOrder(seq=1793800000000, unit=2, target=4, run=True)


def test_matches_fixture_bytes(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(EXAMPLE)
    assert destination.read_bytes() == FIXTURE.read_bytes()
    assert not Path(str(destination) + ".tmp").exists()


def test_halt_matches_fixture_bytes(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(HALT)
    assert destination.read_bytes() == HALT_FIXTURE.read_bytes()
    assert not Path(str(destination) + ".tmp").exists()


def test_attack_matches_fixture_bytes(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(ATTACK)
    assert destination.read_bytes() == ATTACK_FIXTURE.read_bytes()
    assert not Path(str(destination) + ".tmp").exists()


@pytest.mark.parametrize(
    ("order", "expected"),
    [
        (
            ToggleOrder(seq=3, unit=3, action="fire_at_will", on=False),
            b"seq=3\nunit=3\naction=fire_at_will\non=0\nend\n",
        ),
        (
            ToggleOrder(seq=3, unit=3, action="fire_at_will", on=True),
            b"seq=3\nunit=3\naction=fire_at_will\non=1\nend\n",
        ),
        (
            ToggleOrder(seq=4, unit=1, action="skirmish", on=True),
            b"seq=4\nunit=1\naction=skirmish\non=1\nend\n",
        ),
        (
            ToggleOrder(seq=5, unit=2, action="melee", on=False),
            b"seq=5\nunit=2\naction=melee\non=0\nend\n",
        ),
    ],
)
def test_toggle_renders_on_as_one_or_zero(
    tmp_path: Path, order: ToggleOrder, expected: bytes
) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(order)
    assert destination.read_bytes() == expected
    assert not Path(str(destination) + ".tmp").exists()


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
def test_ability_renders_name(tmp_path: Path, name: AbilityName) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(AbilityOrder(seq=8, unit=3, name=name))
    assert destination.read_bytes() == f"seq=8\nunit=3\naction=ability\nname={name}\nend\n".encode(
        "ascii"
    )
    assert not Path(str(destination) + ".tmp").exists()


def test_camera_renders_seq_unit_and_action(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(CameraOrder(seq=6, unit=3))
    assert destination.read_bytes() == b"seq=6\nunit=3\naction=camera\nend\n"
    assert not Path(str(destination) + ".tmp").exists()


def test_attack_walk_renders_run_zero(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(AttackOrder(seq=2, unit=2, target=4, run=False))
    assert destination.read_bytes() == b"seq=2\nunit=2\naction=attack\ntarget=4\nrun=0\nend\n"
    assert not Path(str(destination) + ".tmp").exists()


def test_release_matches_fixture_bytes(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(RELEASE)
    assert destination.read_bytes() == RELEASE_FIXTURE.read_bytes()
    assert not Path(str(destination) + ".tmp").exists()


def test_move_with_facing_writes_angle_and_width(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(
        MoveOrder(seq=9, unit=3, x=0.0, z=-200.0, run=True, angle=0.0, width=80.0)
    )
    assert destination.read_bytes() == (
        b"seq=9\nunit=3\nx=0.0\nz=-200.0\nrun=1\nangle=0.0\nwidth=80.0\nend\n"
    )
    assert not Path(str(destination) + ".tmp").exists()


def test_batch_renders_byte_for_byte(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_batch(
        1793507896188,
        [
            MoveOrder(seq=1793507896188, unit=3, x=60.0, z=0.0, run=True),
            ToggleOrder(seq=1793507896188, unit=2, action="fire_at_will", on=False),
            AttackOrder(seq=1793507896188, unit=5, target=4, run=True),
            MoveOrder(
                seq=1793507896188,
                unit=3,
                x=0.0,
                z=-200.0,
                run=False,
                angle=90.0,
                width=40.0,
            ),
            ReleaseOrder(seq=1793507896188, unit=1),
            HaltOrder(seq=1793507896188, unit=4),
            CameraOrder(seq=1793507896188, unit=2),
            AbilityOrder(seq=1793507896188, unit=3, name="square_formation"),
        ],
    )
    assert destination.read_bytes() == (
        b"seq=1793507896188\n"
        b"o=action=move;unit=3;x=60.0;z=0.0;run=1\n"
        b"o=action=fire_at_will;unit=2;on=0\n"
        b"o=action=attack;unit=5;target=4;run=1\n"
        b"o=action=move;unit=3;x=0.0;z=-200.0;run=0;angle=90.0;width=40.0\n"
        b"o=action=release;unit=1\n"
        b"o=action=halt;unit=4\n"
        b"o=action=camera;unit=2\n"
        b"o=action=ability;unit=3;name=square_formation\n"
        b"end\n"
    )
    assert not Path(str(destination) + ".tmp").exists()


def test_group_move_writes_units_as_a_comma_list(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    order = GroupMoveOrder(
        seq=11, units=(3, 5, 6, 7), x=0.0, z=-210.0, angle=0.0, width=280.0, run=False
    )
    OrdersFileRepository(destination).write(order)
    assert destination.read_bytes() == (
        b"seq=11\n"
        b"action=group_move\n"
        b"units=3,5,6,7\n"
        b"x=0.0\n"
        b"z=-210.0\n"
        b"angle=0.0\n"
        b"width=280.0\n"
        b"run=0\n"
        b"end\n"
    )


def test_group_move_batch_line(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_batch(
        12,
        [
            GroupMoveOrder(
                seq=12,
                units=(3, 5, 6, 7),
                x=0.0,
                z=-210.0,
                angle=0.0,
                width=280.0,
                run=False,
            ),
            MoveOrder(seq=12, unit=3, x=10.0, z=-200.0, run=False),
        ],
    )
    assert destination.read_bytes() == (
        b"seq=12\n"
        b"o=action=group_move;units=3,5,6,7;x=0.0;z=-210.0;angle=0.0;width=280.0;run=0\n"
        b"o=action=move;unit=3;x=10.0;z=-200.0;run=0\n"
        b"end\n"
    )


def test_plan_is_ascii_one_line_and_at_most_120(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_plan(8, "Hold\nthe " + "é" * 200)
    text = destination.read_text(encoding="ascii")
    plan = text.split("plan=", 1)[1].split("\n", 1)[0]
    assert plan == "Holdthe " + "?" * 112
    assert len(plan) == 120
    assert "\n" not in plan
    assert destination.read_bytes() == f"seq=8\nplan={plan}\nend\n".encode("ascii")


def test_plan_keeps_equals_signs(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(HaltOrder(seq=5, unit=1), plan="Hold = the ridge")
    assert destination.read_bytes() == (b"seq=5\nplan=Hold = the ridge\nunit=1\naction=halt\nend\n")


def test_empty_plan_is_left_out(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(HaltOrder(seq=5, unit=1), plan="\r\n")
    assert b"plan=" not in destination.read_bytes()
    with pytest.raises(ValueError, match="empty"):
        OrdersFileRepository(destination).write_plan(6, "")


def test_speed_only_file(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_speed(4, 0.5)
    assert destination.read_bytes() == b"seq=4\nspeed=0.5\nend\n"
    assert not Path(str(destination) + ".tmp").exists()


def test_single_order_can_carry_speed(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(HaltOrder(seq=5, unit=1), speed=0.1)
    assert destination.read_bytes() == b"seq=5\nspeed=0.1\nunit=1\naction=halt\nend\n"


def test_batch_can_carry_speed(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_batch(9, [HaltOrder(seq=9, unit=2)], speed=1)
    assert destination.read_bytes() == b"seq=9\nspeed=1\no=action=halt;unit=2\nend\n"


@pytest.mark.parametrize("speed", [0, 0.05, -0.1, 1.1, float("nan"), float("inf")])
def test_speed_outside_0_1_to_1_is_refused(tmp_path: Path, speed: float) -> None:
    destination = tmp_path / "twllm_orders.txt"
    with pytest.raises(ValidationError):
        OrdersFileRepository(destination).write_speed(1, speed)
    assert not destination.exists()


def test_reflex_square_only_file(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_reflex(7, False)
    assert destination.read_bytes() == b"seq=7\nreflex_square=0\nend\n"


def test_order_can_carry_reflex_square(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(HaltOrder(seq=5, unit=1), reflex_square=True)
    assert destination.read_bytes() == b"seq=5\nreflex_square=1\nunit=1\naction=halt\nend\n"


def test_reflex_closing_only_file(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_reflex_closing(7, 0)
    assert destination.read_bytes() == b"seq=7\nreflex_closing_m=0\nend\n"


def test_order_can_carry_reflex_closing(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(HaltOrder(seq=5, unit=1), reflex_closing_m=0)
    assert destination.read_bytes() == b"seq=5\nreflex_closing_m=0\nunit=1\naction=halt\nend\n"


def test_batch_can_carry_reflex_closing(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_batch(
        9, [HaltOrder(seq=9, unit=2)], reflex_closing_m=12
    )
    assert destination.read_bytes() == b"seq=9\nreflex_closing_m=12\no=action=halt;unit=2\nend\n"


def test_reflex_release_only_file(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_reflex_release(7, 50)
    assert destination.read_bytes() == b"seq=7\nreflex_release_m=50\nend\n"
    OrdersFileRepository(destination).write_reflex_release(8, 0)
    assert destination.read_bytes() == b"seq=8\nreflex_release_m=0\nend\n"
    OrdersFileRepository(destination).write_reflex_release(9, 1000)
    assert destination.read_bytes() == b"seq=9\nreflex_release_m=1000\nend\n"


def test_order_can_carry_reflex_release(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(HaltOrder(seq=5, unit=1), reflex_release_m=200)
    assert destination.read_bytes() == b"seq=5\nreflex_release_m=200\nunit=1\naction=halt\nend\n"


def test_batch_can_carry_reflex_release(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_batch(
        9, [HaltOrder(seq=9, unit=2)], reflex_release_m=50
    )
    assert destination.read_bytes() == b"seq=9\nreflex_release_m=50\no=action=halt;unit=2\nend\n"


def test_reflex_settings_file_can_carry_both_distances(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_reflex_settings(
        4, reflex_closing_m=0, reflex_release_m=50
    )
    assert destination.read_bytes() == b"seq=4\nreflex_closing_m=0\nreflex_release_m=50\nend\n"


def test_reflex_face_only_file(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_reflex_face(7, 0)
    assert destination.read_bytes() == b"seq=7\nreflex_face_m=0\nend\n"
    OrdersFileRepository(destination).write_reflex_face(8, 150)
    assert destination.read_bytes() == b"seq=8\nreflex_face_m=150\nend\n"
    OrdersFileRepository(destination).write_reflex_face(9, 300)
    assert destination.read_bytes() == b"seq=9\nreflex_face_m=300\nend\n"


def test_order_can_carry_reflex_face(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write(HaltOrder(seq=5, unit=1), reflex_face_m=0)
    assert destination.read_bytes() == b"seq=5\nreflex_face_m=0\nunit=1\naction=halt\nend\n"


def test_reflex_face_outside_0_to_300_is_refused(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    for metres in (-1, 301, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            OrdersFileRepository(destination).write_reflex_face(1, metres)
    assert not destination.exists()


def test_reflex_release_outside_0_to_1000_is_refused(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    for metres in (-1, 1001, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            OrdersFileRepository(destination).write_reflex_release(1, metres)
    assert not destination.exists()


def test_batch_can_carry_reflex_square(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    OrdersFileRepository(destination).write_batch(
        9, [HaltOrder(seq=9, unit=2)], reflex_square=False
    )
    assert destination.read_bytes() == b"seq=9\nreflex_square=0\no=action=halt;unit=2\nend\n"


def test_second_write_replaces_the_first(tmp_path: Path) -> None:
    destination = tmp_path / "twllm_orders.txt"
    repository = OrdersFileRepository(destination)
    repository.write(EXAMPLE)
    repository.write(MoveOrder(seq=2, unit=3, x=-4.5, z=6.0, run=False))
    assert destination.read_bytes() == b"seq=2\nunit=3\nx=-4.5\nz=6.0\nrun=0\nend\n"
    assert not Path(str(destination) + ".tmp").exists()


def test_retries_permission_error_on_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "twllm_orders.txt"
    real_replace = os.replace
    calls = {"n": 0}
    sleeps: list[float] = []

    def flaky(src: str, dst: str) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError("locked")
        real_replace(src, dst)

    monkeypatch.setattr(orders_file.os, "replace", flaky)
    monkeypatch.setattr(orders_file.time, "sleep", sleeps.append)
    OrdersFileRepository(destination).write(EXAMPLE)

    assert calls["n"] == 2
    assert sleeps == [0.05]
    assert destination.read_bytes() == FIXTURE.read_bytes()
    assert not Path(str(destination) + ".tmp").exists()
