"""Which of our units may form square, from the ability table and the battle mapping."""

from collections.abc import Mapping, Sequence
from typing import Protocol


def square_units_line(
    table: Mapping[str, Sequence[str]],
    types_by_index: Mapping[int, str],
) -> str:
    """One line: ``square=3,5,6``. ``square=`` means no unit may form square.

    A unit is listed only when its mapped type has ``square_formation``.
    An unmapped index, or a type with no table entry, is left out.
    """
    indexes = [
        str(index)
        for index in sorted(types_by_index)
        if "square_formation" in table.get(types_by_index[index], ())
    ]
    return "square=" + ",".join(indexes)


class SquareUnitsFile(Protocol):
    def write(self, line: str) -> None: ...


class SquareUnitsPublisher:
    """Writes the square-units line once, then again only when the mapping changes."""

    def __init__(
        self,
        destination: SquareUnitsFile,
        table: Mapping[str, Sequence[str]],
        types_by_index: Mapping[int, str],
    ) -> None:
        self._destination = destination
        self._table = table
        self._types = dict(types_by_index)
        self._last: str | None = None

    def set_mapping(self, types_by_index: Mapping[int, str]) -> None:
        """Replace the unit-to-type mapping used on the next publish."""
        self._types = dict(types_by_index)

    def publish(self) -> bool:
        """Write the current line. True when the file was written."""
        line = square_units_line(self._table, self._types)
        if line == self._last:
            return False
        self._destination.write(line)
        self._last = line
        return True
