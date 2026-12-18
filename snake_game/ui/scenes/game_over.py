"""Final score and name entry after a game."""

from __future__ import annotations

import pygame

from snake_game.audio.effects import Effect
from snake_game.config import ANONYMOUS_NAME, MAX_NAME_LENGTH
from snake_game.ui import theme
from snake_game.ui.scenes.base import MICROSECONDS, Context, GameResult, Scene
from snake_game.ui.text_field import TextField
from snake_game.ui.widgets import Button, FocusGroup

# Keys pressed in the heat of the game must not end up in the name.
INPUT_GUARD_SECONDS = 0.4
REVEAL_SECONDS = 0.25
VEIL_OPACITY = 165
KEY_REPEAT_MS = (400, 40)
SUBMIT_KEYS = (pygame.K_RETURN, pygame.K_KP_ENTER)


def resolve_name(entered: str) -> str:
    """Return the name to store; blank input becomes Anonymous."""
    return entered.strip() or ANONYMOUS_NAME


class GameOverScene(Scene):
    """Dialog in front of the finished board."""

    def __init__(self, context: Context, result: GameResult, backdrop: Scene) -> None:
        self._context = context
        self._result = result
        self._backdrop = backdrop
        self._seconds = 0.0
        self._fresh_key = False
        self.field = TextField(context.last_player_name, MAX_NAME_LENGTH, ANONYMOUS_NAME)
        self.submit = Button("Save score", self._save, primary=True)
        self.group = FocusGroup((self.submit,), context.audio.play)
        self.layout()

    def enter(self) -> None:
        """Enable typing with key repetition."""
        pygame.key.set_repeat(*KEY_REPEAT_MS)
        pygame.key.start_text_input()

    def leave(self) -> None:
        """Restore the keyboard mode used by the game."""
        pygame.key.stop_text_input()
        pygame.key.set_repeat()

    def layout(self) -> None:
        """Place the dialog."""
        ui = self._context.ui
        self._backdrop.layout()
        self._panel = ui.place(230, 110, 420, 400)
        self.field.rect = ui.place(270, 356, 340, 50)
        self.submit.rect = ui.place(270, 424, 340, 54)

    def handle_event(self, event: pygame.event.Event) -> None:
        """Edit the name; Enter or the button submits it."""
        if event.type == pygame.KEYDOWN:
            if self._seconds < INPUT_GUARD_SECONDS:
                return
            # A key still held since the game produces text without a new
            # key press, so text counts only after a press on this screen.
            self._fresh_key = True
            if event.key in SUBMIT_KEYS:
                self._save()
            else:
                self.field.handle_key(event.key)
        elif event.type == pygame.TEXTINPUT:
            if self._fresh_key:
                self.field.insert(event.text)
        else:
            self.group.handle_event(event)

    def _save(self) -> None:
        context, result = self._context, self._result
        context.audio.play(Effect.CLICK)
        name = resolve_name(self.field.text)
        context.last_player_name = name
        saved = context.storage.record_result(
            name, result.score, result.difficulty, context.now()
        )
        context.navigator.show_results(result.difficulty, saved)

    def update(self, elapsed_us: int) -> None:
        """Advance the animations."""
        seconds = elapsed_us / MICROSECONDS
        self._seconds += seconds
        self.field.update(seconds)
        self.group.update(seconds)

    def draw(self, surface: pygame.Surface) -> None:
        """Draw the dialog over the darkened board."""
        ui, result = self._context.ui, self._result
        self._backdrop.draw(surface)
        ui.dim(surface, round(VEIL_OPACITY * min(1.0, self._seconds / REVEAL_SECONDS)))
        panel = self._panel
        ui.outlined_box(surface, panel, theme.PANEL, theme.PANEL_LINE, 18)
        title, color = "Game over", theme.CORAL
        if result.board_filled:
            title, color = "Board complete!", theme.LEAF
        centre = panel.centerx
        ui.text(
            surface,
            title,
            theme.SIZE_TITLE,
            color,
            (centre, panel.top + ui.px(22)),
            "midtop",
            bold=True,
        )
        ui.text(
            surface,
            f"Final score on {result.difficulty.label}",
            theme.SIZE_BODY,
            theme.TEXT_MUTED,
            (centre, panel.top + ui.px(82)),
            "midtop",
        )
        ui.text(
            surface,
            str(result.score),
            theme.SIZE_DISPLAY,
            theme.GOLD,
            (centre, panel.top + ui.px(154)),
            "center",
            bold=True,
        )
        ui.text(
            surface,
            "Your name",
            theme.SIZE_SMALL,
            theme.TEXT_MUTED,
            (self.field.rect.left, self.field.rect.top - ui.px(5)),
            "bottomleft",
        )
        self.field.draw(surface, ui)
        self.group.draw(surface, ui)
