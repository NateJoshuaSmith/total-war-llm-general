from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.services.opportunities import (
    CAVALRY_FREE_M,
    FLANK_NEAR_M,
    FLANK_OPEN_M,
    GUN_GUARD_M,
    GUN_LINE_SLACK_M,
    opportunities,
    opportunities_line,
)
from tw_general.services.situation import situation_line


def _unit(
    alliance: int,
    index: int,
    x: float,
    z: float,
    *,
    kind: UnitType = UnitType.inf,
    men: int = 100,
    bearing: float | None = 0.0,
    routing: bool = False,
) -> Unit:
    return Unit(
        alliance=alliance,
        army=1,
        index=index,
        x=x,
        z=z,
        men=men,
        initial_men=100,
        type=kind,
        bearing=bearing,
        routing=routing,
    )


def _state(*units: Unit, tick: int = 1) -> BattleState:
    return BattleState(tick=tick, units=list(units))


def test_unguarded_gun_on_and_off_just_past_the_limit() -> None:
    gun = _unit(1, 6, 0, 0, kind=UnitType.art)
    far = _unit(1, 3, GUN_GUARD_M + 0.1, 0)
    near = _unit(1, 3, GUN_GUARD_M, 0)
    ours = _unit(2, 3, 0, 400)
    on = opportunities(_state(ours, gun, far), 2)
    off = opportunities(_state(ours, gun, near), 2)
    assert any("a1.1.6 unguarded" in line and "line_attack a1.1.6" in line for line in on)
    assert not any("unguarded" in line for line in off)
    assert GUN_GUARD_M == 150.0
    assert GUN_LINE_SLACK_M == 100.0


def test_gun_with_cavalry_beside_it_gives_no_opening() -> None:
    gun = _unit(1, 6, 0, 0, kind=UnitType.art)
    horse = _unit(1, 2, 40, 0, kind=UnitType.cav)
    ours = _unit(2, 3, 0, 200)
    found = opportunities(_state(ours, gun, horse), 2)
    assert not any("unguarded" in line for line in found)


def test_far_flank_gun_gives_no_opening() -> None:
    ours = _unit(2, 3, 0, 200)
    infantry = _unit(1, 7, 0, 0)
    gun = _unit(1, 6, -300, 0, kind=UnitType.art)
    found = opportunities(_state(ours, infantry, gun), 2)
    assert not any("unguarded" in line for line in found)


def test_close_alone_gun_still_gives_an_opening() -> None:
    ours = _unit(2, 3, 0, 200)
    infantry = _unit(1, 7, 0, 0)
    gun = _unit(1, 6, 0, 160, kind=UnitType.art)
    found = opportunities(_state(ours, infantry, gun), 2)
    assert any("a1.1.6 unguarded" in line and "line_attack a1.1.6" in line for line in found)


def test_wavering_on_and_off_just_past_the_limit() -> None:
    ours = _unit(2, 3, 0, 0)
    now = _unit(1, 3, 0, 400, men=70)
    history = [(1, {(1, 1, 3): 100})]
    on = opportunities(_state(ours, now, tick=21), 2, history)
    barely = _unit(1, 3, 0, 400, men=71)
    off = opportunities(_state(ours, barely, tick=21), 2, history)
    early = opportunities(_state(ours, now, tick=20), 2, history)
    assert any("a1.1.3 wavering" in line and "line_attack a1.1.3" in line for line in on)
    assert not any("wavering" in line for line in off)
    assert not any("wavering" in line for line in early)


def test_open_flank_on_and_off_just_past_the_limit() -> None:
    enemy = _unit(1, 5, 0, 0, bearing=0.0)
    # bearing 0 faces +z. Right is +x, left is -x.
    clear_right = _unit(2, 3, FLANK_OPEN_M + 0.1, 0)
    clear_left = _unit(2, 4, -(FLANK_OPEN_M + 0.1), 0)
    close_right = _unit(2, 3, FLANK_OPEN_M, 0)
    close_left = _unit(2, 4, -FLANK_OPEN_M, 0)
    on = opportunities(_state(clear_right, clear_left, enemy), 2)
    off = opportunities(_state(close_right, close_left, enemy), 2)
    assert any("flank" in line and "open" in line for line in on)
    assert not any("flank" in line for line in off)


