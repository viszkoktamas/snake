"""Scoreboard from the main menu, and the leaderboard shown after a game."""

from __future__ import annotations

from concurrent.futures import Future

import pygame

from snake_game.audio.effects import Effect
from snake_game.core.difficulty import Difficulty
from snake_game.ui import theme
from snake_game.ui.leaderboard_table import LeaderboardTable
from snake_game.ui.scenes.base import MICROSECONDS, Context, Scene
from snake_game.ui.widgets import Button, Choice, FocusGroup, SegmentedControl


class ScoreboardScene(Scene):
    """Three tabs, one per difficulty."""

    def __init__(self, context: Context) -> None:
        self._context = context
        selected = context.settings.current.difficulty
        self.tabs = SegmentedControl(
            [Choice(d, d.label, theme.DIFFICULTY_COLORS[d]) for d in Difficulty],
            selected,
            self._show_tab,
        )
        self.back = Button("Back", self._go_back, primary=True)
        self.group = FocusGroup((self.tabs, self.back), context.audio.play)
        self.table = LeaderboardTable()
        self.table.load(context.storage.leaderboard(selected))
        self.layout()

    def _show_tab(self, difficulty: Difficulty) -> None:
        self._context.audio.play(Effect.CLICK)
        self.table.load(self._context.storage.leaderboard(difficulty))

    def _go_back(self) -> None:
        self._context.audio.play(Effect.CLICK)
        self._context.navigator.go_back()

    def layout(self) -> None:
        """Place tabs, table and the Back button."""
        ui = self._context.ui
        self.tabs.rect = ui.place(428, 36, 360, 48)
        self.table.layout(ui.place(90, 104, 698, 408), ui)
        self.back.rect = ui.place(588, 530, 200, 54)

    def handle_event(self, event: pygame.event.Event) -> None:
        """Escape goes back; the rest is for the table and the controls."""
        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            self._go_back()
            return
        self.table.handle_event(event)
        self.group.handle_event(event)

    def update(self, elapsed_us: int) -> None:
        """Advance animations and receive loaded scores."""
        self.table.update()
        self.group.update(elapsed_us / MICROSECONDS)

    def draw(self, surface: pygame.Surface) -> None:
        """Draw the scoreboard."""
        ui = self._context.ui
        ui.background(surface)
        title = ui.place(90, 34, 0, 0).topleft
        ui.text(surface, "Scoreboard", theme.SIZE_TITLE, theme.TEXT, title, bold=True)
        self.table.draw(surface, ui)
        self.group.draw(surface, ui)


class ResultsScene(Scene):
    """Leaderboard of the finished game with Play Again and Menu."""

    def __init__(
        self, context: Context, difficulty: Difficulty, saved: Future[int]
    ) -> None:
        self._context = context
        self._difficulty = difficulty
        self._saved: Future[int] | None = saved
        self.save_failed = False
        self.play_again = Button("Play Again", self._play_again, primary=True)
        self.menu = Button("Menu", self._open_menu)
        self.group = FocusGroup((self.play_again, self.menu), context.audio.play)
        self.table = LeaderboardTable()
        self.table.load(context.storage.leaderboard(difficulty))
        self.layout()

    def _play_again(self) -> None:
        self._context.audio.play(Effect.CLICK)
        self._context.navigator.start_game()

    def _open_menu(self) -> None:
        self._context.audio.play(Effect.CLICK)
        self._context.navigator.show_menu()

    def layout(self) -> None:
        """Place the table and the two buttons."""
        ui = self._context.ui
        self.table.layout(ui.place(90, 104, 698, 408), ui)
        self.play_again.rect = ui.place(90, 530, 339, 54)
        self.menu.rect = ui.place(449, 530, 339, 54)

    def handle_event(self, event: pygame.event.Event) -> None:
        """Forward input to the table and the buttons."""
        if event.type == pygame.KEYDOWN and event.key in (pygame.K_LEFT, pygame.K_RIGHT):
            # The buttons sit side by side, so these keys switch them too.
            self.group.focus(0 if event.key == pygame.K_LEFT else 1)
            return
        self.table.handle_event(event)
        self.group.handle_event(event)

    def update(self, elapsed_us: int) -> None:
        """Advance animations and learn which row is the new one."""
        self.table.update()
        self.group.update(elapsed_us / MICROSECONDS)
        if self._saved is not None and self._saved.done():
            finished, self._saved = self._saved, None
            if finished.exception() is None:
                self.table.mark(finished.result())
            else:
                self.save_failed = True

    def draw(self, surface: pygame.Surface) -> None:
        """Draw the leaderboard."""
        ui = self._context.ui
        ui.background(surface)
        title = ui.place(90, 34, 0, 0).topleft
        ui.text(surface, "Leaderboard", theme.SIZE_TITLE, theme.TEXT, title, bold=True)
        badge = ui.place(668, 42, 120, 36)
        ui.box(surface, badge, theme.DIFFICULTY_COLORS[self._difficulty], 10)
        ui.text(
            surface,
            self._difficulty.label,
            theme.SIZE_BODY,
            theme.TEXT_ON_ACCENT,
            badge.center,
            "center",
            bold=True,
        )
        if self.save_failed:
            ui.text(
                surface,
                "Your score could not be saved.",
                theme.SIZE_SMALL,
                theme.CORAL,
                (badge.left - ui.px(16), badge.centery),
                "midright",
            )
        self.table.draw(surface, ui)
        self.group.draw(surface, ui)
