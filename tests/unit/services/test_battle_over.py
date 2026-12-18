from tw_general.models.battle_state import BattleState, Unit
from tw_general.services.battle_over import battle_over


def _unit(
    alliance: int,
    index: int,
    *,
    army: int = 1,
    men: int = 100,
    routing: bool = False,
    shattered: bool = False,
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
    )


def test_one_side_wiped_out_ends_the_battle() -> None:
    state = BattleState(
        tick=1,
        units=[
            _unit(1, 1, men=0),
            _unit(1, 2, routing=True),
            _unit(1, 3, men=40, shattered=True),
            _unit(2, 1),
        ],
    )
    assert battle_over(state)


def test_a_side_with_one_unit_still_fighting_is_not_over() -> None:
    state = BattleState(
        tick=1,
        units=[_unit(1, 1, men=0), _unit(1, 2), _unit(2, 1, routing=True), _unit(2, 2)],
    )
    assert not battle_over(state)


def test_unknown_flags_with_men_still_count_as_fighting() -> None:
    living = Unit(
        alliance=1,
        army=1,
        index=1,
        x=0.0,
        z=0.0,
        men=10,
        routing=None,
        shattered=None,
    )
    state = BattleState(tick=1, units=[living, _unit(2, 1)])
    assert not battle_over(state)


def test_an_empty_state_is_not_over() -> None:
    assert not battle_over(BattleState(tick=1, units=[]))


def test_a_second_army_still_fighting_keeps_its_side_in() -> None:
    state = BattleState(
        tick=1,
        units=[_unit(1, 1, men=0), _unit(1, 1, army=2), _unit(2, 1)],
    )
    assert not battle_over(state)
