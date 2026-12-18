"""What every screen can use, and what every screen must provide."""

from __future__ import annotations

import random
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import pygame

from snake_game.audio.engine import AudioEngine
from snake_game.core.difficulty import Difficulty
from snake_game.settings import SettingsService
from snake_game.storage.service import StorageService
from snake_game.ui.toolkit import Toolkit

MICROSECONDS = 1_000_000


@dataclass(frozen=True)
class GameResult:
    """Outcome of a finished game."""

    score: int
    difficulty: Difficulty
    board_filled: bool


class Scene:
    """One screen. The default implementations do nothing."""

    def enter(self) -> None:
        """Prepare for becoming the visible scene."""

    def leave(self) -> None:
        """Clean up before another scene takes over."""

    def layout(self) -> None:
        """Position everything for the current window size."""

    def handle_event(self, event: pygame.event.Event) -> None:
        """Process one input event."""

    def update(self, elapsed_us: int) -> None:
        """Advance by the given number of microseconds."""

    def draw(self, surface: pygame.Surface) -> None:
        """Draw the complete screen."""


class Navigator(Protocol):
    """Moves between screens; implemented by the application."""

    def start_game(self) -> None:
        """Start a new game with the selected difficulty."""

    def show_menu(self) -> None:
        """Show the main menu."""

    def open_options(self) -> None:
        """Open the options on top of the current screen."""

    def open_scoreboard(self) -> None:
        """Open the scoreboard on top of the current screen."""

    def go_back(self) -> None:
        """Close the topmost screen."""

    def show_game_over(self, result: GameResult, backdrop: Scene) -> None:
        """Ask for the player's name in front of the finished game."""

    def show_results(self, difficulty: Difficulty, saved: Future[int]) -> None:
        """Show the leaderboard after a game."""

    def quit(self) -> None:
        """Close the application."""


@dataclass
class Context:
    """Services shared by the scenes."""

    ui: Toolkit
    audio: AudioEngine
    settings: SettingsService
    storage: StorageService
    navigator: Navigator
    rng: random.Random
    now: Callable[[], datetime]
    last_player_name: str