def test_no_flank_line_when_the_armies_are_far_apart() -> None:
    ours = _unit(2, 3, 0, 600)
    enemy = _unit(1, 5, 0, 0, bearing=0.0)
    found = opportunities(_state(ours, enemy), 2)
    assert not any("flank" in line for line in found)


def test_no_flank_line_for_a_unit_in_the_middle_of_their_line() -> None:
    left = _unit(1, 3, -80, 0, bearing=0.0)
    middle = _unit(1, 4, 0, 0, bearing=0.0)
    right = _unit(1, 5, 80, 0, bearing=0.0)
    # Cover both outer flanks, and stand in front so our infantry is within 300 m.
    cover_left = _unit(2, 3, -80 - (FLANK_OPEN_M - 10), 0)
    cover_right = _unit(2, 4, 80 + (FLANK_OPEN_M - 10), 0)
    in_front = _unit(2, 5, 0, 150)
    found = opportunities(_state(cover_left, cover_right, in_front, left, middle, right), 2)
    assert not any("flank" in line for line in found)
    assert FLANK_NEAR_M == 300.0


def test_free_cavalry_on_and_off_just_past_the_limit() -> None:
    general = _unit(2, 1, 0, 0, kind=UnitType.cav)
    spare = _unit(2, 8, 40, 0, kind=UnitType.cav)
    far = _unit(1, 2, 40, CAVALRY_FREE_M + 0.1, kind=UnitType.cav)
    near = _unit(1, 2, 40, CAVALRY_FREE_M, kind=UnitType.cav)
    on = opportunities(_state(general, spare, far), 2)
    off = opportunities(_state(general, spare, near), 2)
    assert any("our cavalry a2.1.8 free" in line for line in on)
    assert not any("a2.1.1 free" in line for line in on)
    assert not any("free" in line for line in off)


def test_at_most_three_opportunities_and_none_when_empty() -> None:
    ours = _unit(2, 3, 0, 250)
    spare = _unit(2, 8, 80, 250, kind=UnitType.cav)
    gun = _unit(1, 6, -200, 0, kind=UnitType.art)
    weak = _unit(1, 3, 40, 0, men=70)
    flank = _unit(1, 5, 200, 0)
    history = [(1, {(1, 1, 3): 100, (1, 1, 5): 100, (1, 1, 6): 100})]
    found = opportunities(_state(ours, spare, gun, weak, flank, tick=21), 2, history)
    assert len(found) == 3
    line = opportunities_line(_state(ours, spare, gun, weak, flank, tick=21), 2, history)
    assert line is not None
    assert line.startswith("opportunities: ")
    empty = opportunities_line(_state(_unit(2, 1, 0, 0, kind=UnitType.cav)), 2)
    assert empty is None


def test_two_openings_when_the_situation_line_is_long() -> None:
    ours = _unit(2, 3, 0, 250)
    spare = _unit(2, 8, 80, 250, kind=UnitType.cav)
    gun = _unit(1, 6, -200, 0, kind=UnitType.art)
    weak = _unit(1, 3, 40, 0, men=70)
    flank = _unit(1, 5, 200, 0)
    history = [(1, {(1, 1, 3): 100, (1, 1, 5): 100, (1, 1, 6): 100})]
    state = _state(ours, spare, gun, weak, flank, tick=21)
    situation = situation_line(state, 2, our_side=0, timeout_winner=0)
    found = opportunities(state, 2, history, situation=situation)
    assert len(found) == 2
    line = opportunities_line(state, 2, history, situation=situation)
    assert line is not None
    assert len(situation) + 1 + len(line) <= 220
