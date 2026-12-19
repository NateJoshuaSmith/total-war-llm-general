from tw_general.models.battle_state import BattleState, Unit


def battle_over(state: BattleState) -> bool:
    """True when every unit on one alliance is routing, shattered, or has no men left."""
    return bool(beaten_alliances(state))


def beaten_alliances(state: BattleState) -> set[int]:
    """Alliances whose every unit is routing, shattered, or has no men left."""
    sides: dict[int, list[Unit]] = {}
    for unit in state.units:
        sides.setdefault(unit.alliance, []).append(unit)
    return {
        alliance
        for alliance, units in sides.items()
        if units and all(_finished(unit) for unit in units)
    }


def _finished(unit: Unit) -> bool:
    return unit.gone or unit.men <= 0 or unit.routing is True or unit.shattered is True
