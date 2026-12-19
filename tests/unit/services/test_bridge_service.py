import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from tw_general.models.battle_state import BattleState
from tw_general.models.decision import (
    AbilityIntent,
    AttackIntent,
    CameraIntent,
    Decision,
    HaltIntent,
    MoveIntent,
    ToggleIntent,
)
from tw_general.models.order import (
    AbilityOrder,
    AttackOrder,
    CameraOrder,
    HaltOrder,
    MoveOrder,
    ToggleOrder,
)
from tw_general.repositories.run_files import MetricsRepository, SnapshotRepository
from tw_general.services.bridge_service import BridgeService
from tw_general.services.deciders import ScriptedDecider, VanillaDecider
from tw_general.services.order_service import OrderService

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
STATE = (FIXTURES / "state_v1_handwritten.txt").read_text(encoding="ascii")


class _States:
    def __init__(self, *texts: str | None) -> None:
        self._texts = list(texts)

    def read(self) -> str | None:
        return self._texts.pop(0) if len(self._texts) > 1 else self._texts[0]


class _Orders:
    def __init__(self) -> None:
        self.orders: list[MoveOrder | HaltOrder] = []
        self.order_speeds: list[float | None] = []
        self.order_plans: list[str | None] = []
        self.batches: list[tuple[int, list]] = []
        self.speeds: list[tuple[int, float]] = []
        self.plans: list[tuple[int, str]] = []
        self.closings: list[float | None] = []
        self.closing_files: list[tuple[int, float]] = []
        self.releases: list[float | None] = []
        self.release_files: list[tuple[int, float]] = []
        self.faces: list[float | None] = []
        self.face_files: list[tuple[int, float]] = []
        self.setting_files: list[tuple[int, float | None, float | None]] = []
        self.square_units: list[list[int] | tuple[int, ...] | None] = []
        self.square_unit_files: list[tuple[int, tuple[int, ...]]] = []

    def write(
        self,
        order: MoveOrder | HaltOrder,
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
        self.closings.append(reflex_closing_m)
        self.releases.append(reflex_release_m)
        self.faces.append(reflex_face_m)
        self.square_units.append(square_units)

    def write_speed(
        self,
        seq: int,
        speed: float,
        plan: str | None = None,
        square_units: list[int] | tuple[int, ...] | None = None,
    ) -> None:
        self.speeds.append((seq, speed))
        if plan is not None:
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

    def write_square_units(self, seq: int, units: list[int] | tuple[int, ...]) -> None:
        self.square_unit_files.append((seq, tuple(units)))
        self.square_units.append(tuple(units))


class _FixedDecider:
    def __init__(self, decision: Decision | Exception) -> None:
        self._decision = decision
        self.calls = 0

    def decide(self, state: BattleState, report: str) -> Decision:
        self.calls += 1
        if isinstance(self._decision, Exception):
            raise self._decision
        return self._decision


def _service(states: _States, decider, tmp_path: Path | None = None, clock=None, display="plan"):
    orders = _Orders()
    kwargs = {}
    if tmp_path is not None:
        kwargs["snapshots"] = SnapshotRepository(tmp_path / "snapshots")
        kwargs["metrics_file"] = MetricsRepository(tmp_path / "metrics.json")
    if clock is not None:
        kwargs["clock"] = clock
    kwargs["display"] = display
    service = BridgeService(
        states,
        OrderService(orders, clock=lambda: 1000),
        decider,
        logging.getLogger("test"),
        **kwargs,
    )
    return service, orders


def test_no_state_file_sends_nothing() -> None:
    decider = _FixedDecider(Decision())
    service, orders = _service(_States(None), decider)
    service.tick()
    assert decider.calls == 0
    assert orders.orders == []


def test_move_with_facing_is_written() -> None:
    decider = _FixedDecider(
        Decision(orders=[MoveIntent(unit=3, x=0.0, z=-200.0, angle=90.0, width=40.0)])
    )
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [
        MoveOrder(seq=1000, unit=3, x=0.0, z=-200.0, run=True, angle=90.0, width=40.0)
    ]
    assert service.metrics.orders_sent == 1


def test_valid_order_is_written(tmp_path: Path) -> None:
    decider = _FixedDecider(Decision(orders=[MoveIntent(unit=1, x=5.0, z=-7.0)]))
    service, orders = _service(_States(STATE), decider, tmp_path)
    service.tick()
    assert orders.orders == [MoveOrder(seq=1000, unit=1, x=5.0, z=-7.0, run=True)]
    assert service.metrics.orders_sent == 1
    assert service.metrics.first_order_seq == "1000"
    assert MetricsRepository(tmp_path / "metrics.json").read() == service.metrics
    assert len(list((tmp_path / "snapshots").iterdir())) == 1


def test_reflex_closing_is_written_with_the_order() -> None:
    decider = _FixedDecider(Decision(orders=[HaltIntent(unit=7)], reflex_closing_m=0))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [HaltOrder(seq=1000, unit=7)]
    assert orders.closings == [0]
    assert service.metrics.orders_sent == 1


def test_reflex_closing_only_is_written_and_is_not_an_order() -> None:
    decider = _FixedDecider(Decision(reflex_closing_m=0))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == []
    assert orders.closing_files == [(1000, 0)]
    assert service.metrics.orders_sent == 0


def test_reflex_release_is_written_with_the_order() -> None:
    decider = _FixedDecider(Decision(orders=[HaltIntent(unit=7)], reflex_release_m=50))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [HaltOrder(seq=1000, unit=7)]
    assert orders.releases == [50]
    assert service.metrics.orders_sent == 1


def test_reflex_release_only_is_written_and_is_not_an_order() -> None:
    decider = _FixedDecider(Decision(reflex_release_m=200))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == []
    assert orders.release_files == [(1000, 200)]
    assert service.metrics.orders_sent == 0


def test_reflex_face_is_written_with_the_order() -> None:
    decider = _FixedDecider(Decision(orders=[HaltIntent(unit=7)], reflex_face_m=0))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [HaltOrder(seq=1000, unit=7)]
    assert orders.faces == [0]
    assert service.metrics.orders_sent == 1


def test_reflex_face_only_is_written_and_is_not_an_order() -> None:
    decider = _FixedDecider(Decision(reflex_face_m=150))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == []
    assert orders.face_files == [(1000, 150)]
    assert service.metrics.orders_sent == 0


def test_speed_only_is_written_and_is_not_an_order() -> None:
    decider = _FixedDecider(Decision(speed=0.5))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == []
    assert orders.speeds == [(1000, 0.5)]
    assert service.metrics.orders_sent == 0
    assert service.metrics.first_order_seq is None


def test_speed_is_written_with_the_order() -> None:
    # The fixture's first army is units 1, 3 and 7. Unit 2 is not one of ours.
    decider = _FixedDecider(Decision(orders=[HaltIntent(unit=7)], speed=0.1))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [HaltOrder(seq=1000, unit=7)]
    assert orders.order_speeds == [0.1]
    assert service.metrics.orders_sent == 1


def test_plan_is_written_with_the_order() -> None:
    decider = _FixedDecider(Decision(orders=[HaltIntent(unit=7)], plan="Hold the ridge"))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [HaltOrder(seq=1000, unit=7)]
    assert orders.order_plans == ["Hold the ridge"]
    assert service.metrics.orders_sent == 1


def test_plan_only_is_written_and_is_not_an_order() -> None:
    decider = _FixedDecider(Decision(plan="Hold the ridge"))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == []
    assert orders.plans == [(1000, "Hold the ridge")]
    assert service.metrics.orders_sent == 0


def test_rejected_order_still_writes_the_plan() -> None:
    decider = _FixedDecider(
        Decision(orders=[MoveIntent(unit=99, x=0.0, z=0.0)], plan="Hold the ridge")
    )
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == []
    assert orders.plans == [(1000, "Hold the ridge")]
    assert service.metrics.orders_sent == 0
    assert service.metrics.invalid_orders == 1


def test_display_off_writes_no_plan() -> None:
    decider = _FixedDecider(Decision(orders=[HaltIntent(unit=7)], plan="Hold the ridge"))
    service, orders = _service(_States(STATE), decider, display="off")
    service.tick()
    assert orders.orders == [HaltOrder(seq=1000, unit=7)]
    assert orders.order_plans == [None]
    assert orders.plans == []
    assert service.metrics.orders_sent == 1


def test_a_long_plan_is_cut_before_it_is_written() -> None:
    decider = _FixedDecider(Decision(plan="é" * 50 + "\n" + "a" * 200))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.plans == [(1000, "?" * 50 + "a" * 70)]


def test_an_empty_plan_is_not_written() -> None:
    decider = _FixedDecider(Decision(orders=[HaltIntent(unit=7)], plan="\n\n"))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [HaltOrder(seq=1000, unit=7)]
    assert orders.order_plans == [None]
    assert orders.plans == []


def test_rejected_order_still_writes_speed() -> None:
    decider = _FixedDecider(Decision(orders=[MoveIntent(unit=99, x=0.0, z=0.0)], speed=0.5))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == []
    assert orders.speeds == [(1000, 0.5)]
    assert service.metrics.orders_sent == 0
    assert service.metrics.invalid_orders == 1
    assert service.metrics.rejections == {"no_such_unit": 1}


def test_decision_speed_must_be_from_0_1_to_1() -> None:
    with pytest.raises(ValidationError):
        Decision(speed=0)
    with pytest.raises(ValidationError):
        Decision(speed=0.05)
    assert Decision(speed=0.1).speed == 0.1


def test_halt_order_is_written() -> None:
    # The fixture's first army is units 1, 3 and 7.
    decider = _FixedDecider(Decision(orders=[HaltIntent(unit=7)]))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [HaltOrder(seq=1000, unit=7)]
    assert service.metrics.orders_sent == 1


def test_same_state_is_decided_once() -> None:
    decider = _FixedDecider(Decision())
    service, _ = _service(_States(STATE), decider)
    service.tick()
    service.tick()
    assert decider.calls == 1


def test_missing_unit_is_rejected_and_counted(caplog) -> None:
    decider = _FixedDecider(Decision(orders=[MoveIntent(unit=99, x=0.0, z=0.0)]))
    service, orders = _service(_States(STATE), decider)
    with caplog.at_level(logging.WARNING, logger="test"):
        service.tick()
    assert orders.orders == []
    assert service.metrics.invalid_orders == 1
    assert service.metrics.rejections == {"no_such_unit": 1}
    assert "order rejected: unit 99: no such unit (we have 3)" in caplog.text


def test_ability_order_is_written() -> None:
    decider = _FixedDecider(Decision(orders=[AbilityIntent(unit=3, name="square_formation")]))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [AbilityOrder(seq=1000, unit=3, name="square_formation")]
    assert service.metrics.orders_sent == 1


def test_camera_order_is_written() -> None:
    decider = _FixedDecider(Decision(orders=[CameraIntent(unit=3)]))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [CameraOrder(seq=1000, unit=3)]
    assert service.metrics.orders_sent == 1


def test_toggle_order_is_written() -> None:
    decider = _FixedDecider(
        Decision(orders=[ToggleIntent(action="fire_at_will", unit=3, on=False)])
    )
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [ToggleOrder(seq=1000, unit=3, action="fire_at_will", on=False)]
    assert service.metrics.orders_sent == 1


def test_attack_order_is_written() -> None:
    decider = _FixedDecider(Decision(orders=[AttackIntent(unit=1, target=1, run=False)]))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == [AttackOrder(seq=1000, unit=1, target=1, run=False)]


def test_attack_on_a_missing_enemy_unit_is_dropped_and_counted() -> None:
    # The fixture's enemy (alliance 1) army 1 has 2 units.
    decider = _FixedDecider(Decision(orders=[AttackIntent(unit=1, target=3)]))
    service, orders = _service(_States(STATE), decider)
    service.tick()
    assert orders.orders == []
    assert service.metrics.invalid_orders == 1
    assert service.metrics.rejections == {"no_such_target": 1}


def test_every_valid_order_goes_out_in_one_batch() -> None:
    intents = [
        MoveIntent(unit=1, x=1.0, z=1.0),
        MoveIntent(unit=99, x=0.0, z=0.0),
        HaltIntent(unit=3),
    ]
    service, orders = _service(_States(STATE), _FixedDecider(Decision(orders=intents)))
    service.tick()
    assert orders.orders == []
    assert orders.batches == [
        (
            1000,
            [
                MoveOrder(seq=1000, unit=1, x=1.0, z=1.0, run=True),
                HaltOrder(seq=1000, unit=3),
            ],
        )
    ]
    assert service.metrics.orders_sent == 2
    assert service.metrics.invalid_orders == 1
    assert service.metrics.rejections == {"no_such_unit": 1}
    assert service.metrics.dropped_orders == 0
    assert service.metrics.first_order_seq == "1000"


def test_one_valid_order_stays_a_single_write() -> None:
    intents = [MoveIntent(unit=99, x=0.0, z=0.0), MoveIntent(unit=1, x=5.0, z=-7.0)]
    service, orders = _service(_States(STATE), _FixedDecider(Decision(orders=intents)))
    service.tick()
    assert orders.batches == []
    assert orders.orders == [MoveOrder(seq=1000, unit=1, x=5.0, z=-7.0, run=True)]
    assert service.metrics.orders_sent == 1
    assert service.metrics.invalid_orders == 1
    assert service.metrics.rejections == {"no_such_unit": 1}


def test_decider_crash_is_logged_not_raised(tmp_path: Path) -> None:
    service, orders = _service(_States(STATE), _FixedDecider(RuntimeError("boom")), tmp_path)
    service.tick()
    assert orders.orders == []
    assert service.metrics.errors == 1


def test_broken_state_is_counted_not_raised() -> None:
    service, _ = _service(_States("u=nonsense\nend\n"), _FixedDecider(Decision()))
    service.tick()
    assert service.metrics.errors == 1


def test_decision_time_is_recorded() -> None:
    times = iter([10.0, 10.25])
    service, _ = _service(_States(STATE), _FixedDecider(Decision()), clock=lambda: next(times))
    service.tick()
    assert service.metrics.decision_ms == [250.0]
    assert len(service.metrics.report_chars) == 1
    assert service.metrics.report_chars[0] > 0


def test_vanilla_decider_writes_no_orders() -> None:
    from tw_general.services.state_parser import parse_state

    decider = VanillaDecider()
    service, orders = _service(_States(STATE), decider)
    service.tick()
    service.tick()
    assert orders.orders == []
    assert orders.batches == []
    assert service.metrics.orders_sent == 0
    assert decider.decide(parse_state(STATE), "report").orders == []


def test_scripted_decider_orders_unit_halfway_once() -> None:
    from tw_general.services.state_parser import parse_state

    state = parse_state(STATE)
    decider = ScriptedDecider(our_alliance=2, unit=1)
    first = decider.decide(state, "")
    assert first.orders == [MoveIntent(unit=1, x=-0.8, z=-4.35, run=True)]
    assert decider.decide(state, "").orders == []
