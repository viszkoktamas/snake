"""Window creation, display modes and the minimum window size."""

from __future__ import annotations

import ctypes
import logging
from pathlib import Path

import pygame
from pygame._sdl2.video import WINDOWPOS_CENTERED, Window

from snake_game.config import APP_TITLE, DEFAULT_WINDOW_SIZE, MIN_WINDOW_SIZE
from snake_game.core.direction import Direction
from snake_game.core.game import Cell
from snake_game.settings import DisplayMode
from snake_game.ui import theme
from snake_game.ui.board_view import SnakePainter

logger = logging.getLogger(__name__)

# Where Pygame wheels place the SDL library, relative to site-packages.
_SDL_LIBRARIES = (
    "pygame/SDL2.dll",
    "pygame.libs/libSDL2-2*.so*",
    "pygame/.dylibs/libSDL2-2*.dylib",
)


class DisplayManager:
    """Owns the window. Content lives elsewhere and survives mode changes."""

    def __init__(self) -> None:
        self.mode = DisplayMode.WINDOWED
        self._window_size = DEFAULT_WINDOW_SIZE
        # The newest wrapper must stay referenced. It registers itself with the
        # SDL window, and Pygame 2.6.1 follows that raw pointer when it creates
        # window events, even if Python has already freed the wrapper.
        self._window: Window | None = None
        pygame.display.set_caption(APP_TITLE)
        pygame.display.set_icon(make_icon())

    @property
    def surface(self) -> pygame.Surface:
        """Return the surface to draw on; it changes with every resize."""
        return pygame.display.get_surface()

    def apply(self, mode: DisplayMode) -> DisplayMode:
        """Switch to a mode and return the one really in use.

        If the system refuses a fullscreen mode the game stays playable in a
        window.
        """
        try:
            self._open(mode)
        except pygame.error:
            if mode is DisplayMode.WINDOWED:
                raise
            logger.exception("Display mode %s failed, using a window", mode)
            mode = DisplayMode.WINDOWED
            self._open(mode)
        self.mode = mode
        return mode

    def handle_resize(self) -> None:
        """Remember the size of a resized window and enforce the minimum.

        The operating system normally enforces it already; enlarging the
        window here covers systems where that is not possible.
        """
        if self.mode is not DisplayMode.WINDOWED:
            return
        width, height = self.surface.get_size()
        self._window_size = (
            max(width, MIN_WINDOW_SIZE[0]),
            max(height, MIN_WINDOW_SIZE[1]),
        )
        if self._window_size != (width, height):
            self._set_window(self._window_size)

    def _open(self, mode: DisplayMode) -> None:
        if mode is DisplayMode.WINDOWED:
            self._set_window(self._window_size)
            self._current_window().position = WINDOWPOS_CENTERED
            return
        desktop = pygame.display.get_desktop_sizes()[0]
        if mode is DisplayMode.FULLSCREEN:
            pygame.display.set_mode(desktop, pygame.FULLSCREEN)
        else:
            pygame.display.set_mode(desktop, pygame.NOFRAME)
            self._current_window().position = (0, 0)

    def _set_window(self, size: tuple[int, int]) -> None:
        surface = pygame.display.set_mode(size, pygame.RESIZABLE)
        if surface.get_size() != size:
            # Leaving fullscreen can keep the old size; asking again, now as a
            # normal window, applies the requested one.
            pygame.display.set_mode(size, pygame.RESIZABLE)
        limit_window_size(self._current_window().id, MIN_WINDOW_SIZE)

    def _current_window(self) -> Window:
        self._window = Window.from_display_module()
        return self._window


def limit_window_size(
    window_id: int, minimum: tuple[int, int], site_packages: Path | None = None
) -> bool:
    """Let the operating system stop the window from getting any smaller.

    Pygame does not expose SDL_SetWindowMinimumSize, so it is called in the
    SDL library that Pygame has already loaded. Returns whether that worked;
    :meth:`DisplayManager.handle_resize` is the fallback.
    """
    root = site_packages or Path(pygame.__file__).parent.parent
    for pattern in _SDL_LIBRARIES:
        for path in root.glob(pattern):
            try:
                sdl = ctypes.CDLL(str(path))
            except OSError:
                logger.warning("Could not access SDL at %s", path)
                continue
            sdl.SDL_GetWindowFromID.restype = ctypes.c_void_p
            window = sdl.SDL_GetWindowFromID(window_id)
            sdl.SDL_SetWindowMinimumSize(ctypes.c_void_p(window), *minimum)
            return True
    return False


def make_icon() -> pygame.Surface:
    """Draw the window icon: a small snake about to eat."""
    cell = 16
    icon = pygame.Surface((4 * cell, 4 * cell), pygame.SRCALPHA)
    pygame.draw.rect(icon, theme.PANEL, icon.get_rect(), border_radius=cell)
    painter = SnakePainter(cell)
    body = [Cell(1, 1), Cell(0, 1), Cell(0, 2), Cell(1, 2), Cell(2, 2)]
    painter.draw_snake(icon, (cell // 2, 0), body, Direction.RIGHT)
    painter.draw_food(icon, (cell // 4, 0), Cell(2, 1), 0.0)
    return icon
