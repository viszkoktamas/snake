"""Deterministic buffering of direction changes between movement steps."""

from __future__ import annotations

from collections import deque

from snake_game.core.direction import Direction

BUFFER_CAPACITY = 3


class InputBuffer:
    """Queue of turns, of which the game consumes at most one per step.

    A request is judged against the direction the snake will really have when
    the request gets its turn: the last queued turn, or the snake's current
    movement when nothing is queued. Consequently:

    * Right, then quickly Up + Left, performs both turns on successive steps.
    * Right, then Left, is ignored because it would be a reversal.
    * Right, then quickly Up + Down, turns Down: the two cannot follow each
      other, so the newer key corrects the turn that has not happened yet.
    """

    def __init__(self) -> None:
        self._queue: deque[Direction] = deque()

    def __len__(self) -> int:
        return len(self._queue)

    def push(self, requested: Direction, moving: Direction) -> bool:
        """Queue a turn; return whether the request changed the queue."""
        reference = self._queue[-1] if self._queue else moving
        if requested is reference:
            return False
        if requested is reference.opposite:
            if not self._queue:
                return False
            # The entry before a queued turn is always perpendicular to it,
            # so it is perpendicular to the replacement as well.
            self._queue[-1] = requested
            return True
        if len(self._queue) >= BUFFER_CAPACITY:
            return False
        self._queue.append(requested)
        return True

    def pop(self) -> Direction | None:
        """Remove and return the next turn, or None when there is none."""
        return self._queue.popleft() if self._queue else None
