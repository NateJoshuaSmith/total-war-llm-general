from pathlib import Path

import pytest

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import (
    AbilityIntent,
    AttackIntent,
    CameraIntent,
    GroupMoveIntent,
    HaltIntent,
    LineIntent,
    MoveIntent,
    OrderIntent,
    ReleaseIntent,
    ToggleIntent,
)
from tw_general.services.order_validator import OrderValidator
from tw_general.services.state_parser import parse_state

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
STATE = (FIXTURES / "state_v1_handwritten.txt").read_text(encoding="ascii")


def _unit(
    alliance: int,
    index: int,
    *,
    army: int = 1,
    men: int = 100,
    routing: bool = False,
    shattered: bool = False,
    gone: bool = False,
) -> Unit:
    return Unit(
        alliance=alliance,
        army=army,
        index=index,
        x=0.0,
        z=0.0,
        men=men,
        routing=routing,
        shattered=shattered,
        gone=gone,
    )


def _state(*units: Unit) -> BattleState:
    return BattleState(tick=1, units=list(units))


def _ours() -> BattleState:
    return _state(_unit(2, 1), _unit(1, 1, men=80))


def _check(orders: list[OrderIntent], state: BattleState | None = None, max_coord: float = 1500):
    return OrderValidator(max_coord=max_coord).validate(state or _ours(), 2, orders)


def test_our_side_0_orders_alliance_1_and_attacks_alliance_2() -> None:
    # Attack is a movement, so it has to be a different unit from the move.
    state = _state(_unit(1, 1), _unit(1, 2), _unit(2, 4, men=80))
    move = MoveIntent(unit=1, x=10, z=0)
    attack = AttackIntent(unit=2, target=4, run=False)
    theirs = MoveIntent(unit=4, x=0, z=0)
    result = OrderValidator().validate(state, 1, [move, attack, theirs])
    assert result.accepted == (move, attack)
    assert [item.kind for item in result.rejected] == ["no_such_unit"]


def test_a_unit_in_our_first_army_is_accepted() -> None:
    move = MoveIntent(unit=1, x=10, z=-20)
    result = _check([move])
    assert result.accepted == (move,)
    assert result.rejected == ()


def test_a_missing_unit_is_rejected() -> None:
    units = [_unit(2, index) for index in range(1, 7)]
    units.append(_unit(2, 8, army=2))
    missing = MoveIntent(unit=7, x=0, z=0)
    other_army = MoveIntent(unit=8, x=0, z=0)
    result = _check([missing, other_army], _state(*units))
    assert result.accepted == ()
    assert [item.kind for item in result.rejected] == ["no_such_unit", "no_such_unit"]
    assert result.rejected[0].reason == "unit 7: no such unit (we have 6)"
    assert result.rejected[1].reason == "unit 8: no such unit (we have 6)"


def test_fixture_keeps_a_high_index_and_rejects_a_gap() -> None:
    # Handwritten fixture: our first army is units 1, 3 and 7.
    state = parse_state(STATE)
    present = MoveIntent(unit=7, x=0, z=0)
    gap = MoveIntent(unit=2, x=0, z=0)
    result = _check([present, gap], state)
    assert result.accepted == (present,)
    assert result.rejected[0].reason == "unit 2: no such unit (we have 3)"


def test_a_living_unit_is_accepted() -> None:
    move = MoveIntent(unit=1, x=1, z=1)
    result = _check([move], _state(_unit(2, 1, men=1)))
    assert result.accepted == (move,)


def test_a_gone_unit_is_rejected() -> None:
    state = _state(_unit(2, 1), _unit(2, 3, men=0, gone=True), _unit(1, 1, men=80))
    move = MoveIntent(unit=3, x=0, z=0)
    result = _check([move], state)
    assert result.accepted == ()
    assert result.rejected[0].kind == "gone"
    assert result.rejected[0].reason == "unit 3: gone"


def test_attack_on_a_gone_enemy_is_rejected() -> None:
    state = _state(_unit(2, 1), _unit(1, 2, men=0, gone=True))
    attack = AttackIntent(unit=1, target=2)
    result = _check([attack], state)
    assert result.accepted == ()
    assert result.rejected[0].kind == "target_gone"
    assert result.rejected[0].reason == "unit 1: target 2 is gone"


