"""The running game: board, status panel and pause dialog."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future

import pygame

from snake_game.audio.effects import Effect
from snake_game.core.direction import Direction
from snake_game.core.engine import GameEngine
from snake_game.core.game import GameState, StepResult
from snake_game.storage.database import ScoreEntry
from snake_game.ui import theme
from snake_game.ui.board_view import BoardGeometry, BoardView
from snake_game.ui.particles import Sparks
from snake_game.ui.scenes.base import MICROSECONDS, Context, GameResult, Scene
from snake_game.ui.widgets import Button, FocusGroup

DIRECTION_KEYS = {
    pygame.K_UP: Direction.UP,
    pygame.K_w: Direction.UP,
    pygame.K_DOWN: Direction.DOWN,
    pygame.K_s: Direction.DOWN,
    pygame.K_LEFT: Direction.LEFT,
    pygame.K_a: Direction.LEFT,
    pygame.K_RIGHT: Direction.RIGHT,
    pygame.K_d: Direction.RIGHT,
}
PAUSE_KEYS = (pygame.K_ESCAPE, pygame.K_p)

MARGIN = 36
VERTICAL_MARGIN = 50
PANEL_WIDTH = 240
BORDER = 3
# Pause between the collision and the game-over dialog.
ENDING_SECONDS = 0.9
SCORE_GLOW_SECONDS = 0.4
HINTS = (
    "Arrow keys or WASD to steer",
    "Hold the direction to sprint",
    "Esc to pause",
)


class GameScene(Scene):
    """Connects the engine to keyboard, sound and screen."""

    def __init__(self, context: Context, engine: GameEngine | None = None) -> None:
        self._context = context
        settings = context.settings.current
        self.engine = engine or GameEngine(
            settings.difficulty, settings.boost_percent, context.rng
        )
        self.paused = False
        self.resume = self._button("Resume", self._resume, primary=True)
        self.options = self._button("Options", context.navigator.open_options)
        self.menu = self._button("Main Menu", context.navigator.show_menu)
        self.group = FocusGroup((self.resume, self.options, self.menu), context.audio.play)
        self.sparks = Sparks()
        self.best = 0
        self._best_query: Future[list[ScoreEntry]] | None = context.storage.leaderboard(
            self.engine.difficulty
        )
        self._seconds = 0.0
        self._score_glow = 0.0
        self._ending_for = 0.0
        self.layout()

    def _button(
        self, label: str, action: Callable[[], None], *, primary: bool = False
    ) -> Button:
        def click() -> None:
            self._context.audio.play(Effect.CLICK)
            action()

        return Button(label, click, primary=primary)

    # Scene life cycle ---------------------------------------------------------

    def enter(self) -> None:
        """Forget mouse presses from before another screen was open."""
        self.group.reset()

    def layout(self) -> None:
        """Fit the board next to the status panel and centre the pair."""
        ui = self._context.ui
        width, height = ui.size
        gap, panel_width = ui.px(MARGIN), ui.px(PANEL_WIDTH)
        room = pygame.Rect(
            0, 0, width - 3 * gap - panel_width, height - 2 * ui.px(VERTICAL_MARGIN)
        )
        area = BoardGeometry.fit(room).rect
        area.left = (width - area.width - gap - panel_width) // 2
        area.top = (height - area.height) // 2
        self.board = BoardView(BoardGeometry.fit(area), ui.px(BORDER))
        frame = self.board.frame_rect
        self.panel = pygame.Rect(area.right + gap, frame.top, panel_width, frame.height)
        for index, button in enumerate(self.group.widgets):
            button.rect = ui.place(310, 262 + index * 66, 260, 54)

    # Input --------------------------------------------------------------------

    def handle_event(self, event: pygame.event.Event) -> None:
        """Steer, pause, or operate the pause dialog."""
        if event.type == pygame.KEYUP:
            self.engine.release(event.key)
        elif event.type == pygame.WINDOWFOCUSLOST:
            self.pause()
        elif event.type == pygame.KEYDOWN and event.key in PAUSE_KEYS:
            if self.paused:
                self._context.audio.play(Effect.CLICK)
                self._resume()
            else:
                self.pause()
        elif self.paused:
            self.group.handle_event(event)
        elif event.type == pygame.KEYDOWN and event.key in DIRECTION_KEYS:
            self.engine.press(event.key, DIRECTION_KEYS[event.key])

    def pause(self) -> None:
        """Freeze a running game.

        Keys count as released: their release could happen on another screen
        or in another window, which would leave the boost stuck.
        """
        self.engine.release_all()
        if self.engine.game.running and not self.paused:
            self.paused = True
            self.group.focus(0)

    def _resume(self) -> None:
        self.paused = False

    # Time ---------------------------------------------------------------------

    def update(self, elapsed_us: int) -> None:
        """Advance the simulation and the decoration around it."""
        seconds = elapsed_us / MICROSECONDS
        self._receive_best()
        self.engine.set_boost_percent(self._context.settings.current.boost_percent)
        if self.paused:
            self.group.update(seconds)
            return
        self._seconds += seconds
        self._score_glow = max(0.0, self._score_glow - seconds / SCORE_GLOW_SECONDS)
        self.sparks.update(seconds)
        if not self.engine.game.running:
            self._finish(seconds)
            return
        for result in self.engine.advance(elapsed_us):
            self._react(result)

    def _react(self, result: StepResult) -> None:
        game, audio = self.engine.game, self._context.audio
        if result in (StepResult.ATE, StepResult.BOARD_FILLED):
            audio.play(Effect.EAT)
            self.sparks.burst(game.head.x + 0.5, game.head.y + 0.5)
            self._score_glow = 1.0
            self.best = max(self.best, game.score)
        elif result is StepResult.DIED:
            audio.play(Effect.GAME_OVER)

    def _finish(self, seconds: float) -> None:
        """Let the ending sink in, then ask for the player's name."""
        self._ending_for += seconds
        if self._ending_for < ENDING_SECONDS:
            return
        game = self.engine.game
        result = GameResult(
            game.score, self.engine.difficulty, game.state is GameState.BOARD_FILLED
        )
        self._context.navigator.show_game_over(result, self)

    def _receive_best(self) -> None:
        if self._best_query is None or not self._best_query.done():
            return
        finished, self._best_query = self._best_query, None
        if finished.exception() is None and finished.result():
            self.best = max(self.best, finished.result()[0].score)

    # Drawing ------------------------------------------------------------------

    @property
    def flash(self) -> float:
        """Return the strength of the collision tint."""
        if self.engine.game.state is not GameState.GAME_OVER:
            return 0.0
        return min(1.0, self._ending_for / ENDING_SECONDS * 2)

    def draw(self, surface: pygame.Surface) -> None:
        """Draw board, status panel and, if paused, the dialog."""
        ui, game, geometry = self._context.ui, self.engine.game, self.board.geometry
        ui.background(surface)
        self.board.draw(
            surface, game.body, game.direction, game.food, self._seconds, self.flash
        )
        self.sparks.draw(surface, geometry.rect, geometry.cell)
        self._draw_panel(surface)
        if self.paused:
            self._draw_pause(surface)

    def _draw_panel(self, surface: pygame.Surface) -> None:
        ui, panel, game = self._context.ui, self.panel, self.engine.game
        difficulty = self.engine.difficulty
        ui.outlined_box(surface, panel, theme.PANEL, theme.PANEL_LINE)
        left, right, top = panel.left + ui.px(20), panel.right - ui.px(20), panel.top
        ui.text(
            surface, "Score", theme.SIZE_BODY, theme.TEXT_MUTED, (left, top + ui.px(16))
        )
        ui.text(
            surface,
            str(game.score),
            theme.SIZE_SCORE,
            theme.mix(theme.TEXT, theme.GOLD, round(self._score_glow * 10) / 10),
            (left, top + ui.px(68)),
            "midleft",
            bold=True,
        )
        rows = (
            ("Best", str(self.best), theme.TEXT),
            ("Length", str(game.length), theme.TEXT),
            ("Difficulty", difficulty.label, theme.DIFFICULTY_COLORS[difficulty]),
            ("Speed", f"{self.engine.speed:.1f} cells/s", theme.TEXT),
        )
        for index, (label, value, color) in enumerate(rows):
            y = top + ui.px(128 + index * 32)
            ui.text(surface, label, theme.SIZE_BODY, theme.TEXT_MUTED, (left, y), "midleft")
            ui.text(
                surface, value, theme.SIZE_BODY, color, (right, y), "midright", bold=True
            )
        self._draw_sprint(surface, left, top + ui.px(254), right - left)
        for index, hint in enumerate(HINTS):
            ui.text(
                surface,
                hint,
                theme.SIZE_SMALL,
                theme.TEXT_MUTED,
                (left, top + ui.px(340 + index * 25)),
                max_width=right - left,
            )

    def _draw_sprint(
        self, surface: pygame.Surface, left: int, top: int, width: int
    ) -> None:
        """Draw the sprint indicator, which lights up while boosting."""
        ui, active = self._context.ui, self.engine.boosting
        area = pygame.Rect(left, top, width, ui.px(58))
        fill, line, ink = theme.BACKGROUND, theme.PANEL_LINE, theme.TEXT_MUTED
        if active:
            fill, line, ink = theme.GOLD, theme.GOLD, theme.TEXT_ON_ACCENT
        ui.outlined_box(surface, area, fill, line)
        inset = ui.px(14)
        percent = f"{self._context.settings.current.boost_percent}%"
        size = theme.SIZE_HEADING
        start = (area.left + inset, area.centery)
        end = (area.right - inset, area.centery)
        ui.text(surface, "Sprint", size, ink, start, "midleft", bold=True)
        ui.text(surface, percent, size, ink, end, "midright", bold=True)

    def _draw_pause(self, surface: pygame.Surface) -> None:
        ui = self._context.ui
        ui.dim(surface, 170)
        panel = ui.place(270, 170, 340, 310)
        ui.outlined_box(surface, panel, theme.PANEL, theme.PANEL_LINE, 18)
        ui.text(
            surface,
            "Paused",
            theme.SIZE_TITLE,
            theme.TEXT,
            (panel.centerx, panel.top + ui.px(48)),
            "center",
            bold=True,
        )
        self.group.draw(surface, ui)
