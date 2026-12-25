import math
from collections.abc import Callable, Collection

from tw_general.models.battle_state import BattleState, Reflex, ReflexKind, Unit, UnitType
from tw_general.services.unit_abilities import AbilityBook

# Shots still left. Line infantry usually start near 10, so 3 means nearly empty.
AMMO_LOW_AT = 3
WITHIN_METERS = 150
CAVALRY_THREAT_METERS = 300
WEAK_BELOW_PERCENT = 50
FRONT_WITHIN_DEGREES = 45.0
REAR_BEYOND_DEGREES = 135.0
FLANKED_LIMIT = 8
CHANGE_MOVE_M = 10.0
CHANGE_MEN_FRACTION = 0.05
FULL_REPORT_EVERY = 5
IDLE_AFTER_TICKS = 20
IDLE_ENEMY_M = 500.0
GUNS_THREAT_METERS = 250
WINNING_ABOVE = 1.15
LOSING_BELOW = 0.85

_COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
# atan2 can fall a hair short of an exact boundary (202.5 came back as 202.49999999999997).
_BOUNDARY_SLOP_DEGREES = 1e-8


def distance(x1: float, z1: float, x2: float, z2: float) -> float:
    return math.hypot(x2 - x1, z2 - z1)


def direction(dx: float, dz: float) -> str:
    # dx is east, dz is north. An exact boundary belongs to the clockwise side.
    if dx == 0.0 and dz == 0.0:
        return "-"
    degrees = math.degrees(math.atan2(dx, dz))
    if degrees < 0.0:
        degrees += 360.0
    sector = math.floor((degrees + 22.5 + _BOUNDARY_SLOP_DEGREES) / 45.0)
    return _COMPASS[sector % 8]


def facing_side(bearing: float, dx: float, dz: float) -> str:
    """Where (dx, dz) lies relative to a unit facing ``bearing`` degrees.

    0 faces +z and bearings turn clockwise. Front is within 45° of facing,
    rear is more than 135°, and the rest is left or right.
    """
    if dx == 0.0 and dz == 0.0:
        return "front"
    world = math.degrees(math.atan2(dx, dz))
    if world < 0.0:
        world += 360.0
    relative = (world - bearing) % 360.0
    off = relative if relative <= 180.0 else 360.0 - relative
    if off <= FRONT_WITHIN_DEGREES + _BOUNDARY_SLOP_DEGREES:
        return "front"
    if off > REAR_BEYOND_DEGREES + _BOUNDARY_SLOP_DEGREES:
        return "rear"
    if relative < 180.0:
        return "right"
    return "left"


