"""Application shell: startup, main loop, navigation and shutdown."""

from __future__ import annotations

import logging
import random
import signal
import sys
import time
from collections.abc import Callable
from concurrent.futures import Future
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pygame

from snake_game.audio.engine import AudioEngine, open_backend
from snake_game.config import (
    ACTIVE_FPS,
    DATABASE_FILENAME,
    INACTIVE_FPS,
    MAX_FRAME_MICROSECONDS,
    data_directory,
)
from snake_game.core.difficulty import Difficulty
from snake_game.settings import Settings, SettingsService
from snake_game.storage.database import LAST_PLAYER_KEY, DatabaseHealth
from snake_game.storage.service import StorageService
from snake_game.ui import theme
from snake_game.ui.display import DisplayManager
from snake_game.ui.scenes.base import MICROSECONDS, Context, GameResult, Scene
from snake_game.ui.scenes.game import GameScene
from snake_game.ui.scenes.game_over import GameOverScene
from snake_game.ui.scenes.menu import MenuScene
from snake_game.ui.scenes.options import OptionsScene
from snake_game.ui.scenes.scoreboard import ResultsScene, ScoreboardScene
from snake_game.ui.toolkit import Toolkit

logger = logging.getLogger(__name__)

TRANSITION_SECONDS = 0.22
NOTICE_SECONDS = 6.0
LOG_FILENAME = "snake.log"
LOG_BYTES = 256_000

