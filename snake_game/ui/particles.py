"""Purely decorative sparks; they never influence the game."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pygame

from snake_game.ui import theme

SPARKS_PER_BURST = 14
LIFETIME_SECONDS = 0.5


@dataclass
class _Spark:
    x: float
    y: float
    velocity_x: float
    velocity_y: float
    age: float = 0.0


class Sparks:
    """Short bursts shown where food is eaten; positions are in board cells."""

    def __init__(self) -> None:
        # A private generator, so effects cannot disturb food placement.
        self._rng = random.Random()
        self._sparks: list[_Spark] = []

    def __len__(self) -> int:
        return len(self._sparks)

    def burst(self, x: float, y: float) -> None:
        """Emit sparks in all directions."""
        for _ in range(SPARKS_PER_BURST):
            angle = self._rng.uniform(0, 2 * math.pi)
            speed = self._rng.uniform(2, 8)
            self._sparks.append(
                _Spark(x, y, math.cos(angle) * speed, math.sin(angle) * speed)
            )

    def update(self, seconds: float) -> None:
        """Move the sparks and drop the expired ones."""
        for spark in self._sparks:
            spark.age += seconds
            spark.x += spark.velocity_x * seconds
            spark.y += spark.velocity_y * seconds
        self._sparks = [s for s in self._sparks if s.age < LIFETIME_SECONDS]

    def draw(self, surface: pygame.Surface, board: pygame.Rect, cell: int) -> None:
        """Draw the sparks, clipped to the board."""
        previous_clip = surface.get_clip()
        surface.set_clip(board.clip(previous_clip))
        for spark in self._sparks:
            fade = 1 - spark.age / LIFETIME_SECONDS
            size = max(1, round(cell * 0.35 * fade))
            color = theme.mix(theme.CORAL, theme.GOLD, fade)
            position = (board.left + spark.x * cell, board.top + spark.y * cell)
            surface.fill(color, (*position, size, size))
        surface.set_clip(previous_clip)