def build_report(
    state: BattleState,
    our_alliance: int = 2,
    abilities: AbilityBook | None = None,
    *,
    only_units: Collection[int] | None = None,
    include_enemies: bool = True,
    idle: Collection[str] | None = None,
    battle: str | None = None,
    cavalry: str = "none",
    guns: str | None = None,
    join: str | None = None,
    advance: str | None = None,
    line: str | None = None,
    enemy_front: str | None = None,
    situation: str | None = None,
    opportunities: str | None = None,
) -> str:
    """The battlefield report. ``only_units`` keeps those of our army-1 indexes.

    ``include_enemies`` false leaves out the enemy block. Near, within 150 m and
    cavalry still use the enemy. Defaults match the full report.
    ``idle`` is the ids of our infantry and guns that have stood unused.
    ``battle`` is ``winning``, ``losing`` or ``even``. Left out, the word is
    taken from this state alone, starting from ``even``.
    ``cavalry`` is the text after ``cavalry:``.
    ``guns`` is the text after ``guns:``. Left out, that line is absent.
    ``join`` is the text after ``join:``. Left out, that line is absent.
    ``advance`` is the text after ``advance:``. Left out, that line is absent.
    ``line`` is the text after ``line:``. Left out, that line is absent.
    ``enemy_front`` is the full ``enemy front:`` line. Left out, that line is absent.
    ``situation`` is the full situation line. Left out, that line is absent.
    ``opportunities`` is the full opportunities line. Left out, that line is absent.
    """
    ours = [unit for unit in state.units if unit.alliance == our_alliance]
    enemies = [unit for unit in state.units if unit.alliance != our_alliance]
    wanted = None if only_units is None else set(only_units)
    if wanted is not None:
        ours = [unit for unit in ours if unit.army == 1 and unit.index in wanted]
    ours_alive = [unit for unit in ours if _fighting(unit)]
    enemies_alive = [unit for unit in enemies if _fighting(unit)]

    lines = [_tick_line(state)]
    lines.append(_header(_ours_title(our_alliance), ours, ours_alive))
    lines.extend(_listed_our_line(unit, enemies_alive, abilities) for unit in _listed(ours))
    if include_enemies:
        lines.append(_header(_enemy_title(enemies), enemies, enemies_alive))
        lines.extend(_listed_enemy_line(unit) for unit in _listed(enemies))
    lines.append("within150: " + _ids(_within(ours_alive, enemies_alive, WITHIN_METERS)))
    lines.append("cav300: " + _ids(_cavalry_threats(ours_alive, enemies_alive)))
    lines.append("flanked: " + _flanked(ours_alive, enemies_alive))
    lines.append("cavalry: " + cavalry)
    lines.append("below50: " + _ids(_weak(ours_alive)))
    lines.append("idle: " + _ids(_idle_listed(ours, idle)))
    lines.append("guns_threat: " + _ids(_guns_under_threat(ours_alive, enemies_alive)))
    if guns is not None:
        lines.append("guns: " + guns)
    if join is not None:
        lines.append("join: " + join)
    if advance is not None:
        lines.append("advance: " + advance)
    if line is not None:
        lines.append("line: " + line)
    if enemy_front is not None:
        lines.append(enemy_front)
    lines.append(_battle_line(state, our_alliance, battle))
    if situation is not None:
        lines.append(situation)
    if opportunities is not None:
        lines.append(opportunities)
    if wanted is None:
        reflexes = state.reflexes
    else:
        reflexes = [reflex for reflex in state.reflexes if reflex.unit in wanted]
    lines.extend(_reflex_line(reflex) for reflex in reflexes)
    return "\n".join(lines) + "\n"


def label_report(report: str, kind: str) -> str:
    """Put ``report: full`` or ``report: changes since request N`` under the tick line."""
    first, sep, rest = report.partition("\n")
    if not sep:
        return f"{first}\n{kind}\n"
    return f"{first}\n{kind}\n{rest}"


