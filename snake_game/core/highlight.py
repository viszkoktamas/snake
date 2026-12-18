"""Row and column highlighting derived from logical coordinates."""

from __future__ import annotations

from dataclasses import dataclass

from snake_game.config import BOARD_COLUMNS, BOARD_ROWS
from snake_game.core.game import Cell


@dataclass(frozen=True)
class Highlight:
    """The one row and one column that cross at the snake's head."""

    row: int
    column: int

    @classmethod
    def at(cls, head: Cell) -> Highlight:
        """Return the highlight for a head position."""
        return cls(row=head.y, column=head.x)

    def row_cells(self) -> list[Cell]:
        """Return every cell of the highlighted row."""
        return [Cell(x, self.row) for x in range(BOARD_COLUMNS)]

    def column_cells(self) -> list[Cell]:
        """Return every cell of the highlighted column."""
        return [Cell(self.column, y) for y in range(BOARD_ROWS)]