def test_a_dead_unit_is_rejected() -> None:
    state = _state(_unit(2, 1, men=0, routing=True))
    orders = [MoveIntent(unit=1, x=0, z=0), ReleaseIntent(unit=1)]
    result = _check(orders, state)
    assert result.accepted == ()
    assert [item.kind for item in result.rejected] == ["dead", "dead"]
    assert result.rejected[0].reason == "unit 1: dead"


def test_a_shattered_unit_is_rejected() -> None:
    state = _state(_unit(2, 1, men=40, shattered=True, routing=True))
    rally = AbilityIntent(unit=1, name="rally")
    result = _check([rally], state)
    assert result.accepted == ()
    assert result.rejected[0].kind == "shattered"
    assert result.rejected[0].reason == "unit 1: shattered"


def test_a_routing_unit_may_be_released_rallied_or_shown() -> None:
    state = _state(_unit(2, 1, routing=True))
    orders = [
        ReleaseIntent(unit=1),
        CameraIntent(unit=1),
        AbilityIntent(unit=1, name="rally"),
    ]
    result = _check(orders, state)
    assert result.accepted == tuple(orders)
    assert result.rejected == ()


def test_a_routing_unit_rejects_other_orders() -> None:
    state = _state(_unit(2, 1, routing=True), _unit(1, 1, men=80))
    orders: list[OrderIntent] = [
        MoveIntent(unit=1, x=0, z=0),
        HaltIntent(unit=1),
        AttackIntent(unit=1, target=1),
        ToggleIntent(action="fire_at_will", unit=1, on=False),
        AbilityIntent(unit=1, name="square_formation"),
    ]
    result = _check(orders, state)
    assert result.accepted == ()
    assert [item.kind for item in result.rejected] == ["routing"] * len(orders)
    assert result.rejected[0].reason == "unit 1: routing (only release, camera, or rally)"


def test_attack_on_a_living_enemy_is_accepted() -> None:
    attack = AttackIntent(unit=1, target=1, run=False)
    result = _check([attack])
    assert result.accepted == (attack,)


def test_attack_on_a_missing_enemy_is_rejected() -> None:
    state = _state(_unit(2, 1), _unit(1, 1, men=80), _unit(1, 4, army=2, men=80))
    attack = AttackIntent(unit=1, target=4)
    result = _check([attack], state)
    assert result.accepted == ()
    assert result.rejected[0].kind == "no_such_target"
    assert result.rejected[0].reason == "unit 1: target 4 does not exist (enemy has 1)"


def test_attack_on_a_dead_enemy_is_rejected() -> None:
    state = _state(_unit(2, 1), _unit(1, 2, men=0))
    attack = AttackIntent(unit=1, target=2)
    result = _check([attack], state)
    assert result.rejected[0].kind == "target_dead"
    assert result.rejected[0].reason == "unit 1: target 2 is dead"


def test_attack_on_a_shattered_enemy_is_rejected() -> None:
    state = _state(_unit(2, 1), _unit(1, 2, men=40, shattered=True))
    attack = AttackIntent(unit=1, target=2)
    result = _check([attack], state)
    assert result.rejected[0].kind == "target_shattered"
    assert result.rejected[0].reason == "unit 1: target 2 is shattered"


def test_a_move_on_the_map_is_accepted() -> None:
    state = _state(_unit(2, 1), _unit(2, 2), _unit(2, 3))
    orders = [
        MoveIntent(unit=1, x=1500, z=-1500, angle=0, width=10),
        MoveIntent(unit=2, x=0, z=0, angle=90, width=400),
        MoveIntent(unit=3, x=10, z=-20),
    ]
    result = _check(orders, state)
    assert result.accepted == tuple(orders)
    assert result.rejected == ()