def build_change_report(
    state: BattleState,
    previous: BattleState,
    our_alliance: int = 2,
    abilities: AbilityBook | None = None,
    *,
    only_units: Collection[int] | None = None,
    include_enemies: bool = True,
    squared: Collection[int] | None = None,
    previous_squared: Collection[int] | None = None,
    idle: Collection[str] | None = None,
    battle: str | None = None,
    cavalry: str = "none",
    guns: str | None = None,
    join: str | None = None,
    advance: str | None = None,
    line: str | None = None,
    enemy_front: str | None = None,
    situation: str | None = None,
    opportunities: str | None = None,
) -> str:
    """Unit lines only for units that moved, lost men, changed state, or matter now.

    The rest collapse to ``unchanged: ...`` (ours) and ``enemy unchanged: N units``.
    Summary lines stay the same as the full report. Idle units stay in full detail.
    Guns named on ``guns_threat`` stay in full detail too.
    """
    ours = [unit for unit in state.units if unit.alliance == our_alliance]
    enemies = [unit for unit in state.units if unit.alliance != our_alliance]
    wanted = None if only_units is None else set(only_units)
    if wanted is not None:
        ours = [unit for unit in ours if unit.army == 1 and unit.index in wanted]
    ours_alive = [unit for unit in ours if _fighting(unit)]
    enemies_alive = [unit for unit in enemies if _fighting(unit)]
    before = {_unit_key(unit): unit for unit in previous.units}
    now_square = set() if squared is None else set(squared)
    was_square = set() if previous_squared is None else set(previous_squared)
    matter = _matter_ids(ours_alive, enemies_alive)
    matter.update(_unit_id(unit) for unit in _idle_listed(ours, idle))
    matter.update(_unit_id(unit) for unit in _guns_under_threat(ours_alive, enemies_alive))

    lines = [_tick_line(state)]
    lines.append(_header(_ours_title(our_alliance), ours, ours_alive))
    our_lines, our_unchanged = _changed_lines(
        _listed(ours),
        before,
        matter,
        now_square,
        was_square,
        lambda unit: _listed_our_line(unit, enemies_alive, abilities),
        ours=True,
        our_alliance=our_alliance,
    )
    lines.extend(our_lines)
    lines.append("unchanged: " + (", ".join(our_unchanged) if our_unchanged else "none"))
    if include_enemies:
        lines.append(_header(_enemy_title(enemies), enemies, enemies_alive))
        enemy_lines, enemy_unchanged = _changed_lines(
            _listed(enemies),
            before,
            matter,
            now_square,
            was_square,
            _listed_enemy_line,
            ours=False,
            our_alliance=our_alliance,
        )
        lines.extend(enemy_lines)
        lines.append(f"enemy unchanged: {len(enemy_unchanged)} units")
    lines.append("within150: " + _ids(_within(ours_alive, enemies_alive, WITHIN_METERS)))
    lines.append("cav300: " + _ids(_cavalry_threats(ours_alive, enemies_alive)))
    lines.append("flanked: " + _flanked(ours_alive, enemies_alive))
    lines.append("cavalry: " + cavalry)
    lines.append("below50: " + _ids(_weak(ours_alive)))
    lines.append("idle: " + _ids(_idle_listed(ours, idle)))
    lines.append("guns_threat: " + _ids(_guns_under_threat(ours_alive, enemies_alive)))
    if guns is not None:
        lines.append("guns: " + guns)
    if join is not None:
        lines.append("join: " + join)
    if advance is not None:
        lines.append("advance: " + advance)
    if line is not None:
        lines.append("line: " + line)
    if enemy_front is not None:
        lines.append(enemy_front)
    lines.append(_battle_line(state, our_alliance, battle))
    if situation is not None:
        lines.append(situation)
    if opportunities is not None:
        lines.append(opportunities)
    if wanted is None:
        reflexes = state.reflexes
    else:
        reflexes = [reflex for reflex in state.reflexes if reflex.unit in wanted]
    lines.extend(_reflex_line(reflex) for reflex in reflexes)
    return "\n".join(lines) + "\n"


def wing_summary_line(
    state: BattleState,
    our_alliance: int,
    name: str,
    units: list[int],
    plan: str,
) -> str:
    """One line: a wing's strength, where its living units are, and its last plan."""
    owned = [
        unit
        for unit in state.units
        if unit.alliance == our_alliance and unit.army == 1 and unit.index in set(units)
    ]
    alive = [unit for unit in owned if _fighting(unit)]
    strength = _men(owned) if owned else "men 0/0"
    if alive:
        x = sum(unit.x for unit in alive) / len(alive)
        z = sum(unit.z for unit in alive) / len(alive)
        where = f"({_meters(x)},{_meters(z)})"
    else:
        where = "none"
    plan_text = plan if plan else "(none)"
    return f"{name}: {strength} at {where}; plan: {plan_text}"


def summarize_others(
    state: BattleState,
    our_alliance: int,
    *,
    skip: set[int],
    owner_of: Callable[[int], str],
) -> str:
    """One line per living unit outside this wing's own detail."""
    others = [
        unit
        for unit in state.units
        if _fighting(unit)
        and not (unit.alliance == our_alliance and unit.army == 1 and unit.index in skip)
    ]
    others.sort(
        key=lambda unit: (
            unit.alliance != our_alliance,
            unit.alliance,
            unit.army,
            unit.index,
        )
    )

    def label(unit: Unit) -> str:
        if unit.alliance != our_alliance:
            return "enemy"
        if unit.army != 1:
            return "general"
        owner = owner_of(unit.index)
        if owner == "general":
            return "general"
        return f"wing {owner}"

    if not others:
        return ""
    return "\n".join(f"{_body(unit)} {label(unit)}" for unit in others) + "\n"


