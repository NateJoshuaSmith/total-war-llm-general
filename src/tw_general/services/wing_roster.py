import logging
from pathlib import Path

from pydantic import ValidationError

from tw_general.models.battle_state import BattleState
from tw_general.models.wing import Wing, WingRoster
from tw_general.repositories.wing_roster import WingRosterRepository


class HandoverNotes:
    """Sentences for the general's next request, after a wing hands units back."""

    def __init__(self) -> None:
        self._pending: list[str] = []

    def add(self, text: str) -> None:
        self._pending.append(text)

    def take(self) -> list[str]:
        notes = self._pending
        self._pending = []
        return notes


class WingRosterService:
    """Who owns each unit. Reassigning a unit removes it from every other wing."""

    def __init__(self, path: Path, logger: logging.Logger | None = None) -> None:
        self._files = WingRosterRepository(path)
        self._roster = WingRoster()
        self._logger = logger or logging.getLogger("tw_general.commander")
        self._load_error: str | None = None

    def reload(self) -> WingRoster:
        """Read the file. A bad file keeps the roster already in memory."""
        try:
            self._roster = self._files.load()
        except (OSError, ValidationError, ValueError) as exc:
            message = str(exc)
            if message != self._load_error:
                self._logger.warning("roster not loaded: %s", message)
                self._load_error = message
            return self._roster
        self._load_error = None
        return self._roster

    def roster(self) -> WingRoster:
        return self._roster

    def owner(self, unit: int) -> str:
        return self._roster.owner(unit)

    def owners(self) -> dict[int, str]:
        return self._roster.owners()

    def reassign(self, unit: int, owner: str) -> None:
        """Give ``unit`` to ``owner`` (a wing name, or ``general``). One owner only."""
        wings: list[Wing] = []
        placed = owner == "general"
        for item in self._roster.wings:
            units = [held for held in item.units if held != unit]
            if item.name == owner:
                units = sorted([*units, unit])
                placed = True
            wings.append(item.model_copy(update={"units": units}))
        if not placed:
            wings.append(Wing(name=owner, units=[unit]))
        self._roster = WingRoster(wings=wings)
        self._files.save(self._roster)

    def set_intent(self, wing: str, intent: str) -> None:
        """Set one wing's intent. A wing that does not exist yet is added with no units."""
        wings: list[Wing] = []
        found = False
        for item in self._roster.wings:
            if item.name == wing:
                wings.append(item.model_copy(update={"intent": intent}))
                found = True
            else:
                wings.append(item)
        if not found:
            wings.append(Wing(name=wing, units=[], intent=intent))
        self._roster = WingRoster(wings=wings)
        self._files.save(self._roster)

    def hand_back(self, wing: str) -> list[int]:
        """Those units belong to the general again. The wing and its intent stay."""
        units = self._roster.units_of(wing)
        if not units:
            return []
        wings = [
            item.model_copy(update={"units": []}) if item.name == wing else item
            for item in self._roster.wings
        ]
        self._roster = WingRoster(wings=wings)
        self._files.save(self._roster)
        return sorted(units)


def neighbour_edges(
    roster: WingRoster,
    state: BattleState,
    wing: str,
    our_alliance: int,
) -> dict[str, dict[str, float]]:
    """x range of the wings on either side, ordered by average x of living units.

    A wing with no living units has no edge. The same average x is ordered by name.
    """
    placed: list[tuple[float, str, float, float]] = []
    for item in roster.wings:
        xs = [
            unit.x
            for unit in state.units
            if unit.alliance == our_alliance
            and unit.army == 1
            and unit.men > 0
            and not unit.gone
            and unit.index in item.units
        ]
        if not xs:
            continue
        placed.append((sum(xs) / len(xs), item.name, min(xs), max(xs)))
    placed.sort()
    names = [name for _, name, _, _ in placed]
    if wing not in names:
        return {}
    index = names.index(wing)
    edges: dict[str, dict[str, float]] = {}
    for side in (index - 1, index + 1):
        if not 0 <= side < len(placed):
            continue
        _, name, lo, hi = placed[side]
        edges[name] = {"x_min": lo, "x_max": hi}
    return edges
