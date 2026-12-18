from tw_general.models.battle_state import BattleState, Unit


def battle_over(state: BattleState) -> bool:
    """True when every unit on one alliance is routing, shattered, or has no men left."""
    sides: dict[int, list[Unit]] = {}
    for unit in state.units:
        sides.setdefault(unit.alliance, []).append(unit)
    return any(units and all(_finished(unit) for unit in units) for units in sides.values())


def _finished(unit: Unit) -> bool:
    return unit.men <= 0 or unit.routing is True or unit.shattered is True
