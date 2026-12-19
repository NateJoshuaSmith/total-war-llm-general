from tw_general.models.decision import HaltIntent, MoveIntent, ToggleIntent
from tw_general.models.order import (
    AbilityOrder,
    AttackOrder,
    CameraOrder,
    HaltOrder,
    MoveOrder,
    ReleaseOrder,
    ToggleOrder,
)
from tw_general.services.order_service import OrderService


class _Repository:
    def __init__(self) -> None:
        self.orders: list[
            MoveOrder
            | ReleaseOrder
            | HaltOrder
            | AttackOrder
            | ToggleOrder
            | CameraOrder
            | AbilityOrder
        ] = []
        self.order_speeds: list[float | None] = []
        self.order_plans: list[str | None] = []
        self.batches: list[tuple[int, list]] = []
        self.batch_speeds: list[float | None] = []
        self.batch_plans: list[str | None] = []
        self.speeds: list[tuple[int, float]] = []
        self.plans: list[tuple[int, str]] = []
        self.closings: list[float | None] = []
        self.batch_closings: list[float | None] = []
        self.closing_files: list[tuple[int, float]] = []
        self.releases: list[float | None] = []
        self.batch_releases: list[float | None] = []
        self.release_files: list[tuple[int, float]] = []
        self.faces: list[float | None] = []
        self.batch_faces: list[float | None] = []
        self.face_files: list[tuple[int, float]] = []
        self.setting_files: list[tuple[int, float | None, float | None]] = []
        self.square_units: list[list[int] | tuple[int, ...] | None] = []
        self.square_unit_files: list[tuple[int, tuple[int, ...]]] = []

    def write(
        self,
        order: MoveOrder
        | ReleaseOrder
        | HaltOrder
        | AttackOrder
        | ToggleOrder
        | CameraOrder
        | AbilityOrder,
        speed: float | None = None,
        plan: str | None = None,
        reflex_closing_m: float | None = None,
        reflex_release_m: float | None = None,
        reflex_face_m: float | None = None,
        square_units: list[int] | tuple[int, ...] | None = None,
    ) -> None:
        self.orders.append(order)
        self.order_speeds.append(speed)
        self.order_plans.append(plan)
        self.closings.append(reflex_closing_m)
        self.releases.append(reflex_release_m)
        self.faces.append(reflex_face_m)
        self.square_units.append(square_units)

    def write_batch(
        self,
        seq: int,
        orders: list,
        speed: float | None = None,
        plan: str | None = None,
        reflex_closing_m: float | None = None,
        reflex_release_m: float | None = None,
        reflex_face_m: float | None = None,
        square_units: list[int] | tuple[int, ...] | None = None,
    ) -> None:
        self.batches.append((seq, list(orders)))
        self.batch_speeds.append(speed)
        self.batch_plans.append(plan)
        self.batch_closings.append(reflex_closing_m)
        self.batch_releases.append(reflex_release_m)
        self.batch_faces.append(reflex_face_m)
        self.square_units.append(square_units)

    def write_reflex_closing(
        self,
        seq: int,
        metres: float,
        square_units: list[int] | tuple[int, ...] | None = None,
    ) -> None:
        self.closing_files.append((seq, metres))
        self.square_units.append(square_units)

    def write_reflex_release(
        self,
        seq: int,
        metres: float,
        square_units: list[int] | tuple[int, ...] | None = None,
    ) -> None:
        self.release_files.append((seq, metres))
        self.square_units.append(square_units)

    def write_reflex_face(
        self,
        seq: int,
        metres: float,
        square_units: list[int] | tuple[int, ...] | None = None,
    ) -> None:
        self.face_files.append((seq, metres))
        self.square_units.append(square_units)

    def write_reflex_settings(
        self,
        seq: int,
        reflex_closing_m: float | None = None,
        reflex_release_m: float | None = None,
        reflex_face_m: float | None = None,
        square_units: list[int] | tuple[int, ...] | None = None,
    ) -> None:
        self.setting_files.append((seq, reflex_closing_m, reflex_release_m))
        self.square_units.append(square_units)

    def write_speed(
        self,
        seq: int,
        speed: float,
        plan: str | None = None,
        square_units: list[int] | tuple[int, ...] | None = None,
    ) -> None:
        self.speeds.append((seq, speed))
        self.order_plans.append(plan)
        self.square_units.append(square_units)

    def write_plan(
        self,
        seq: int,
        plan: str,
        square_units: list[int] | tuple[int, ...] | None = None,
    ) -> None:
        self.plans.append((seq, plan))
        self.square_units.append(square_units)

    def write_square_units(self, seq: int, units: list[int] | tuple[int, ...]) -> None:
        self.square_unit_files.append((seq, tuple(units)))
        self.square_units.append(tuple(units))


def test_seq_comes_from_the_clock() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 1730400000000)
    order = service.send_move(1, 536.0, 363.0, True)
    assert order.seq == 1730400000000
    assert repository.orders == [order]


def test_same_clock_gives_increasing_seqs() -> None:
    service = OrderService(_Repository(), clock=lambda: 1000)
    first = service.send_move(1, 1.0, 2.0, True)
    second = service.send_move(1, 3.0, 4.0, False)
    assert first.seq == 1000
    assert second.seq == 1001


def test_repository_receives_the_arguments() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 50)
    service.send_move(2, -10.5, 4.0, False)
    assert repository.orders == [MoveOrder(seq=50, unit=2, x=-10.5, z=4.0, run=False)]


def test_send_move_passes_angle_and_width() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 50)
    service.send_move(3, 0.0, -200.0, True, angle=0.0, width=80.0)
    assert repository.orders == [
        MoveOrder(seq=50, unit=3, x=0.0, z=-200.0, run=True, angle=0.0, width=80.0)
    ]


