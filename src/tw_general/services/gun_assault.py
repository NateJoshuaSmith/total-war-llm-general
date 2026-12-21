"""Send infantry and spare cavalry at enemy guns once their infantry is gone."""

from collections.abc import Collection, MutableMapping

from tw_general.models.battle_state import BattleState, Unit, UnitType
from tw_general.models.decision import AttackIntent
from tw_general.services.report import distance

GUN_ASSAULT_MARK = "gun-assault"
RESEND_S = 30.0


class GunAssaultTrack:
    """Per-unit memory kept on the commander, like the cavalry resend."""

    def __init__(self) -> None:
        self.target: int | None = None
        self.last_target: int | None = None
        self.last_order_s: float | None = None


def gun_assault_orders(
    state: BattleState,
    our_alliance: int,
    *,
    ordered: Collection[int] = (),
    owned: Collection[int] | None = None,
    squared: Collection[int] = (),
    memory: MutableMapping[int, GunAssaultTrack] | None = None,
    now_s: float = 0.0,
) -> tuple[list[AttackIntent], set[int]]:
    """Attack the nearest living enemy gun, and name units later steps must leave alone.

    The assault runs only when no enemy infantry is left that is living, not
    routing and not shattered, and the enemy still has a living gun. Line
    infantry, the reserve and light infantry all count as infantry. Spare
    cavalry is every living cavalry unit except the general (unit 1). A unit
    the general already gave a move, attack, halt or release, a unit owned by
    a wing, and a unit in square are left out. An attack is sent again only
    when the target gun changes or 30 s of battle time have passed.
    """
    tracks = {} if memory is None else memory
    guns = _enemy_guns(state, our_alliance)
    if not guns or _enemy_infantry_left(state, our_alliance):
        return [], set()
    busy = set(ordered)
    square = set(squared)
    allowed = None if owned is None else set(owned)
    orders: list[AttackIntent] = []
    holding: set[int] = set()
    for unit in _attackers(state, our_alliance):
        if unit.index in busy or unit.index in square:
            continue
        if allowed is not None and unit.index not in allowed:
            continue
        target = _nearest(unit, guns)
        track = tracks.setdefault(unit.index, GunAssaultTrack())
        track.target = target.index
        holding.add(unit.index)
        if not _should_send(track, now_s):
            continue
        _remember_sent(track, now_s)
        orders.append(AttackIntent(unit=unit.index, target=target.index, run=True))
    return orders, holding


def guns_report(state: BattleState, our_alliance: int) -> str | None:
    """The text after ``guns:`` while the assault is on, otherwise nothing."""
    guns = _enemy_guns(state, our_alliance)
    if not guns or _enemy_infantry_left(state, our_alliance):
        return None
    listed = ", ".join(f"a{gun.alliance}.1.{gun.index}" for gun in guns)
    return f"assault on {listed}"


def _should_send(track: GunAssaultTrack, now_s: float) -> bool:
    if track.last_order_s is None:
        return True
    if track.target != track.last_target:
        return True
    return now_s - track.last_order_s > RESEND_S


def _remember_sent(track: GunAssaultTrack, now_s: float) -> None:
    track.last_target = track.target
    track.last_order_s = now_s


def _nearest(unit: Unit, guns: list[Unit]) -> Unit:
    return min(guns, key=lambda gun: (distance(unit.x, unit.z, gun.x, gun.z), gun.index))


def _enemy_infantry_left(state: BattleState, our_alliance: int) -> bool:
    return any(_blocks_assault(unit, our_alliance) for unit in state.units)


def _blocks_assault(unit: Unit, our_alliance: int) -> bool:
    return (
        unit.alliance != our_alliance
        and unit.army == 1
        and unit.type is UnitType.inf
        and unit.men > 0
        and not unit.gone
        and unit.routing is not True
        and not unit.shattered
    )


def _enemy_guns(state: BattleState, our_alliance: int) -> list[Unit]:
    found: dict[tuple[int, int], Unit] = {}
    for unit in state.units:
        if unit.alliance == our_alliance or unit.army != 1:
            continue
        if unit.type is not UnitType.art or unit.men <= 0 or unit.gone:
            continue
        found[(unit.alliance, unit.index)] = unit
    return [found[key] for key in sorted(found)]


def _attackers(state: BattleState, our_alliance: int) -> list[Unit]:
    found: dict[int, Unit] = {}
    for unit in state.units:
        if unit.alliance != our_alliance or unit.army != 1:
            continue
        if unit.index in found or not _can_assault(unit):
            continue
        found[unit.index] = unit
    return [found[index] for index in sorted(found)]


def _can_assault(unit: Unit) -> bool:
    if unit.index == 1 or unit.type not in (UnitType.inf, UnitType.cav):
        return False
    if unit.gone or unit.men <= 0 or unit.routing or unit.shattered:
        return False
    return True
