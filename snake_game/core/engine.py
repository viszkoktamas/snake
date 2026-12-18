"""Real-time layer over the rules: buffered turns, speed and sprint boost."""

from __future__ import annotations

import random

from snake_game.config import BOOST_MAX_PERCENT, BOOST_MIN_PERCENT
from snake_game.core.difficulty import Difficulty
from snake_game.core.direction import Direction
from snake_game.core.game import Game, StepResult
from snake_game.core.input_buffer import InputBuffer
from snake_game.core.movement_clock import MovementClock

NORMAL_PERCENT = 100


class GameEngine:
    """Drives a :class:`Game` from key presses and elapsed time."""

    def __init__(
        self,
        difficulty: Difficulty,
        boost_percent: int,
        rng: random.Random,
        game: Game | None = None,
    ) -> None:
        self.difficulty = difficulty
        self.game = game if game is not None else Game(rng)
        self.set_boost_percent(boost_percent)
        self._inputs = InputBuffer()
        self._clock = MovementClock()
        self._held: dict[int, Direction] = {}

    def set_boost_percent(self, percent: int) -> None:
        """Change the sprint multiplier, also in the middle of a game."""
        if not BOOST_MIN_PERCENT <= percent <= BOOST_MAX_PERCENT:
            raise ValueError(f"Boost out of range: {percent}")
        self._boost_percent = percent

    def press(self, key: int, direction: Direction) -> None:
        """Register a direction key going down."""
        self._held[key] = direction
        self._inputs.push(direction, self.game.direction)

    def release(self, key: int) -> None:
        """Register a key going up; unknown keys are ignored."""
        self._held.pop(key, None)

    def release_all(self) -> None:
        """Treat every key as released, e.g. when the window loses focus."""
        self._held.clear()

    @property
    def boosting(self) -> bool:
        """Return whether a held key matches the snake's real direction."""
        return self.game.running and self.game.direction in self._held.values()

    @property
    def speed_percent(self) -> int:
        """Return the multiplier currently applied to the base speed."""
        return self._boost_percent if self.boosting else NORMAL_PERCENT

    @property
    def speed(self) -> float:
        """Return the current speed in cells per second."""
        return self.difficulty.base_speed * self.speed_percent / NORMAL_PERCENT

    def advance(self, elapsed_us: int) -> list[StepResult]:
        """Simulate the elapsed time and return the steps that happened."""
        results: list[StepResult] = []
        remaining = elapsed_us
        while self.game.running:
            # Looked up per step: a turn can start or cancel the boost.
            unused = self._clock.advance(
                remaining, self.difficulty.base_speed, self.speed_percent
            )
            if unused is None:
                break
            remaining = unused
            results.append(self.game.step(self._inputs.pop()))
        return results
