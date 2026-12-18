"""Player settings: validation, change notification and deferred saving."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from snake_game.config import (
    BOOST_DEFAULT_PERCENT,
    BOOST_MAX_PERCENT,
    BOOST_MIN_PERCENT,
)
from snake_game.core.difficulty import Difficulty

SAVE_DELAY_SECONDS = 0.4


class DisplayMode(StrEnum):
    """How the game occupies the screen."""

    WINDOWED = "windowed"
    FULLSCREEN = "fullscreen"
    BORDERLESS = "borderless"


@dataclass(frozen=True)
class Settings:
    """Immutable snapshot of all settings."""

    display_mode: DisplayMode = DisplayMode.WINDOWED
    music_volume: int = 60
    effects_volume: int = 70
    difficulty: Difficulty = Difficulty.MEDIUM
    boost_percent: int = BOOST_DEFAULT_PERCENT

    def __post_init__(self) -> None:
        for name, (low, high) in _RANGES.items():
            if not low <= getattr(self, name) <= high:
                raise ValueError(f"{name} must be between {low} and {high}")

    def to_storage(self) -> dict[str, str]:
        """Return the settings as database key/value text."""
        return {name: str(getattr(self, name)) for name in _PARSERS}

    @classmethod
    def from_storage(cls, stored: Mapping[str, str]) -> Settings:
        """Build settings from stored text.

        Missing or invalid values fall back to their default one by one, so a
        single damaged entry does not discard the rest.
        """
        settings = cls()
        for name, parse in _PARSERS.items():
            if name in stored:
                try:
                    settings = replace(settings, **{name: parse(stored[name])})
                except ValueError:
                    continue
        return settings


_RANGES = {
    "music_volume": (0, 100),
    "effects_volume": (0, 100),
    "boost_percent": (BOOST_MIN_PERCENT, BOOST_MAX_PERCENT),
}
_PARSERS: dict[str, Callable[[str], Any]] = {
    "display_mode": DisplayMode,
    "music_volume": int,
    "effects_volume": int,
    "difficulty": Difficulty,
    "boost_percent": int,
}

ChangeListener = Callable[[Settings, Settings], None]
SaveFunction = Callable[[Mapping[str, str]], object]


class SettingsService:
    """Holds the current settings and tells listeners about changes.

    Changes apply immediately. Saving waits until the player pauses, so
    dragging a slider does not write to the database on every frame.
    """

    def __init__(self, initial: Settings, save: SaveFunction) -> None:
        self._current = initial
        self._save = save
        self._listeners: list[ChangeListener] = []
        self._unsaved_for: float | None = None

    @property
    def current(self) -> Settings:
        """Return the active settings."""
        return self._current

    def subscribe(self, listener: ChangeListener) -> None:
        """Call ``listener(old, new)`` after every change."""
        self._listeners.append(listener)

    def update(self, **changes: Any) -> None:
        """Apply changes, e.g. ``update(music_volume=30)``."""
        previous, self._current = self._current, replace(self._current, **changes)
        if self._current == previous:
            return
        self._unsaved_for = 0.0
        for listener in self._listeners:
            listener(previous, self._current)

    def tick(self, seconds: float) -> None:
        """Save once the settings have been stable for a moment."""
        if self._unsaved_for is None:
            return
        self._unsaved_for += seconds
        if self._unsaved_for >= SAVE_DELAY_SECONDS:
            self.flush()

    def flush(self) -> None:
        """Save pending changes now."""
        if self._unsaved_for is not None:
            self._unsaved_for = None
            self._save(self._current.to_storage())
