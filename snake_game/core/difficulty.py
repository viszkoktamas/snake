"""Difficulty levels. A difficulty is a movement speed and nothing else."""

from __future__ import annotations

from enum import StrEnum


class Difficulty(StrEnum):
    """Selectable difficulty; the string value is what the database stores."""

    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"

    @property
    def label(self) -> str:
        """Return the name shown to the player."""
        return self.value.capitalize()

    @property
    def base_speed(self) -> int:
        """Return the normal movement speed in cells per second."""
        return _BASE_SPEEDS[self]


_BASE_SPEEDS = {Difficulty.EASY: 10, Difficulty.MEDIUM: 16, Difficulty.HARD: 24}
