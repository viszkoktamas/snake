"""Shared fixtures. No test opens a window or needs audio hardware."""

from __future__ import annotations

import os

# Must be set before Pygame is imported anywhere.
os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

import random
from collections.abc import Callable, Iterator
from concurrent.futures import Executor, Future
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pygame
import pytest

from snake_game.app import Application
from snake_game.audio import engine as audio_engine
from snake_game.audio.engine import AudioEngine
from snake_game.config import MIN_WINDOW_SIZE
from snake_game.settings import Settings, SettingsService
from snake_game.storage.database import LAST_PLAYER_KEY
from snake_game.storage.service import StorageService
from snake_game.ui.display import DisplayManager
from snake_game.ui.toolkit import Toolkit

FIXED_NOW = datetime(2026, 5, 17, 12, 30, tzinfo=UTC)


class InlineExecutor(Executor):
    """Runs submitted work at once, in the calling thread."""

    def __init__(self) -> None:
        self.closed = False

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
        assert not self.closed, "work submitted after shutdown"
        future: Future[Any] = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except Exception as error:
            future.set_exception(error)
        return future

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        self.closed = True


class FakeSound:
    """Remembers its samples and volume."""

    def __init__(self, samples: Any) -> None:
        self.samples = samples
        self.volume = 1.0

    def set_volume(self, value: float, /) -> None:
        self.volume = value


class FakeBackend:
    """Records playback instead of producing sound."""

    def __init__(self) -> None:
        self.loaded: list[FakeSound] = []
        self.effects: list[FakeSound] = []
        self.music: list[FakeSound] = []
        self.closed = 0

    def load(self, samples: Any) -> FakeSound:
        self.loaded.append(FakeSound(samples))
        return self.loaded[-1]

    def play_effect(self, sound: FakeSound) -> None:
        self.effects.append(sound)

    def play_music(self, sound: FakeSound) -> None:
        self.music.append(sound)

    def close(self) -> None:
        self.closed += 1


class FakeTimer:
    """A clock that only moves when told to."""

    def __init__(self) -> None:
        self.ns = 5_000_000_000

    def __call__(self) -> int:
        return self.ns

    def advance(self, seconds: float) -> None:
        self.ns += round(seconds * 1_000_000_000)


class AppDriver:
    """Operates an application the way a player would, one frame at a time."""

    def __init__(self, database: Path) -> None:
        self.storage = StorageService(database, InlineExecutor())
        stored = self.storage.load_settings()
        self.settings = SettingsService(
            Settings.from_storage(stored), self.storage.save_settings
        )
        self.backend = FakeBackend()
        self.audio = AudioEngine(
            self.backend,
            self.settings.current.music_volume,
            self.settings.current.effects_volume,
            InlineExecutor(),
        )
        self.timer = FakeTimer()
        self.display = DisplayManager()
        self.app = Application(
            self.display,
            self.audio,
            self.storage,
            self.settings,
            stored.get(LAST_PLAYER_KEY, ""),
            rng=random.Random(7),
            now=lambda: FIXED_NOW,
            timer_ns=self.timer,
        )

    @property
    def scene(self) -> Any:
        return self.app.scene

    def frame(self, seconds: float = 0.016, count: int = 1) -> None:
        for _ in range(count):
            self.timer.advance(seconds)
            self.app.tick()

    def click(self, widget: Any) -> None:
        position = widget.rect.center
        for event in (mouse_motion(position), mouse_down(position), mouse_up(position)):
            self.app.handle_event(event)

    def key(self, key: int, mod: int = 0) -> None:
        self.app.handle_event(key_down(key, mod))
        self.app.handle_event(key_up(key))

    def type(self, text: str) -> None:
        self.app.handle_event(key_down(pygame.K_a))
        self.app.handle_event(pygame.event.Event(pygame.TEXTINPUT, text=text))


def key_down(key: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod)


def key_up(key: int) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYUP, key=key, mod=0)


def mouse_motion(position: tuple[int, int]) -> pygame.event.Event:
    return pygame.event.Event(pygame.MOUSEMOTION, pos=position)


def mouse_down(position: tuple[int, int], button: int = 1) -> pygame.event.Event:
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=button)


def mouse_up(position: tuple[int, int], button: int = 1) -> pygame.event.Event:
    return pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=button)


@pytest.fixture
def screen() -> Iterator[pygame.Surface]:
    """Provide an offscreen surface on SDL's dummy video driver."""
    pygame.display.init()
    pygame.font.init()
    assert pygame.display.get_driver() == "dummy"
    yield pygame.display.set_mode(MIN_WINDOW_SIZE)
    pygame.quit()


@pytest.fixture
def ui(screen: pygame.Surface) -> Toolkit:
    return Toolkit()


@pytest.fixture
def database_path(tmp_path: Path) -> Path:
    return tmp_path / "snake.sqlite3"


@pytest.fixture
def quick_music(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the half second of synthesis where the music does not matter."""
    silence = np.zeros((64, 2), dtype=np.int16)
    monkeypatch.setattr(audio_engine, "build_music", lambda: silence)


@pytest.fixture
def launch(
    screen: pygame.Surface, database_path: Path, quick_music: None
) -> Iterator[Callable[[], AppDriver]]:
    """Return a function that starts an application on the test database.

    Calling it again after a shutdown simulates restarting the game.
    """
    drivers: list[AppDriver] = []

    def start() -> AppDriver:
        pygame.display.init()
        pygame.font.init()
        driver = AppDriver(database_path)
        drivers.append(driver)
        driver.app.start()
        return driver

    yield start
    for driver in drivers:
        driver.app.shutdown()


@pytest.fixture
def driver(launch: Callable[[], AppDriver]) -> AppDriver:
    return launch()