def test_a_move_off_the_map_is_rejected() -> None:
    state = _state(_unit(2, 1), _unit(2, 2), _unit(2, 3), _unit(2, 4))
    orders = [
        MoveIntent(unit=1, x=1501, z=0),
        MoveIntent(unit=2, x=0, z=-1501),
        MoveIntent(unit=3, x=1600, z=-1700),
        MoveIntent(unit=4, x=1500.5, z=0),
    ]
    result = _check(orders, state)
    assert result.accepted == ()
    assert [item.kind for item in result.rejected] == ["off_map"] * 4
    assert result.rejected[0].reason == "unit 1: x 1501 is more than 1500 m from the map centre"
    assert result.rejected[1].reason == "unit 2: z -1501 is more than 1500 m from the map centre"
    assert result.rejected[2].reason == (
        "unit 3: (1600, -1700) is more than 1500 m from the map centre"
    )
    assert result.rejected[3].reason == "unit 4: x 1500.5 is more than 1500 m from the map centre"


def test_max_coord_is_a_setting() -> None:
    inside = MoveIntent(unit=1, x=100, z=-100)
    outside = MoveIntent(unit=1, x=101, z=0)
    assert _check([inside], max_coord=100).accepted == (inside,)
    result = _check([outside], max_coord=100)
    assert result.rejected[0].kind == "off_map"
    assert result.rejected[0].reason == "unit 1: x 101 is more than 100 m from the map centre"


def test_a_line_width_from_10_to_400_is_accepted() -> None:
    state = _state(_unit(2, 1), _unit(2, 2))
    orders = [
        MoveIntent(unit=1, x=0, z=0, angle=0, width=10),
        MoveIntent(unit=2, x=0, z=0, angle=0, width=400),
    ]
    result = _check(orders, state)
    assert result.accepted == tuple(orders)


def test_a_line_width_outside_10_to_400_is_rejected() -> None:
    state = _state(_unit(2, 1), _unit(2, 2))
    orders = [
        MoveIntent(unit=1, x=0, z=0, angle=0, width=9),
        MoveIntent(unit=2, x=0, z=0, angle=0, width=401),
    ]
    result = _check(orders, state)
    assert [item.kind for item in result.rejected] == ["bad_width", "bad_width"]
    assert result.rejected[0].reason == "unit 1: width 9 is outside 10 to 400 m"
    assert result.rejected[1].reason == "unit 2: width 401 is outside 10 to 400 m"


def test_other_orders_may_share_a_batch_with_one_move() -> None:
    state = _state(_unit(2, 1), _unit(2, 2))
    orders = [
        MoveIntent(unit=1, x=1, z=2),
        ToggleIntent(action="skirmish", unit=1, on=True),
        AbilityIntent(unit=1, name="square_formation"),
        CameraIntent(unit=1),
        MoveIntent(unit=2, x=3, z=4),
    ]
    result = _check(orders, state)
    assert result.accepted == tuple(orders)
    assert result.rejected == ()


@pytest.mark.parametrize(
    "second",
    [
        MoveIntent(unit=1, x=5, z=5),
        HaltIntent(unit=1),
        AttackIntent(unit=1, target=1),
        ReleaseIntent(unit=1),
    ],
)
def test_a_second_movement_order_for_the_same_unit_is_rejected(second: OrderIntent) -> None:
    first = MoveIntent(unit=1, x=1, z=2)
    result = _check([first, second])
    assert result.accepted == (first,)
    assert result.rejected[0].kind == "second_movement"
    assert result.rejected[0].reason == "unit 1: already has a movement order"


def test_a_line_order_is_rejected_until_it_is_expanded() -> None:
    line = LineIntent(z=200)
    result = _check([line])
    assert result.accepted == ()
    assert result.rejected[0].kind == "line"
    assert result.rejected[0].reason == "line is expanded into moves"


def test_a_rejected_move_does_not_use_up_the_movement_order() -> None:
    off_map = MoveIntent(unit=1, x=2000, z=0)
    halt = HaltIntent(unit=1)
    result = _check([off_map, halt])
    assert result.accepted == (halt,)
    assert result.rejected[0].kind == "off_map"


def test_thirty_orders_are_accepted() -> None:
    orders = [CameraIntent(unit=1) for _ in range(30)]
    result = _check(orders)
    assert result.accepted == tuple(orders)
    assert result.rejected == ()


def test_a_wing_cannot_order_a_unit_another_wing_owns() -> None:
    state = _state(_unit(2, 7), _unit(2, 1))
    theirs = MoveIntent(unit=7, x=1, z=2)
    result = OrderValidator().validate(
        state, 2, [theirs], owner="left", owners={7: "right", 1: "left"}
    )
    assert result.accepted == ()
    assert result.rejected[0].reason == "unit 7: owned by wing right"
    assert result.rejected[0].kind == "not_owner"


