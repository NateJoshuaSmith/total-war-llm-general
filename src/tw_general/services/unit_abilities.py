"""Which abilities a unit may be offered, from the table and from this battle's log."""

import re
from collections.abc import Mapping, Sequence

from tw_general.models.battle import Battle
from tw_general.models.battle_state import Unit
from tw_general.repositories.unit_abilities import MENU_ABILITIES

# The game's own refusal. The name is on the attempt line just before this FAILED line.
_UNSUPPORTED = "does not support this special ability"
# A refusal depends on the unit's state, so a battle must not learn the ability away.
_STATE_DEPENDENT = frozenset({"unlimber"})
_ATTEMPT_LINE = re.compile(
    r"order seq=(?P<seq>\d+(?:/\d+)?) unit (?P<unit>\d+) ability=(?P<name>[A-Za-z_]+)\s*$"
)
_REFUSAL_LINE = re.compile(
    rf"order seq=(?P<seq>\d+(?:/\d+)?) FAILED:.*unit '(?P<unit>\d+)' {_UNSUPPORTED}"
)


def types_for_alliance(battle: Battle, alliance: int) -> dict[int, str]:
    """Catalogue type for each unit index.

    Lua alliance numbers are 1-based. The battle file's first side is alliance 1.
    ``alliance`` is the side we command (``Battle.our_alliance``). Unit 1 is that
    side's first unit. test1 still commands alliance 2.
    """
    side_index = alliance - 1
    if side_index < 0 or side_index >= len(battle.sides):
        return {}
    return {index: unit.type for index, unit in enumerate(battle.sides[side_index].units, start=1)}


def parse_unsupported(previous: str, line: str) -> tuple[int, str] | None:
    """Unit and ability when `line` refuses the ability named on the previous line.

    Lua logs `order seq=X unit N ability=NAME`, then the game's own line
    `order seq=X FAILED: ... unit 'N' does not support this special ability`.
    The seq and the unit have to match. The name has to be one we offer.
    """
    refused = _REFUSAL_LINE.search(line)
    attempt = _ATTEMPT_LINE.search(previous)
    if refused is None or attempt is None:
        return None
    if refused.group("seq") != attempt.group("seq"):
        return None
    if refused.group("unit") != attempt.group("unit"):
        return None
    name = attempt.group("name")
    if name not in MENU_ABILITIES:
        return None
    return int(attempt.group("unit")), name


def table_from_probe_log(
    lines: Sequence[str],
    types_by_index: Mapping[int, str],
) -> dict[str, list[str]]:
    """Ability table from an ability_probe Lua log.

    A unit type is included only when every menu ability was ordered for it.
    The list is the ones the log did not refuse, in menu order. All refused
    is an empty list. A type the probe did not finish is left out.
    """
    attempted: dict[str, set[str]] = {}
    denied: dict[str, set[str]] = {}
    previous = ""
    for line in lines:
        refused = parse_unsupported(previous, line)
        previous = line
        if refused is not None:
            index, name = refused
            unit_type = types_by_index.get(index)
            if unit_type is None:
                continue
            denied.setdefault(unit_type, set()).add(name)
            attempted.setdefault(unit_type, set()).add(name)
            continue
        match = _ATTEMPT_LINE.search(line)
        if match is None:
            continue
        name = match.group("name")
        if name not in MENU_ABILITIES:
            continue
        unit_type = types_by_index.get(int(match.group("unit")))
        if unit_type is None:
            continue
        attempted.setdefault(unit_type, set()).add(name)

    table: dict[str, list[str]] = {}
    for unit_type in sorted(attempted):
        tried = attempted[unit_type]
        if not set(MENU_ABILITIES) <= tried:
            continue
        blocked = denied.get(unit_type, set())
        table[unit_type] = [
            name for name in MENU_ABILITIES if name in tried and name not in blocked
        ]
    return table


class AbilityBook:
    """Abilities from the table, plus ones this battle has already refused.

    A missing type, or a type with no table entry, may be offered any ability.
    An empty list means the type was probed and has none. Refusals last for
    this battle only; the table file is not changed. ``unlimber`` is not
    remembered: a gun refuses it while already unlimbered and accepts it
    after limbering to move.
    """

    def __init__(
        self,
        table: Mapping[str, Sequence[str]],
        types_by_index: Mapping[int, str],
    ) -> None:
        self._table = {
            key: tuple(name for name in MENU_ABILITIES if name in set(names))
            for key, names in table.items()
        }
        self._types = dict(types_by_index)
        self._denied: dict[int, set[str]] = {}
        self._previous = ""

    def type_name(self, index: int) -> str | None:
        """Catalogue type from the battle file, such as Inf_Light_Austrian_Grenzers."""
        return self._types.get(index)

    def offered(self, index: int) -> tuple[str, ...] | None:
        """Abilities to list. None means the table has no entry for this unit."""
        known = self._known(index)
        if known is None:
            return None
        denied = self._denied.get(index, set())
        return tuple(name for name in known if name not in denied)

    def unavailable(self, index: int) -> tuple[str, ...]:
        """Abilities this battle's log has already refused for this unit."""
        denied = self._denied.get(index, set())
        return tuple(name for name in MENU_ABILITIES if name in denied)

    def allows(self, index: int, name: str) -> bool:
        if name in self._denied.get(index, set()):
            return False
        known = self._known(index)
        if known is None:
            return True
        return name in known

    def square_units(self, units: Sequence[Unit], alliance: int) -> tuple[int, ...]:
        """Stable ids of our living units that may still form square.

        A gone unit is left out. A unit whose table entry has no square, or
        whose square this battle already refused, is left out. An unknown type
        is kept, the same way any other ability is still offered.
        """
        found = [
            unit.index
            for unit in units
            if unit.alliance == alliance
            and unit.army == 1
            and not unit.gone
            and self.allows(unit.index, "square_formation")
        ]
        return tuple(sorted(found))

    def note_log_line(self, line: str) -> bool:
        """Remember a refusal. True the first time this unit and ability are seen.

        ``unlimber`` returns false and is not stored. Whether a gun accepts it
        depends on limber, so one refusal must not block it for the battle.
        """
        parsed = parse_unsupported(self._previous, line)
        self._previous = line
        if parsed is None:
            return False
        index, name = parsed
        if name in _STATE_DEPENDENT:
            return False
        denied = self._denied.setdefault(index, set())
        if name in denied:
            return False
        denied.add(name)
        return True

    def _known(self, index: int) -> tuple[str, ...] | None:
        unit_type = self._types.get(index)
        if unit_type is None:
            return None
        return self._table.get(unit_type)
