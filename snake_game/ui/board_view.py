"""Rendering of the board, the highlight, the snake and the food."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import pygame

from snake_game.config import BOARD_COLUMNS, BOARD_ROWS
from snake_game.core.direction import Direction
from snake_game.core.game import Cell
from snake_game.core.highlight import Highlight
from snake_game.ui import theme
from snake_game.ui.theme import Color
from snake_game.ui.toolkit import SUPERSAMPLING, smooth_box

HIGHLIGHT_OPACITY = 34
HIGHLIGHT_CORE_OPACITY = 30
GRADIENT_STEPS = 24
CHECKER_CELLS = 5


@dataclass(frozen=True)
class BoardGeometry:
    """Placement of the logical board on the screen."""

    left: int
    top: int
    cell: int

    @classmethod
    def fit(cls, area: pygame.Rect) -> BoardGeometry:
        """Return the largest centred board with whole-pixel square cells."""
        cell = max(1, min(area.width // BOARD_COLUMNS, area.height // BOARD_ROWS))
        return cls(
            left=area.centerx - cell * BOARD_COLUMNS // 2,
            top=area.centery - cell * BOARD_ROWS // 2,
            cell=cell,
        )

    @property
    def rect(self) -> pygame.Rect:
        """Return the playable area, without the border."""
        return pygame.Rect(
            self.left, self.top, self.cell * BOARD_COLUMNS, self.cell * BOARD_ROWS
        )

    def cell_rect(self, cell: Cell) -> pygame.Rect:
        """Return the pixels of one logical cell."""
        return pygame.Rect(
            self.left + cell.x * self.cell,
            self.top + cell.y * self.cell,
            self.cell,
            self.cell,
        )

    def row_rect(self, row: int) -> pygame.Rect:
        """Return the pixels of a whole row."""
        return pygame.Rect(
            self.left, self.top + row * self.cell, self.rect.width, self.cell
        )

    def column_rect(self, column: int) -> pygame.Rect:
        """Return the pixels of a whole column."""
        return pygame.Rect(
            self.left + column * self.cell, self.top, self.cell, self.rect.height
        )


class SnakePainter:
    """Draws snakes and food from cached sprites of one cell size."""

    def __init__(self, cell: int) -> None:
        self.cell = cell
        self._segments: dict[tuple[int, frozenset[Direction]], pygame.Surface] = {}
        self._food = self._make_food()
        self._tint = smooth_box((cell, cell), theme.CORAL, round(cell * 0.38)).copy()

    def draw_snake(
        self,
        surface: pygame.Surface,
        origin: tuple[int, int],
        body: Sequence[Cell],
        direction: Direction,
        flash: float = 0.0,
    ) -> None:
        """Draw a connected body, head first; ``flash`` (0 to 1) tints it."""
        last = len(body) - 1
        sprites = []
        for index, cell in enumerate(body):
            links = set()
            if index > 0:
                links.add(_side_towards(cell, body[index - 1]))
            if index < last:
                links.add(_side_towards(cell, body[index + 1]))
            shade = round(GRADIENT_STEPS * index / max(1, last))
            sprite = self._segment(shade, frozenset(links))
            sprites.append((sprite, self._at(origin, cell)))
        surface.blits(sprites)
        if flash > 0:
            self._tint.set_alpha(round(255 * flash))
            surface.blits([(self._tint, self._at(origin, cell)) for cell in body])
        self._draw_eyes(surface, self._at(origin, body[0]), direction)

    def draw_food(
        self, surface: pygame.Surface, origin: tuple[int, int], cell: Cell, pulse: float
    ) -> None:
        """Draw the food with a glow that breathes as ``pulse`` goes 0 to 1."""
        x, y = self._at(origin, cell)
        half = self.cell // 2
        radius = round(self.cell * (0.9 + 0.35 * pulse))
        glow = smooth_box((2 * radius, 2 * radius), theme.CORAL, radius).copy()
        glow.set_alpha(48)
        surface.blit(glow, (x + half - radius, y + half - radius))
        surface.blit(self._food, (x, y))

    def _at(self, origin: tuple[int, int], cell: Cell) -> tuple[int, int]:
        return origin[0] + cell.x * self.cell, origin[1] + cell.y * self.cell

    def _segment(self, shade: int, links: frozenset[Direction]) -> pygame.Surface:
        key = (shade, links)
        if key not in self._segments:
            color = theme.mix(theme.LEAF, theme.LEAF_DEEP, shade / GRADIENT_STEPS)
            self._segments[key] = self._make_segment(color, links)
        return self._segments[key]

    def _make_segment(self, color: Color, links: frozenset[Direction]) -> pygame.Surface:
        """Return a rounded body piece that reaches the edge on linked sides."""
        size = self.cell * SUPERSAMPLING
        sprite = pygame.Surface((size, size), pygame.SRCALPHA)
        sprite.fill((*color, 0))
        gap = round(size * 0.08)
        core = sprite.get_rect().inflate(-2 * gap, -2 * gap)
        pygame.draw.rect(sprite, color, core, border_radius=round(size * 0.38))
        half = size // 2
        arms = {
            Direction.LEFT: pygame.Rect(0, core.top, half, core.height),
            Direction.RIGHT: pygame.Rect(half, core.top, size - half, core.height),
            Direction.UP: pygame.Rect(core.left, 0, core.width, half),
            Direction.DOWN: pygame.Rect(core.left, half, core.width, size - half),
        }
        for side in links:
            pygame.draw.rect(sprite, color, arms[side])
        return pygame.transform.smoothscale(sprite, (self.cell, self.cell))

    def _make_food(self) -> pygame.Surface:
        size = self.cell * SUPERSAMPLING
        sprite = pygame.Surface((size, size), pygame.SRCALPHA)
        sprite.fill((*theme.CORAL, 0))
        pygame.draw.circle(sprite, theme.CORAL, (size * 0.5, size * 0.56), size * 0.42)
        shine = theme.mix(theme.CORAL, theme.TEXT, 0.7)
        pygame.draw.circle(sprite, shine, (size * 0.36, size * 0.42), size * 0.1)
        leaf = pygame.Rect(size * 0.5, 0, size * 0.34, size * 0.2)
        pygame.draw.ellipse(sprite, theme.LEAF, leaf)
        return pygame.transform.smoothscale(sprite, (self.cell, self.cell))

    def _draw_eyes(
        self, surface: pygame.Surface, corner: tuple[int, int], direction: Direction
    ) -> None:
        size = max(1, round(self.cell * 0.2))
        centre_x = corner[0] + self.cell / 2 + direction.dx * self.cell * 0.14
        centre_y = corner[1] + self.cell / 2 + direction.dy * self.cell * 0.14
        for side in (-1, 1):
            # The eyes sit on both sides of the movement axis.
            x = centre_x + side * direction.dy * self.cell * 0.2
            y = centre_y + side * direction.dx * self.cell * 0.2
            eye = (round(x - size / 2), round(y - size / 2), size, size)
            pygame.draw.rect(surface, theme.BACKGROUND_EDGE, eye, border_radius=size // 2)


def _side_towards(cell: Cell, other: Cell) -> Direction:
    """Return the side where two adjacent cells touch, across edges too."""
    sides = {cell.neighbour(direction): direction for direction in Direction}
    return sides[other]


class BoardView:
    """Draws a complete board; static parts are rendered once per size."""

    def __init__(self, geometry: BoardGeometry, border: int) -> None:
        self.geometry = geometry
        self.border = border
        self.painter = SnakePainter(geometry.cell)
        self._tiles = self._make_tiles()
        length = geometry.rect.width
        self._row_band = _make_band((length, geometry.cell))
        self._column_band = _make_band((geometry.cell, length))

    @property
    def frame_rect(self) -> pygame.Rect:
        """Return the board including its border, which lies fully outside."""
        return self.geometry.rect.inflate(2 * self.border, 2 * self.border)

    def draw(
        self,
        surface: pygame.Surface,
        body: Sequence[Cell],
        direction: Direction,
        food: Cell | None,
        seconds: float,
        flash: float = 0.0,
    ) -> None:
        """Draw border, tiles, highlight, food and snake, back to front."""
        geometry = self.geometry
        pygame.draw.rect(surface, theme.BOARD_BORDER, self.frame_rect, self.border)
        previous_clip = surface.get_clip()
        surface.set_clip(geometry.rect.clip(previous_clip))
        surface.blit(self._tiles, geometry.rect)
        highlight = Highlight.at(body[0])
        surface.blit(self._row_band, geometry.row_rect(highlight.row))
        surface.blit(self._column_band, geometry.column_rect(highlight.column))
        origin = (geometry.left, geometry.top)
        if food is not None:
            pulse = 0.5 + 0.5 * math.sin(seconds * 4)
            self.painter.draw_food(surface, origin, food, pulse)
        self.painter.draw_snake(surface, origin, body, direction, flash)
        surface.set_clip(previous_clip)

    def _make_tiles(self) -> pygame.Surface:
        """Return the board background: a faint check of 5 x 5 cell tiles."""
        tiles = pygame.Surface(self.geometry.rect.size)
        tiles.fill(theme.BOARD)
        side = CHECKER_CELLS * self.geometry.cell
        for row in range(BOARD_ROWS // CHECKER_CELLS):
            for column in range(row % 2, BOARD_COLUMNS // CHECKER_CELLS, 2):
                tiles.fill(theme.BOARD_ALTERNATE, (column * side, row * side, side, side))
        return tiles


def _make_band(size: tuple[int, int]) -> pygame.Surface:
    """Return a translucent strip that is brighter along its centre line."""
    band = pygame.Surface(size, pygame.SRCALPHA)
    band.fill((*theme.HIGHLIGHT, HIGHLIGHT_OPACITY))
    shrink = -2 * (min(size) // 4)
    core = band.get_rect().inflate((0, shrink) if size[0] > size[1] else (shrink, 0))
    band.fill((*theme.HIGHLIGHT, HIGHLIGHT_OPACITY + HIGHLIGHT_CORE_OPACITY), core)
    return band
