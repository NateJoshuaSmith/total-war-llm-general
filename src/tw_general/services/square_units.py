"""Which of our units may form square, from the ability table and the battle mapping."""

import logging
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

    def remove(self) -> None: ...


class SquareUnitsPublisher:
    """Writes the square-units line once, then again only when the mapping changes."""

    def __init__(
        self,
        destination: SquareUnitsFile,
        table: Mapping[str, Sequence[str]],
        types_by_index: Mapping[int, str],
        logger: logging.Logger | None = None,
    ) -> None:
        self._destination = destination
        self._table = table
        self._types = dict(types_by_index)
        self._log = logger
        self._last: str | None = None
        self._unknown_logged = False

    def set_mapping(self, types_by_index: Mapping[int, str]) -> None:
        """Replace the unit-to-type mapping used on the next publish."""
        self._types = dict(types_by_index)

    def start(self) -> bool:
        """Remove a leftover file, then write the current list if it is known."""
        self._destination.remove()
        self._last = None
        return self.publish()

    def publish(self) -> bool:
        """Write the current line. True when the file was written.

        An empty table or mapping is unknown, not "nobody may square". The file
        is left unwritten so Lua keeps today's square behaviour.
        """
        reason = self._unknown_reason()
        if reason is not None:
            self._destination.remove()
            self._last = None
            self._log_unknown(reason)
            return False
        line = square_units_line(self._table, self._types)
        if line == self._last:
            return False
        self._destination.write(line)
        self._last = line
        return True

    def _unknown_reason(self) -> str | None:
        table_empty = not self._table
        mapping_empty = not self._types
        if table_empty and mapping_empty:
            return "ability table and unit mapping are empty"
        if table_empty:
            return "ability table is empty"
        if mapping_empty:
            return "unit mapping is empty"
        return None

    def _log_unknown(self, reason: str) -> None:
        if self._unknown_logged:
            return
        self._unknown_logged = True
        if self._log is not None:
            self._log.info("square units: not written, %s", reason)