def _reflex_line(reflex: Reflex) -> str:
    if reflex.action is ReflexKind.square:
        return f"unit {reflex.unit} formed square (reflex)"
    if reflex.action is ReflexKind.face:
        return f"unit {reflex.unit} turned to face (reflex)"
    return f"unit {reflex.unit} left square (reflex)"


def _tick_line(state: BattleState) -> str:
    line = f"tick {state.tick}"
    if state.skipped_lines:
        line += f" unreadable {state.skipped_lines}"
    return line


def _ours_title(our_alliance: int) -> str:
    return f"ours a{our_alliance}"


def _enemy_title(enemies: list[Unit]) -> str:
    alliances = sorted({unit.alliance for unit in enemies})
    if not alliances:
        return "enemy"
    return "enemy " + " ".join(f"a{alliance}" for alliance in alliances)


def _fighting(unit: Unit) -> bool:
    return unit.men > 0 and not unit.gone


def _listed(units: list[Unit]) -> list[Unit]:
    return [unit for unit in units if unit.gone or unit.men > 0]


def _header(title: str, units: list[Unit], alive: list[Unit]) -> str:
    skipped = len(units) - len(alive)
    return f"{title} {_men(units)} units {len(alive)} skipped {skipped}"


def _men(units: list[Unit]) -> str:
    present = [unit for unit in units if not unit.gone]
    now = sum(unit.men for unit in present)
    units = present
    known = [unit.initial_men for unit in units if unit.initial_men is not None]
    if len(known) == len(units):
        return f"men {now}/{sum(known)}"
    if not known:
        return f"men {now}/?"
    return f"men {now}/{sum(known)} unk {len(units) - len(known)}"


def _ids(units: list[Unit]) -> str:
    if not units:
        return "none"
    return " ".join(_unit_id(unit) for unit in units)


def _unit_id(unit: Unit) -> str:
    return f"a{unit.alliance}.{unit.army}.{unit.index}"


def _type_name(unit: Unit) -> str:
    if unit.type is None:
        return "?"
    return unit.type.value


