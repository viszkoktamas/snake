"""Resolution-independent drawing helpers with cached results."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

import pygame

from snake_game.config import MIN_WINDOW_SIZE
from snake_game.ui import theme
from snake_game.ui.theme import Color

Anchor = Literal[
    "topleft", "midleft", "bottomleft", "midtop", "center", "midbottom",
    "topright", "midright", "bottomright",
]  # fmt: skip

SUPERSAMPLING = 4
ELLIPSIS = "\u2026"
# Used where Segoe UI is missing: the first installed family, otherwise the font
# bundled with Pygame.
FONT_FAMILIES = "avenirnext,inter,helveticaneue,ubuntu,notosans,dejavusans"
WINDOWS_FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"


def find_font(*, bold: bool, windows_fonts: Path = WINDOWS_FONTS) -> str | None:
    """Return the best installed interface font, or None for the bundled one."""
    # Pygame confuses the light cut of Segoe UI with the regular one, so the
    # file is looked up directly.
    segoe = windows_fonts / ("segoeuib.ttf" if bold else "segoeui.ttf")
    if segoe.is_file():
        return str(segoe)
    return pygame.font.match_font(FONT_FAMILIES, bold=bold)


class Toolkit:
    """Draws text and shapes at the scale of the current window.

    All lengths passed in are design units: pixels at the minimum window size.
    """

    def __init__(self, size: tuple[int, int] = MIN_WINDOW_SIZE) -> None:
        self._font_files = {bold: find_font(bold=bold) for bold in (False, True)}
        self._font = lru_cache(maxsize=64)(self._load_font)
        self._rendered = lru_cache(maxsize=512)(self._render_text)
        self.resize(size)

    def resize(self, size: tuple[int, int]) -> None:
        """Adopt a new window size."""
        self.size = size
        self.scale = min(size[0] / MIN_WINDOW_SIZE[0], size[1] / MIN_WINDOW_SIZE[1])
        self._backdrop: pygame.Surface | None = None

    def px(self, length: float) -> int:
        """Convert design units to pixels, never below one pixel."""
        return max(1, round(length * self.scale))

    def place(self, x: float, y: float, width: float, height: float) -> pygame.Rect:
        """Map a rectangle of the design frame to the window.

        The frame is the minimum window size; it is scaled up and centred, so
        a layout that fits into it fits into every window.
        """
        left = (self.size[0] - MIN_WINDOW_SIZE[0] * self.scale) / 2
        top = (self.size[1] - MIN_WINDOW_SIZE[1] * self.scale) / 2
        return pygame.Rect(
            round(left + x * self.scale),
            round(top + y * self.scale),
            self.px(width),
            self.px(height),
        )

    def background(self, surface: pygame.Surface) -> None:
        """Fill the window with the soft vertical gradient of the theme."""
        if self._backdrop is None:
            width, height = self.size
            self._backdrop = pygame.Surface(self.size)
            for y in range(height):
                centre_distance = abs(2 * y / height - 1)
                color = theme.mix(theme.BACKGROUND, theme.BACKGROUND_EDGE, centre_distance)
                self._backdrop.fill(color, (0, y, width, 1))
        surface.blit(self._backdrop, (0, 0))

    def text(
        self,
        surface: pygame.Surface,
        content: str,
        size: float,
        color: Color,
        position: tuple[int, int],
        anchor: Anchor = "topleft",
        *,
        bold: bool = False,
        max_width: int | None = None,
    ) -> pygame.Rect:
        """Draw one line of text and return the area it covers."""
        if max_width is not None:
            content = self.fit(content, size, max_width, bold=bold)
        image = self._rendered(content, self.px(size), color, bold)
        area = image.get_rect()
        setattr(area, anchor, position)
        surface.blit(image, area)
        return area

    def text_width(self, content: str, size: float, *, bold: bool = False) -> int:
        """Return the width in pixels of a line of text."""
        return self._font(self.px(size), bold).size(content)[0]

    def fit(self, content: str, size: float, max_width: int, *, bold: bool = False) -> str:
        """Shorten text with an ellipsis until it fits the width."""
        if self.text_width(content, size, bold=bold) <= max_width:
            return content
        while content and (
            self.text_width(content + ELLIPSIS, size, bold=bold) > max_width
        ):
            content = content[:-1]
        return content.rstrip() + ELLIPSIS

    def box(
        self,
        surface: pygame.Surface,
        rect: pygame.Rect,
        color: Color,
        radius: float = theme.RADIUS,
    ) -> None:
        """Draw a filled rectangle with smooth round corners."""
        surface.blit(smooth_box(rect.size, color, self.px(radius)), rect)

    def outlined_box(
        self,
        surface: pygame.Surface,
        rect: pygame.Rect,
        fill: Color,
        line: Color,
        radius: float = theme.RADIUS,
        thickness: float = 1.5,
    ) -> None:
        """Draw a filled rounded rectangle with an outline inside its area."""
        width = self.px(thickness)
        surface.blit(smooth_box(rect.size, line, self.px(radius)), rect)
        inner = rect.inflate(-2 * width, -2 * width)
        radius_inside = max(0, self.px(radius) - width)
        surface.blit(smooth_box(inner.size, fill, radius_inside), inner)

    def dim(self, surface: pygame.Surface, opacity: int) -> None:
        """Darken the whole screen, e.g. behind a dialog."""
        veil = pygame.Surface(surface.get_size())
        veil.fill(theme.BACKGROUND_EDGE)
        veil.set_alpha(opacity)
        surface.blit(veil, (0, 0))

    def _load_font(self, pixels: int, bold: bool) -> pygame.font.Font:
        return pygame.font.Font(self._font_files[bold], pixels)

    def _render_text(
        self, content: str, pixels: int, color: Color, bold: bool
    ) -> pygame.Surface:
        return self._font(pixels, bold).render(content, True, color)


@lru_cache(maxsize=256)
def smooth_box(size: tuple[int, int], color: Color, radius: int) -> pygame.Surface:
    """Return an anti-aliased rounded rectangle; callers must not modify it.

    Pygame draws hard-edged corners, so the shape is drawn enlarged and then
    scaled down. Transparent pixels keep the colour to avoid dark fringes.
    """
    width, height = max(1, size[0]), max(1, size[1])
    large = pygame.Surface((width * SUPERSAMPLING, height * SUPERSAMPLING), pygame.SRCALPHA)
    large.fill((*color, 0))
    pygame.draw.rect(large, color, large.get_rect(), border_radius=radius * SUPERSAMPLING)
    return pygame.transform.smoothscale(large, (width, height))
