"""Movement directions on the logical board."""

from __future__ import annotations

from enum import Enum


class Direction(Enum):
    """A unit step; Y grows downwards, like screen rows."""

    UP = (0, -1)
    DOWN = (0, 1)
    LEFT = (-1, 0)
    RIGHT = (1, 0)

    @property
    def dx(self) -> int:
        """Return the column change of one step."""
        return self.value[0]

    @property
    def dy(self) -> int:
        """Return the row change of one step."""
        return self.value[1]

    @property
    def opposite(self) -> Direction:
        """Return the direction pointing the other way."""
        return Direction((-self.dx, -self.dy))