def test_the_general_may_order_a_unit_a_wing_owns() -> None:
    state = _state(_unit(2, 7))
    move = MoveIntent(unit=7, x=1, z=2)
    result = OrderValidator().validate(state, 2, [move], owners={7: "right"})
    assert result.accepted == (move,)
    named = OrderValidator().validate(state, 2, [move], owner="general", owners={7: "right"})
    assert named.accepted == (move,)


def test_a_unit_with_no_wing_belongs_to_the_general() -> None:
    state = _state(_unit(2, 7), _unit(2, 1))
    move = MoveIntent(unit=7, x=1, z=2)
    missing = MoveIntent(unit=9, x=0, z=0)
    result = OrderValidator().validate(state, 2, [move, missing], owner="left", owners={1: "left"})
    assert result.rejected[0].reason == "unit 7: owned by the general"
    assert result.rejected[1].kind == "no_such_unit"


def test_orders_past_thirty_are_rejected() -> None:
    orders = [CameraIntent(unit=1) for _ in range(31)]
    orders.append(MoveIntent(unit=99, x=0, z=0))
    result = _check(orders)
    assert result.accepted == tuple(orders[:30])
    assert [item.kind for item in result.rejected] == ["too_many", "too_many"]
    assert result.rejected[0].reason == "more than 30 orders"
    assert result.rejected[1].intent == orders[31]


def _placed(
    alliance: int,
    index: int,
    x: float,
    z: float,
    kind: UnitType,
    *,
    men: int = 100,
    routing: bool = False,
    shattered: bool = False,
) -> Unit:
    return Unit(
        alliance=alliance,
        army=1,
        index=index,
        x=x,
        z=z,
        men=men,
        type=kind,
        routing=routing,
        shattered=shattered,
    )


def _gun_line(*, gun_z: float = -80.0, infantry: bool = True, enemy: bool = True) -> BattleState:
    units = [_placed(2, 2, 0, gun_z, UnitType.art)]
    if infantry:
        units.extend(
            [
                _placed(2, 1, -40, 0, UnitType.inf),
                _placed(2, 3, 40, 0, UnitType.inf),
            ]
        )
    if enemy:
        units.append(_placed(1, 1, 0, 400, UnitType.inf))
    return _state(*units)


def test_a_gun_move_behind_the_line_is_accepted() -> None:
    move = MoveIntent(unit=2, x=0, z=-80)
    result = _check([move], _gun_line())
    assert result.accepted == (move,)
    assert result.rejected == ()


def test_a_gun_move_level_or_ahead_of_the_line_is_rejected() -> None:
    state = _gun_line()
    level = MoveIntent(unit=2, x=0, z=0)
    ahead = MoveIntent(unit=2, x=0, z=40)
    for move in (level, ahead):
        result = _check([move], state)
        assert result.accepted == ()
        assert result.rejected[0].kind == "gun_forward"
        assert result.rejected[0].reason == (
            "unit 2 (gun): target is level with or ahead of our infantry; "
            "keep guns 80 to 100 m behind the line"
        )


def test_infantry_moves_are_not_held_behind_the_line() -> None:
    move = MoveIntent(unit=1, x=0, z=80)
    result = _check([move], _gun_line())
    assert result.accepted == (move,)


def test_a_gun_already_ahead_can_be_ordered_back() -> None:
    move = MoveIntent(unit=2, x=0, z=-80)
    result = _check([move], _gun_line(gun_z=50))
    assert result.accepted == (move,)


def test_gun_forward_is_skipped_without_infantry_or_an_enemy() -> None:
    move = MoveIntent(unit=2, x=0, z=40)
    no_infantry = _check([move], _gun_line(infantry=False))
    no_enemy = _check([move], _gun_line(enemy=False))
    assert no_infantry.accepted == (move,)
    assert no_enemy.accepted == (move,)


def test_unlimber_and_fire_orders_are_not_gun_forward() -> None:
    state = _gun_line(gun_z=40)
    orders = [
        AbilityIntent(unit=2, name="unlimber"),
        ToggleIntent(action="fire_at_will", unit=2, on=True),
        HaltIntent(unit=2),
    ]
    result = _check(orders, state)
    assert result.accepted == tuple(orders)
    assert result.rejected == ()


