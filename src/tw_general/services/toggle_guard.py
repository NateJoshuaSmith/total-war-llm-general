"""Drop a toggle that is already in the requested state."""

from collections.abc import Sequence

from tw_general.models.decision import OrderIntent, ToggleIntent

# Units start with fire at will on. Skirmish and melee start off.
_DEFAULT_ON = {"fire_at_will": True, "skirmish": False, "melee": False}

_LABEL = {
    "fire_at_will": "fire at will",
    "skirmish": "skirmish",
    "melee": "melee",
}


class ToggleTrack:
    """Last known on/off for each unit's fire at will, skirmish and melee."""

    def __init__(self) -> None:
        self._on: dict[tuple[int, str], bool] = {}

    def clear(self) -> None:
        self._on.clear()

    def is_on(self, unit: int, action: str) -> bool:
        known = self._on.get((unit, action))
        if known is not None:
            return known
        return _DEFAULT_ON.get(action, False)

    def note(self, unit: int, action: str, on: bool) -> None:
        self._on[(unit, action)] = on

    def note_orders(self, orders: Sequence[OrderIntent]) -> None:
        for order in orders:
            if isinstance(order, ToggleIntent):
                self.note(order.unit, order.action, order.on)


def drop_repeat_toggles(
    orders: Sequence[OrderIntent],
    track: ToggleTrack,
) -> tuple[list[OrderIntent], list[str]]:
    """Keep orders that change a toggle. Drop a toggle that is already set.

    Dropped orders are not rejections. ``notes`` is one line per action and
    direction, for example ``fire at will already on for 3, 5, 7``.
    """
    kept: list[OrderIntent] = []
    dropped: dict[tuple[str, bool], list[int]] = {}
    for order in orders:
        if not isinstance(order, ToggleIntent):
            kept.append(order)
            continue
        if track.is_on(order.unit, order.action) == order.on:
            dropped.setdefault((order.action, order.on), []).append(order.unit)
            continue
        kept.append(order)
    notes = [_note(action, on, units) for (action, on), units in dropped.items()]
    return kept, notes


def _note(action: str, on: bool, units: list[int]) -> str:
    label = _LABEL.get(action, action)
    state = "on" if on else "off"
    listed = ", ".join(str(unit) for unit in units)
    return f"{label} already {state} for {listed}"