_HEALTH_NOTICES = {
    DatabaseHealth.RECOVERED: "The save file was damaged. A new one was started.",
    DatabaseHealth.TEMPORARY: "Scores and settings cannot be saved in this session.",
}


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Application:
    """Owns the services and the stack of open scenes."""

    def __init__(
        self,
        display: DisplayManager,
        audio: AudioEngine,
        storage: StorageService,
        settings: SettingsService,
        last_player_name: str = "",
        *,
        rng: random.Random | None = None,
        now: Callable[[], datetime] = _utc_now,
        timer_ns: Callable[[], int] = time.perf_counter_ns,
    ) -> None:
        self._display = display
        self._audio = audio
        self._storage = storage
        self._settings = settings
        self._timer_ns = timer_ns
        self._frame_limiter = pygame.time.Clock()
        self._ui = Toolkit()
        self.context = Context(
            ui=self._ui,
            audio=audio,
            settings=settings,
            storage=storage,
            navigator=self,
            rng=rng or random.Random(),
            now=now,
            last_player_name=last_player_name,
        )
        self._scenes: list[Scene] = []
        self._previous_frame: pygame.Surface | None = None
        self._transition = 0.0
        self.notice = ""
        self._notice_left = 0.0
        self._last_tick_us = 0
        self._closed = False
        self.running = False
        settings.subscribe(self._apply_settings)

    # Life cycle ---------------------------------------------------------------

    def run(self) -> int:
        """Run until the player quits; return the process exit code."""
        try:
            self.start()
            while self.running:
                self.tick()
        except KeyboardInterrupt:
            logger.info("Interrupted from the keyboard")
        except Exception:
            logger.exception("Unexpected error, closing the game")
            return 1
        finally:
            self.shutdown()
        return 0

    def start(self) -> None:
        """Open the window, start the audio and show the main menu."""
        self._open_display()
        # Pygame enables text input by default, which could route the WASD keys
        # through an input method editor. Only the name entry needs it.
        pygame.key.stop_text_input()
        self._audio.start()
        if self._storage.health in _HEALTH_NOTICES:
            self.notify(_HEALTH_NOTICES[self._storage.health])
        self._last_tick_us = self._timer_ns() // 1000
        self.running = True
        self.show_menu()

    def quit(self) -> None:
        """Ask the main loop to end.

        The Exit button, the window's close button and termination signals all
        come here; :meth:`run` then performs the one shared shutdown.
        """
        self.running = False

    def shutdown(self) -> None:
        """Release every resource once, even if releasing one of them fails."""
        if self._closed:
            return
        self._closed = True
        self.running = False
        for release in (
            self._settings.flush,
            self._audio.shutdown,
            self._storage.close,
            pygame.quit,
        ):
            try:
                release()
            except Exception:
                logger.exception("A resource could not be released cleanly")

    # Main loop ----------------------------------------------------------------

    def tick(self) -> None:
        """Process one frame."""
        now_us = self._timer_ns() // 1000
        elapsed_us = min(now_us - self._last_tick_us, MAX_FRAME_MICROSECONDS)
        self._last_tick_us = now_us
        for event in pygame.event.get():
            self.handle_event(event)
        if not self.running:
            return
        self.update(elapsed_us)
        self.draw()
        pygame.display.flip()
        visible = pygame.display.get_active()
        self._frame_limiter.tick(ACTIVE_FPS if visible else INACTIVE_FPS)

    def handle_event(self, event: pygame.event.Event) -> None:
        """Handle window events here and pass the rest to the open scene."""
        if event.type == pygame.QUIT:
            self.quit()
        elif event.type == pygame.VIDEORESIZE:
            self._display.handle_resize()
        elif self.running:
            self.scene.handle_event(event)

    def update(self, elapsed_us: int) -> None:
        """Advance the services and the visible scene."""
        if self._display.surface.get_size() != self._ui.size:
            self._relayout()
        seconds = elapsed_us / MICROSECONDS
        self._audio.update()
        self._settings.tick(seconds)
        self._transition = max(0.0, self._transition - seconds / TRANSITION_SECONDS)
        self._notice_left = max(0.0, self._notice_left - seconds)
        self.scene.update(elapsed_us)

    def draw(self) -> None:
        """Draw the visible scene, the screen transition and the notice."""
        surface = self._display.surface
        self.scene.draw(surface)
        if self._previous_frame is not None:
            if self._transition > 0:
                self._previous_frame.set_alpha(round(255 * self._transition))
                surface.blit(self._previous_frame, (0, 0))
            else:
                self._previous_frame = None
        if self._notice_left > 0:
            self._draw_notice(surface)

    def _draw_notice(self, surface: pygame.Surface) -> None:
        ui = self._ui
        width = ui.text_width(self.notice, theme.SIZE_SMALL) + ui.px(32)
        area = pygame.Rect(0, ui.px(6), width, ui.px(30))
        area.centerx = surface.get_rect().centerx
        ui.outlined_box(surface, area, theme.PANEL_RAISED, theme.GOLD, 10)
        ui.text(surface, self.notice, theme.SIZE_SMALL, theme.TEXT, area.center, "center")

    def notify(self, message: str) -> None:
        """Show a short message at the top of the window for a while."""
        self.notice = message
        self._notice_left = NOTICE_SECONDS

    # Settings and display -----------------------------------------------------

    def _apply_settings(self, old: Settings, new: Settings) -> None:
        if old.music_volume != new.music_volume:
            self._audio.set_music_volume(new.music_volume)
        if old.effects_volume != new.effects_volume:
            self._audio.set_effects_volume(new.effects_volume)
        if new.display_mode is not self._display.mode:
            self._open_display()

    def _open_display(self) -> None:
        wanted = self._settings.current.display_mode
        actual = self._display.apply(wanted)
        self._relayout()
        if actual is not wanted:
            self.notify("This display mode is not available here.")
            self._settings.update(display_mode=actual)

    def _relayout(self) -> None:
        self._ui.resize(self._display.surface.get_size())
        self._previous_frame = None
        for scene in self._scenes:
            scene.layout()

    # Navigation ---------------------------------------------------------------

    @property
    def scene(self) -> Scene:
        """Return the visible scene."""
        return self._scenes[-1]

    def _change_scenes(self, scenes: list[Scene]) -> None:
        """Replace the stack and fade from the last picture to the new one."""
        if self._scenes:
            self.scene.leave()
            self._previous_frame = self._display.surface.copy()
            self._transition = 1.0
        self._scenes = scenes
        self.scene.enter()

    def start_game(self) -> None:
        """Start a new game with the selected difficulty."""
        self._change_scenes([GameScene(self.context)])

    def show_menu(self) -> None:
        """Show the main menu."""
        self._change_scenes([MenuScene(self.context)])

    def open_options(self) -> None:
        """Open the options; an interrupted game stays in the stack."""
        self._change_scenes([*self._scenes, OptionsScene(self.context)])

    def open_scoreboard(self) -> None:
        """Open the scoreboard."""
        self._change_scenes([*self._scenes, ScoreboardScene(self.context)])

    def go_back(self) -> None:
        """Return to the scene below the visible one."""
        self._change_scenes(self._scenes[:-1])

    def show_game_over(self, result: GameResult, backdrop: Scene) -> None:
        """Ask for the player's name."""
        self._change_scenes([GameOverScene(self.context, result, backdrop)])

    def show_results(self, difficulty: Difficulty, saved: Future[int]) -> None:
        """Show the leaderboard of the finished game."""
        self._change_scenes([ResultsScene(self.context, difficulty, saved)])


def create_application(directory: Path) -> Application:
    """Create all services and wire them together."""
    # Only the needed subsystems: pygame.init() would also open the audio
    # device, which is the audio backend's job.
    pygame.display.init()
    pygame.font.init()
    display = DisplayManager()
    storage = StorageService(directory / DATABASE_FILENAME)
    stored = storage.load_settings()
    settings = SettingsService(Settings.from_storage(stored), storage.save_settings)
    audio = AudioEngine(
        open_backend(),
        settings.current.music_volume,
        settings.current.effects_volume,
    )
    return Application(display, audio, storage, settings, stored.get(LAST_PLAYER_KEY, ""))


def configure_logging(directory: Path) -> None:
    """Log to a small rotating file, and to the console in any case."""
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(directory / LOG_FILENAME, maxBytes=LOG_BYTES, backupCount=1)
        )
    except OSError as error:
        print(f"No log file: {error}", file=sys.stderr)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def install_signal_handlers(application: Application) -> None:
    """Let Ctrl+C and termination requests close the game normally."""
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: application.quit())


def main() -> int:
    """Run the game and return the process exit code."""
    directory = data_directory()
    configure_logging(directory)
    try:
        application = create_application(directory)
    except Exception:
        logger.exception("The game could not start")
        pygame.quit()
        return 1
    install_signal_handlers(application)
    return application.run()