def _general_line(
    *,
    general_z: float = -120.0,
    infantry: bool = True,
    enemy: bool = True,
) -> BattleState:
    units = [_placed(2, 1, 0, general_z, UnitType.cav)]
    if infantry:
        units.extend(
            [
                _placed(2, 2, -40, 0, UnitType.inf),
                _placed(2, 3, 40, 0, UnitType.inf),
            ]
        )
    else:
        units.append(_placed(2, 2, 0, 0, UnitType.art))
    if enemy:
        units.append(_placed(1, 1, 0, 400, UnitType.inf))
    return _state(*units)


def test_the_general_may_not_attack() -> None:
    attack = AttackIntent(unit=1, target=1)
    result = _check([attack], _general_line())
    assert result.accepted == ()
    assert result.rejected[0].kind == "general_exposed"
    assert result.rejected[0].reason == "the general never attacks: if he dies the army routs"


def test_a_general_move_50_m_behind_the_line_is_rejected() -> None:
    move = MoveIntent(unit=1, x=0, z=-50)
    result = _check([move], _general_line())
    assert result.accepted == ()
    assert result.rejected[0].kind == "general_exposed"
    assert result.rejected[0].reason == "the general never attacks: if he dies the army routs"


def test_a_general_move_100_m_behind_the_line_is_accepted() -> None:
    move = MoveIntent(unit=1, x=0, z=-100)
    result = _check([move], _general_line())
    assert result.accepted == (move,)
    assert result.rejected == ()


def test_a_retreating_general_move_is_accepted_when_already_at_the_front() -> None:
    move = MoveIntent(unit=1, x=0, z=-50)
    result = _check([move], _general_line(general_z=0))
    assert result.accepted == (move,)
    assert result.rejected == ()


def _square_hold(
    cavalry_x: float | None,
    *,
    men: int = 100,
    routing: bool = False,
    shattered: bool = False,
) -> BattleState:
    units = [_placed(2, 5, 0, 0, UnitType.inf)]
    if cavalry_x is None:
        units.append(_placed(1, 1, 0, 400, UnitType.inf))
    else:
        units.append(
            _placed(
                1,
                2,
                cavalry_x,
                0,
                UnitType.cav,
                men=men,
                routing=routing,
                shattered=shattered,
            )
        )
        units.append(_placed(1, 1, 0, 400, UnitType.inf))
    return _state(*units)


def test_a_move_on_a_squared_unit_is_rejected_when_cavalry_is_300_m_away() -> None:
    move = MoveIntent(unit=5, x=10, z=20)
    result = OrderValidator().validate(_square_hold(300), 2, [move], squared={5})
    assert result.accepted == ()
    assert result.rejected[0].kind == "in_square"
    assert result.rejected[0].reason == "unit 5 is in square with enemy cavalry 300 m away"


def test_an_attack_on_a_squared_unit_is_rejected_when_cavalry_is_close() -> None:
    attack = AttackIntent(unit=5, target=1)
    result = OrderValidator().validate(_square_hold(300), 2, [attack], squared={5})
    assert result.accepted == ()
    assert result.rejected[0].kind == "in_square"


def test_a_move_on_a_squared_unit_passes_when_cavalry_is_400_m_away() -> None:
    move = MoveIntent(unit=5, x=10, z=20)
    result = OrderValidator().validate(_square_hold(400), 2, [move], squared={5})
    assert result.accepted == (move,)
    assert result.rejected == ()


def test_a_move_on_a_squared_unit_passes_when_there_is_no_cavalry() -> None:
    move = MoveIntent(unit=5, x=10, z=20)
    result = OrderValidator().validate(_square_hold(None), 2, [move], squared={5})
    assert result.accepted == (move,)
    assert result.rejected == ()


def test_halt_on_a_squared_unit_is_allowed_when_cavalry_is_close() -> None:
    halt = HaltIntent(unit=5)
    result = OrderValidator().validate(_square_hold(300), 2, [halt], squared={5})
    assert result.accepted == (halt,)
    assert result.rejected == ()