def _percent(unit: Unit) -> int | None:
    initial = unit.initial_men
    if initial is None or initial <= 0:
        return None
    return (unit.men * 100 + initial // 2) // initial


def _strength(unit: Unit) -> str:
    percent = _percent(unit)
    if percent is None:
        return f"{unit.men} men"
    return f"{percent}%"


def _status(unit: Unit) -> str:
    if unit.gone:
        return "gone"
    parts: list[str] = []
    if unit.routing:
        parts.append("routing")
    if unit.shattered:
        parts.append("shattered")
    if unit.ammo is not None and unit.ammo <= AMMO_LOW_AT:
        parts.append("ammo-low")
    if not parts:
        return "ok"
    return " ".join(parts)


def _meters(value: float) -> int:
    if value >= 0:
        return math.floor(value + 0.5)
    return -math.floor(-value + 0.5)


def _our_unit_line(
    unit: Unit,
    enemies: list[Unit],
    abilities: AbilityBook | None,
) -> str:
    parts = [_body(unit)]
    if abilities is not None:
        parts.append(_ability_text(unit, abilities))
    parts.append(_near(unit, enemies))
    return " ".join(parts)


def _ability_text(unit: Unit, abilities: AbilityBook) -> str:
    offered = abilities.offered(unit.index)
    if offered is None:
        text = "abilities: unknown"
    elif not offered:
        text = "abilities: none"
    else:
        text = "abilities: " + ", ".join(offered)
    unavailable = abilities.unavailable(unit.index)
    if unavailable:
        text += " unavailable: " + ", ".join(unavailable)
    return text


def _gone_line(unit: Unit) -> str:
    return f"{_unit_id(unit)} {_type_name(unit)} gone"


def _listed_our_line(
    unit: Unit,
    enemies: list[Unit],
    abilities: AbilityBook | None,
) -> str:
    if unit.gone:
        return _gone_line(unit)
    return _our_unit_line(unit, enemies, abilities)


def _listed_enemy_line(unit: Unit) -> str:
    if unit.gone:
        return _gone_line(unit)
    return _enemy_unit_line(unit)


def _enemy_unit_line(unit: Unit) -> str:
    return _body(unit)


def _body(unit: Unit) -> str:
    place = f"({_meters(unit.x)},{_meters(unit.z)})"
    return f"{_unit_id(unit)} {_type_name(unit)} {_strength(unit)} {place} {_status(unit)}"


def _near(unit: Unit, enemies: list[Unit]) -> str:
    nearest = _nearest(unit, enemies)
    if nearest is None:
        return "near none"
    meters = _meters(distance(unit.x, unit.z, nearest.x, nearest.z))
    facing = direction(nearest.x - unit.x, nearest.z - unit.z)
    text = f"near {_unit_id(nearest)} {meters}m {facing}"
    if unit.bearing is None:
        return text
    side = facing_side(unit.bearing, nearest.x - unit.x, nearest.z - unit.z)
    return f"{text} (on {side})"


def _nearest(unit: Unit, enemies: list[Unit]) -> Unit | None:
    best: Unit | None = None
    best_key: tuple[float, int, int, int] | None = None
    for enemy in enemies:
        if enemy.routing is True:
            continue
        key = (
            distance(unit.x, unit.z, enemy.x, enemy.z),
            enemy.alliance,
            enemy.army,
            enemy.index,
        )
        if best_key is None or key < best_key:
            best_key = key
            best = enemy
    return best


def _within(units: list[Unit], others: list[Unit], limit: float) -> list[Unit]:
    return [unit for unit in units if _any_within(unit, others, limit)]


def _any_within(unit: Unit, others: list[Unit], limit: float) -> bool:
    return any(distance(unit.x, unit.z, other.x, other.z) <= limit for other in others)


def _flanked(ours: list[Unit], enemies: list[Unit]) -> str:
    threats: list[tuple[float, Unit, Unit, str]] = []
    for unit in ours:
        threat = flank_threat(unit, enemies)
        if threat is None:
            continue
        enemy, side, gap = threat
        threats.append((gap, unit, enemy, side))
    if not threats:
        return "none"
    threats.sort(key=lambda item: (item[0], item[1].alliance, item[1].army, item[1].index))
    shown = threats[:FLANKED_LIMIT]
    parts = [
        f"{_unit_id(unit)} {side} by {_unit_id(enemy)} {_meters(gap)}m"
        for gap, unit, enemy, side in shown
    ]
    extra = len(threats) - len(shown)
    if extra:
        parts.append(f"+{extra} more")
    return "; ".join(parts)


def flank_threat(unit: Unit, enemies: list[Unit]) -> tuple[Unit, str, float] | None:
    """Nearest fighting enemy within 150 m on this unit's left, right or rear."""
    if unit.bearing is None:
        return None
    nearest = _nearest(unit, enemies)
    if nearest is None:
        return None
    gap = distance(unit.x, unit.z, nearest.x, nearest.z)
    if gap > WITHIN_METERS:
        return None
    side = facing_side(unit.bearing, nearest.x - unit.x, nearest.z - unit.z)
    if side == "front":
        return None
    return nearest, side, gap


def _cavalry_threats(ours: list[Unit], enemies: list[Unit]) -> list[Unit]:
    cavalry = [unit for unit in enemies if unit.type is UnitType.cav]
    infantry = [unit for unit in ours if unit.type is UnitType.inf]
    return _within(infantry, cavalry, CAVALRY_THREAT_METERS)


def _guns_under_threat(ours: list[Unit], enemies: list[Unit]) -> list[Unit]:
    cavalry = [unit for unit in enemies if unit.type is UnitType.cav]
    guns = [unit for unit in ours if unit.type is UnitType.art]
    return _within(guns, cavalry, GUNS_THREAT_METERS)


def _living_men(state: BattleState, our_alliance: int) -> tuple[int, int]:
    ours = 0
    theirs = 0
    for unit in state.units:
        if not _fighting(unit):
            continue
        if unit.alliance == our_alliance:
            ours += unit.men
        else:
            theirs += unit.men
    return ours, theirs


def _men_ratio(ours: int, theirs: int) -> float:
    if theirs <= 0:
        return float("inf") if ours > 0 else 1.0
    return ours / theirs


def _ratio_text(ours: int, theirs: int) -> str:
    if theirs <= 0:
        return "inf" if ours > 0 else "1.00"
    return f"{ours / theirs:.2f}"


def _battle_word(previous: str, ours: int, theirs: int) -> str:
    ratio = _men_ratio(ours, theirs)
    if ratio > WINNING_ABOVE:
        return "winning"
    if ratio < LOSING_BELOW:
        return "losing"
    return previous


def _battle_line(state: BattleState, our_alliance: int, word: str | None) -> str:
    ours, theirs = _living_men(state, our_alliance)
    current = _battle_word("even", ours, theirs) if word is None else word
    return (
        f"battle: {current} (ours {ours} men, theirs {theirs}, ratio {_ratio_text(ours, theirs)})"
    )


def _weak(units: list[Unit]) -> list[Unit]:
    weak: list[Unit] = []
    for unit in units:
        percent = _percent(unit)
        if percent is not None and percent < WEAK_BELOW_PERCENT:
            weak.append(unit)
    return weak


def _idle_listed(ours: list[Unit], idle: Collection[str] | None) -> list[Unit]:
    if not idle:
        return []
    wanted = set(idle)
    return [unit for unit in _listed(ours) if _unit_id(unit) in wanted]


class IdleWatch:
    """Count quiet game ticks per unit so a standing regiment is named as idle.

    A unit is idle after ``IDLE_AFTER_TICKS`` ticks with no move of
    ``CHANGE_MOVE_M``, no lost men, no drop in rounds per living man, and no
    state change, and only while some living enemy is within ``IDLE_ENEMY_M``
    of any of our living units. Ticks come from ``state.tick``, so a skipped
    report still counts the time that passed.
    """

    def __init__(self) -> None:
        self._quiet: dict[tuple[int, int, int], int] = {}
        self._seen: dict[tuple[int, int, int], Unit] = {}
        self._squared: set[int] = set()
        self._ordered: set[tuple[int, int, int]] = set()
        self._last_tick: int | None = None

    def clear(self) -> None:
        self._quiet.clear()
        self._seen.clear()
        self._squared = set()
        self._ordered.clear()
        self._last_tick = None

    def note_order(self, unit: int, our_alliance: int) -> None:
        """An accepted order means this unit is no longer waiting unused."""
        key = (our_alliance, 1, unit)
        self._quiet[key] = 0
        self._ordered.add(key)

    def observe(
        self,
        state: BattleState,
        our_alliance: int,
        squared: Collection[int] | None = None,
    ) -> frozenset[str]:
        now_square = set() if squared is None else set(squared)
        close = _enemy_close(state, our_alliance)
        idle: list[str] = []
        seen_now: dict[tuple[int, int, int], Unit] = {}
        elapsed = 0 if self._last_tick is None else max(state.tick - self._last_tick, 0)
        for unit in state.units:
            key = _unit_key(unit)
            seen_now[key] = unit
            previous = self._seen.get(key)
            if not _can_idle(unit, our_alliance):
                self._quiet[key] = 0
                continue
            if key in self._ordered:
                self._quiet[key] = 0
            elif previous is None:
                self._quiet[key] = 1
            elif _idle_broken(previous, unit, self._squared, now_square):
                self._quiet[key] = 0
            else:
                self._quiet[key] = self._quiet.get(key, 0) + elapsed
            if close and self._quiet[key] >= IDLE_AFTER_TICKS:
                idle.append(_unit_id(unit))
        self._seen = seen_now
        self._squared = now_square
        self._ordered.clear()
        self._last_tick = state.tick
        return frozenset(idle)


class BattleWatch:
    """Keep winning, losing or even across reports so the word does not flip.

    The word becomes winning when our living men are more than 1.15 times
    theirs, and losing when they are less than 0.85 times. Otherwise it keeps
    the previous word. It starts as even.
    """

    def __init__(self) -> None:
        self._word = "even"

    def clear(self) -> None:
        self._word = "even"

    def observe(self, state: BattleState, our_alliance: int) -> str:
        ours, theirs = _living_men(state, our_alliance)
        self._word = _battle_word(self._word, ours, theirs)
        return self._word


def _can_idle(unit: Unit, our_alliance: int) -> bool:
    if unit.alliance != our_alliance or unit.gone or unit.men <= 0:
        return False
    if unit.routing:
        return False
    return unit.type is UnitType.inf or unit.type is UnitType.art


def _idle_broken(
    previous: Unit,
    unit: Unit,
    previous_squared: set[int],
    squared: set[int],
) -> bool:
    if distance(previous.x, previous.z, unit.x, unit.z) >= CHANGE_MOVE_M:
        return True
    if unit.men < previous.men:
        return True
    if _ammo_fell(previous, unit):
        return True
    return _state_key(previous, previous_squared, previous.alliance) != _state_key(
        unit, squared, unit.alliance
    )


def _ammo_fell(previous: Unit, unit: Unit) -> bool:
    """True when rounds per living man dropped, so the unit has been firing."""
    if previous.ammo is None or unit.ammo is None:
        return False
    if previous.men <= 0 or unit.men <= 0:
        return False
    return unit.ammo / unit.men < previous.ammo / previous.men


def _enemy_close(state: BattleState, our_alliance: int) -> bool:
    ours = [unit for unit in state.units if unit.alliance == our_alliance and _fighting(unit)]
    enemies = [unit for unit in state.units if unit.alliance != our_alliance and _fighting(unit)]
    return any(_any_within(unit, enemies, IDLE_ENEMY_M) for unit in ours)


def _unit_key(unit: Unit) -> tuple[int, int, int]:
    return (unit.alliance, unit.army, unit.index)


def _matter_ids(ours: list[Unit], enemies: list[Unit]) -> set[str]:
    ids = {_unit_id(unit) for unit in _within(ours, enemies, WITHIN_METERS)}
    ids.update(_unit_id(unit) for unit in _cavalry_threats(ours, enemies))
    ids.update(_unit_id(unit) for unit in _weak(ours))
    for unit in ours:
        if flank_threat(unit, enemies) is not None:
            ids.add(_unit_id(unit))
    return ids


def _changed_lines(
    units: list[Unit],
    before: dict[tuple[int, int, int], Unit],
    matter: set[str],
    squared: set[int],
    previous_squared: set[int],
    line_of: Callable[[Unit], str],
    *,
    ours: bool,
    our_alliance: int,
) -> tuple[list[str], list[str]]:
    shown: list[str] = []
    unchanged: list[str] = []
    for unit in units:
        if _unit_changed(
            unit,
            before.get(_unit_key(unit)),
            matter,
            squared,
            previous_squared,
            ours=ours,
            our_alliance=our_alliance,
        ):
            shown.append(line_of(unit))
        else:
            unchanged.append(_unit_id(unit))
    return shown, unchanged


def _unit_changed(
    unit: Unit,
    previous: Unit | None,
    matter: set[str],
    squared: set[int],
    previous_squared: set[int],
    *,
    ours: bool,
    our_alliance: int,
) -> bool:
    if previous is None:
        return True
    if ours and unit.army == 1 and _unit_id(unit) in matter:
        return True
    if distance(previous.x, previous.z, unit.x, unit.z) >= CHANGE_MOVE_M:
        return True
    if _lost_men(previous, unit):
        return True
    if _state_key(previous, previous_squared, our_alliance) != _state_key(
        unit, squared, our_alliance
    ):
        return True
    return False


def _lost_men(previous: Unit, unit: Unit) -> bool:
    if previous.men <= 0:
        return unit.men < previous.men
    lost = previous.men - unit.men
    return lost > 0 and lost / previous.men >= CHANGE_MEN_FRACTION


def _state_key(
    unit: Unit,
    squared: set[int],
    our_alliance: int,
) -> tuple[bool | None, bool | None, bool, bool, bool]:
    ammo_low = unit.ammo is not None and unit.ammo <= AMMO_LOW_AT
    in_square = (
        unit.alliance == our_alliance and unit.army == 1 and unit.index in squared and not unit.gone
    )
    return (unit.routing, unit.shattered, ammo_low, unit.gone, in_square)
