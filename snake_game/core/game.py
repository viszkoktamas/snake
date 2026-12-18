"""Rules of a single Snake game, advanced one step at a time."""

from __future__ import annotations

import random
from collections import deque
from collections.abc import Iterable
from enum import Enum, auto
from typing import NamedTuple

from snake_game.config import BOARD_COLUMNS, BOARD_ROWS
from snake_game.core.direction import Direction

START_LENGTH = 4
POINTS_PER_FOOD = 10


class Cell(NamedTuple):
    """Logical board coordinates."""

    x: int
    y: int

    def neighbour(self, direction: Direction) -> Cell:
        """Return the next cell, wrapping around all four board edges."""
        return Cell(
            (self.x + direction.dx) % BOARD_COLUMNS,
            (self.y + direction.dy) % BOARD_ROWS,
        )


class StepResult(Enum):
    """What happened during one movement step."""

    MOVED = auto()
    ATE = auto()
    DIED = auto()
    BOARD_FILLED = auto()


class GameState(Enum):
    """Life cycle of a game."""

    RUNNING = auto()
    GAME_OVER = auto()
    BOARD_FILLED = auto()


def starting_snake() -> list[Cell]:
    """Return the initial snake, head first, centred and facing right."""
    head_x, y = BOARD_COLUMNS // 2, BOARD_ROWS // 2
    return [Cell(head_x - offset, y) for offset in range(START_LENGTH)]


class Game:
    """Snake, food and score.

    ``body`` (head first) and ``direction`` can be supplied to start from a
    specific position; a normal game uses the defaults.
    """

    def __init__(
        self,
        rng: random.Random,
        body: Iterable[Cell] | None = None,
        direction: Direction = Direction.RIGHT,
        food: Cell | None = None,
    ) -> None:
        self._rng = rng
        self._body = deque(starting_snake() if body is None else body)
        self._occupied = set(self._body)
        if not self._body or len(self._occupied) != len(self._body):
            raise ValueError("The snake needs at least one cell and no duplicates")
        if food is not None and food in self._occupied:
            raise ValueError("Food cannot start inside the snake")
        self._direction = direction
        self._score = 0
        self._state = GameState.RUNNING
        self._food = food if food is not None else self._spawn_food()
        if self._food is None:
            self._state = GameState.BOARD_FILLED

    @property
    def body(self) -> tuple[Cell, ...]:
        """Return the snake's cells, head first."""
        return tuple(self._body)

    @property
    def head(self) -> Cell:
        """Return the snake's head."""
        return self._body[0]

    @property
    def length(self) -> int:
        """Return the number of cells the snake occupies."""
        return len(self._body)

    @property
    def direction(self) -> Direction:
        """Return the direction of the most recent movement."""
        return self._direction

    @property
    def food(self) -> Cell | None:
        """Return the food cell; None only when the board is full."""
        return self._food

    @property
    def score(self) -> int:
        """Return the current score."""
        return self._score

    @property
    def state(self) -> GameState:
        """Return the life cycle state."""
        return self._state

    @property
    def running(self) -> bool:
        """Return whether the game still accepts steps."""
        return self._state is GameState.RUNNING

    def step(self, turn: Direction | None = None) -> StepResult:
        """Move one cell, optionally turning first. Reversals are ignored."""
        if not self.running:
            raise RuntimeError("The game has already ended")
        if turn is not None and turn is not self._direction.opposite:
            self._direction = turn

        target = self.head.neighbour(self._direction)
        eating = target == self._food
        if not eating:
            # The tail leaves its cell during this very step, so following it
            # closely is legal.
            self._occupied.discard(self._body.pop())
        if target in self._occupied:
            return self._die()
        self._body.appendleft(target)
        self._occupied.add(target)
        return self._eat() if eating else StepResult.MOVED

    def _die(self) -> StepResult:
        self._state = GameState.GAME_OVER
        return StepResult.DIED

    def _eat(self) -> StepResult:
        self._score += POINTS_PER_FOOD
        self._food = self._spawn_food()
        if self._food is None:
            self._state = GameState.BOARD_FILLED
            return StepResult.BOARD_FILLED
        return StepResult.ATE

    def _spawn_food(self) -> Cell | None:
        """Pick a free cell uniformly, so it succeeds until none is left."""
        free = [
            cell
            for y in range(BOARD_ROWS)
            for x in range(BOARD_COLUMNS)
            if (cell := Cell(x, y)) not in self._occupied
        ]
        return self._rng.choice(free) if free else None