def test_send_release_gives_an_increasing_seq() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 1000)
    move = service.send_move(1, 1.0, 2.0, True)
    first = service.send_release(1)
    second = service.send_release(2)
    assert move.seq == 1000
    assert first.seq == 1001
    assert second.seq == 1002
    assert repository.orders == [
        move,
        ReleaseOrder(seq=1001, unit=1),
        ReleaseOrder(seq=1002, unit=2),
    ]


def test_send_halt_gives_an_increasing_seq() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 1000)
    released = service.send_release(1)
    halted = service.send_halt(2)
    assert released.seq == 1000
    assert halted == HaltOrder(seq=1001, unit=2)
    assert repository.orders == [released, halted]


def test_send_attack_gives_an_increasing_seq() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 1000)
    halted = service.send_halt(1)
    running = service.send_attack(2, 4, True)
    walking = service.send_attack(3, 1, False)
    assert halted.seq == 1000
    assert running == AttackOrder(seq=1001, unit=2, target=4, run=True)
    assert walking == AttackOrder(seq=1002, unit=3, target=1, run=False)
    assert repository.orders == [halted, running, walking]


def test_send_toggle_gives_an_increasing_seq() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 1000)
    halted = service.send_halt(1)
    off = service.send_toggle(3, "fire_at_will", False)
    on = service.send_toggle(1, "skirmish", True)
    melee = service.send_toggle(2, "melee", False)
    assert halted.seq == 1000
    assert off == ToggleOrder(seq=1001, unit=3, action="fire_at_will", on=False)
    assert on == ToggleOrder(seq=1002, unit=1, action="skirmish", on=True)
    assert melee == ToggleOrder(seq=1003, unit=2, action="melee", on=False)
    assert repository.orders == [halted, off, on, melee]


def test_send_ability_gives_an_increasing_seq() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 1000)
    halted = service.send_halt(1)
    square = service.send_ability(3, "square_formation")
    unlimber = service.send_ability(2, "unlimber")
    assert halted.seq == 1000
    assert square == AbilityOrder(seq=1001, unit=3, name="square_formation")
    assert unlimber == AbilityOrder(seq=1002, unit=2, name="unlimber")
    assert repository.orders == [halted, square, unlimber]


def test_send_batch_shares_one_seq_and_one_write() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 5000)
    written = service.send_batch(
        [
            MoveIntent(unit=3, x=60, z=0, run=True),
            ToggleIntent(action="fire_at_will", unit=2, on=False),
        ]
    )
    assert written == [
        MoveOrder(seq=5000, unit=3, x=60.0, z=0.0, run=True),
        ToggleOrder(seq=5000, unit=2, action="fire_at_will", on=False),
    ]
    assert repository.orders == []
    assert repository.batches == [(5000, written)]
    assert service.send_halt(1).seq == 5001


def test_send_reflex_closing_writes_a_closing_only_file() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 1000)
    seq = service.send_reflex_closing(0)
    assert seq == 1000
    assert repository.closing_files == [(1000, 0)]


def test_send_batch_passes_reflex_closing_through() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 50)
    service.send_batch([HaltIntent(unit=1)], reflex_closing_m=0)
    assert repository.closings == [0]
    assert repository.releases == [None]


def test_send_reflex_release_writes_a_release_only_file() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 1000)
    seq = service.send_reflex_release(50)
    assert seq == 1000
    assert repository.release_files == [(1000, 50)]


def test_send_batch_passes_reflex_release_through() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 50)
    service.send_batch([HaltIntent(unit=1)], reflex_release_m=200)
    assert repository.releases == [200]


def test_send_reflex_face_writes_a_face_only_file() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 1000)
    seq = service.send_reflex_face(0)
    assert seq == 1000
    assert repository.face_files == [(1000, 0)]


def test_send_batch_passes_reflex_face_through() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 50)
    service.send_batch([HaltIntent(unit=1)], reflex_face_m=150)
    assert repository.faces == [150]


def test_send_speed_writes_a_speed_only_file_and_advances_seq() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 1000)
    halted = service.send_halt(1)
    seq = service.send_speed(0.5)
    assert halted.seq == 1000
    assert seq == 1001
    assert repository.speeds == [(1001, 0.5)]
    assert repository.orders == [halted]


def test_send_plan_and_batch_pass_the_plan_through() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 50)
    seq = service.send_plan("Hold the ridge")
    service.send_batch(
        [
            MoveIntent(unit=3, x=60, z=0, run=True),
            ToggleIntent(action="fire_at_will", unit=2, on=False),
        ],
        plan="Push the left",
    )
    service.send_halt(1, plan="Hold")
    assert seq == 50
    assert repository.plans == [(50, "Hold the ridge")]
    assert repository.batch_plans == ["Push the left"]
    assert repository.order_plans == ["Hold"]


def test_send_move_and_batch_pass_speed_through() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 50)
    service.send_move(1, 1.0, 2.0, False, speed=0.1)
    service.send_batch(
        [
            MoveIntent(unit=3, x=60, z=0, run=True),
            ToggleIntent(action="fire_at_will", unit=2, on=False),
        ],
        speed=1,
    )
    assert repository.order_speeds == [0.1]
    assert repository.batch_speeds == [1]


def test_send_camera_gives_an_increasing_seq() -> None:
    repository = _Repository()
    service = OrderService(repository, clock=lambda: 1000)
    halted = service.send_halt(1)
    camera = service.send_camera(3)
    assert halted.seq == 1000
    assert camera == CameraOrder(seq=1001, unit=3)
    assert repository.orders == [halted, camera]
