"""Main menu."""

from __future__ import annotations

from collections.abc import Callable

import pygame

from snake_game.audio.effects import Effect
from snake_game.core.direction import Direction
from snake_game.core.game import Cell
from snake_game.ui import theme
from snake_game.ui.board_view import SnakePainter
from snake_game.ui.scenes.base import MICROSECONDS, Context, Scene
from snake_game.ui.widgets import Button, FocusGroup

ORNAMENT_CELLS = 10
ORNAMENT_LENGTH = 16
ORNAMENT_SPEED = 7
ORNAMENT_FOOD_SPACING = 23


def ornament_path() -> list[Cell]:
    """Return a closed walk that visits every cell of the ornament once."""
    path: list[Cell] = []
    for y in range(ORNAMENT_CELLS):
        columns = range(1, ORNAMENT_CELLS)
        path += [Cell(x, y) for x in (columns if y % 2 == 0 else reversed(columns))]
    path += [Cell(0, y) for y in reversed(range(ORNAMENT_CELLS))]
    return path


class MenuScene(Scene):
    """Title, the four main buttons and a small animated snake."""

    def __init__(self, context: Context) -> None:
        self._context = context
        navigator = context.navigator
        self.play = self._button("Play", navigator.start_game, primary=True)
        self.scoreboard = self._button("Scoreboard", navigator.open_scoreboard)
        self.options = self._button("Options", navigator.open_options)
        self.exit = self._button("Exit", navigator.quit)
        self.group = FocusGroup(
            (self.play, self.scoreboard, self.options, self.exit), context.audio.play
        )
        self._path = ornament_path()
        self._seconds = 0.0
        self.layout()

    def _button(
        self, label: str, action: Callable[[], None], *, primary: bool = False
    ) -> Button:
        def click() -> None:
            self._context.audio.play(Effect.CLICK)
            action()

        return Button(label, click, primary=primary)

    def enter(self) -> None:
        """Forget presses from an earlier visit."""
        self.group.reset()

    def layout(self) -> None:
        """Place the button column and the ornament."""
        ui = self._context.ui
        for index, button in enumerate(self.group.widgets):
            button.rect = ui.place(90, 236 + index * 68, 290, 56)
        self._ornament = ui.place(474, 152, 316, 316)
        self._painter = SnakePainter(self._ornament.width // ORNAMENT_CELLS)

    def handle_event(self, event: pygame.event.Event) -> None:
        """Forward input to the buttons."""
        self.group.handle_event(event)

    def update(self, elapsed_us: int) -> None:
        """Advance the animations."""
        seconds = elapsed_us / MICROSECONDS
        self._seconds += seconds
        self.group.update(seconds)

    def draw(self, surface: pygame.Surface) -> None:
        """Draw the menu."""
        ui = self._context.ui
        ui.background(surface)
        title = ui.place(88, 92, 0, 0).topleft
        ui.text(surface, "Snake", theme.SIZE_DISPLAY, theme.TEXT, title, bold=True)
        difficulty = self._context.settings.current.difficulty
        footer = ui.place(92, 526, 14, 14)
        ui.box(surface, footer, theme.DIFFICULTY_COLORS[difficulty], 7)
        ui.text(
            surface,
            f"{difficulty.label} difficulty",
            theme.SIZE_SMALL,
            theme.TEXT_MUTED,
            (footer.right + ui.px(8), footer.centery),
            "midleft",
        )
        self._draw_ornament(surface)
        self.group.draw(surface, ui)

    def _draw_ornament(self, surface: pygame.Surface) -> None:
        ui, cell = self._context.ui, self._painter.cell
        frame = self._ornament.inflate(ui.px(28), ui.px(28))
        ui.outlined_box(surface, frame, theme.BOARD, theme.PANEL_LINE, 18)
        position = int(self._seconds * ORNAMENT_SPEED)
        count = len(self._path)
        body = [self._path[(position - i) % count] for i in range(ORNAMENT_LENGTH)]
        direction = next(d for d in Direction if body[1].neighbour(d) == body[0])
        origin = self._ornament.topleft
        band = pygame.Surface((cell * ORNAMENT_CELLS, cell), pygame.SRCALPHA)
        band.fill((*theme.HIGHLIGHT, 30))
        surface.blit(band, (origin[0], origin[1] + body[0].y * cell))
        column = pygame.transform.rotate(band, 90)
        surface.blit(column, (origin[0] + body[0].x * cell, origin[1]))
        ahead = ORNAMENT_FOOD_SPACING - position % ORNAMENT_FOOD_SPACING
        food = self._path[(position + ahead) % count]
        self._painter.draw_food(surface, origin, food, 0.4)
        self._painter.draw_snake(surface, origin, body, direction)