def test_cavalry_under_25_men_does_not_hold_a_square() -> None:
    move = MoveIntent(unit=5, x=10, z=20)
    result = OrderValidator().validate(_square_hold(300, men=24), 2, [move], squared={5})
    assert result.accepted == (move,)
    assert result.rejected == ()


def test_routing_cavalry_does_not_hold_a_square() -> None:
    move = MoveIntent(unit=5, x=10, z=20)
    result = OrderValidator().validate(
        _square_hold(300, men=40, routing=True), 2, [move], squared={5}
    )
    assert result.accepted == (move,)
    assert result.rejected == ()


def test_shattered_cavalry_does_not_hold_a_square() -> None:
    move = MoveIntent(unit=5, x=10, z=20)
    result = OrderValidator().validate(
        _square_hold(300, men=40, shattered=True), 2, [move], squared={5}
    )
    assert result.accepted == (move,)
    assert result.rejected == ()


def test_halt_and_release_are_accepted_for_the_general() -> None:
    halt = HaltIntent(unit=1)
    release = ReleaseIntent(unit=1)
    halt_result = _check([halt], _general_line(general_z=0))
    release_result = _check([release], _general_line(general_z=0))
    assert halt_result.accepted == (halt,)
    assert release_result.accepted == (release,)


def test_other_units_are_not_held_as_the_general() -> None:
    state = _general_line()
    infantry_move = MoveIntent(unit=2, x=0, z=80)
    infantry_attack = AttackIntent(unit=3, target=1)
    result = _check([infantry_move, infantry_attack], state)
    assert result.accepted == (infantry_move, infantry_attack)
    assert result.rejected == ()


def test_general_moves_are_accepted_without_infantry_or_an_enemy() -> None:
    move = MoveIntent(unit=1, x=0, z=40)
    no_infantry = _check([move], _general_line(infantry=False))
    no_enemy = _check([move], _general_line(enemy=False))
    assert no_infantry.accepted == (move,)
    assert no_enemy.accepted == (move,)


def test_abilities_and_camera_are_accepted_for_the_general() -> None:
    state = _general_line(general_z=0)
    orders = [
        AbilityIntent(unit=1, name="rally"),
        CameraIntent(unit=1),
    ]
    result = _check(orders, state)
    assert result.accepted == tuple(orders)
    assert result.rejected == ()


def _group(**overrides: object) -> GroupMoveIntent:
    data: dict[str, object] = {
        "units": [1, 2],
        "x": 0,
        "z": 0,
        "angle": 0,
        "width": 80,
        "run": False,
    }
    data.update(overrides)
    return GroupMoveIntent.model_validate(data)


def test_a_good_group_move_is_accepted() -> None:
    state = _state(_unit(2, 1), _unit(2, 2), _unit(1, 1, men=80))
    order = _group()
    result = _check([order], state)
    assert result.accepted == (order,)
    assert result.rejected == ()


def test_group_move_rejects_unknown_dead_and_enemy_units() -> None:
    state = _state(_unit(2, 1), _unit(2, 2, men=0), _unit(1, 4, men=80))
    unknown = _check([_group(units=[1, 9])], state)
    dead = _check([_group(units=[1, 2])], state)
    enemy = _check([_group(units=[1, 4])], state)
    assert unknown.rejected[0].kind == "no_such_unit"
    assert dead.rejected[0].kind == "dead"
    assert enemy.rejected[0].kind == "no_such_unit"


def test_group_move_counts_as_each_units_movement_order() -> None:
    state = _state(_unit(2, 1), _unit(2, 2), _unit(1, 1, men=80))
    group = _group()
    later = MoveIntent(unit=2, x=10, z=0)
    result = _check([group, later], state)
    assert result.accepted == (group,)
    assert result.rejected[0].kind == "second_movement"
    assert result.rejected[0].reason == "unit 2: already has a movement order"


def test_group_move_uses_the_same_map_and_width_checks_as_move() -> None:
    state = _state(_unit(2, 1), _unit(2, 2), _unit(1, 1, men=80))
    off_map = _check([_group(x=2000)], state)
    bad_width = _check([_group(width=5)], state)
    assert off_map.rejected[0].kind == "off_map"
    assert bad_width.rejected[0].kind == "bad_width"
