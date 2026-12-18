"""Single-line text input."""

from __future__ import annotations

import pygame

from snake_game.ui import theme
from snake_game.ui.toolkit import Toolkit

CARET_BLINK_SECONDS = 0.55


class TextField:
    """Editable text whose initial content is selected.

    Typing replaces the selection, so a remembered value can be accepted or
    overwritten without deleting it first.
    """

    def __init__(self, text: str, max_length: int, placeholder: str) -> None:
        self.rect = pygame.Rect(0, 0, 0, 0)
        self.text = text[:max_length]
        self.caret = len(self.text)
        self.all_selected = bool(self.text)
        self._max_length = max_length
        self._placeholder = placeholder
        self._blink = 0.0

    def insert(self, typed: str) -> None:
        """Insert printable characters at the caret, up to the limit."""
        typed = "".join(character for character in typed if character.isprintable())
        if not typed:
            return
        if self.all_selected:
            self._clear()
        typed = typed[: self._max_length - len(self.text)]
        self.text = self.text[: self.caret] + typed + self.text[self.caret :]
        self.caret += len(typed)
        self._blink = 0.0

    def handle_key(self, key: int) -> None:
        """Process an editing key."""
        self._blink = 0.0
        if key in (pygame.K_BACKSPACE, pygame.K_DELETE):
            self._erase(key)
        elif key in (pygame.K_LEFT, pygame.K_HOME):
            jump = self.all_selected or key == pygame.K_HOME
            self.caret = 0 if jump else max(0, self.caret - 1)
            self.all_selected = False
        elif key in (pygame.K_RIGHT, pygame.K_END):
            jump = self.all_selected or key == pygame.K_END
            end = len(self.text)
            self.caret = end if jump else min(end, self.caret + 1)
            self.all_selected = False

    def _erase(self, key: int) -> None:
        if self.all_selected:
            self._clear()
            return
        if key == pygame.K_BACKSPACE:
            if self.caret == 0:
                return
            self.caret -= 1
        self.text = self.text[: self.caret] + self.text[self.caret + 1 :]

    def _clear(self) -> None:
        self.text = ""
        self.caret = 0
        self.all_selected = False

    def update(self, seconds: float) -> None:
        """Advance the caret animation."""
        self._blink = (self._blink + seconds) % (2 * CARET_BLINK_SECONDS)

    @property
    def caret_visible(self) -> bool:
        """Return whether the blinking caret is in its visible phase."""
        return self._blink < CARET_BLINK_SECONDS

    def draw(self, surface: pygame.Surface, ui: Toolkit) -> None:
        """Draw the field, its text or placeholder, selection and caret."""
        ui.outlined_box(surface, self.rect, theme.BACKGROUND, theme.LEAF)
        inner = self.rect.inflate(-ui.px(28), -ui.px(16))
        size = theme.SIZE_HEADING
        if not self.text:
            ui.text(
                surface, self._placeholder, size, theme.TEXT_MUTED, inner.midleft, "midleft"
            )
        # The text scrolls left when wide letters exceed the field.
        before_caret = ui.text_width(self.text[: self.caret], size)
        left = inner.left - max(0, before_caret - inner.width)
        previous_clip = surface.get_clip()
        surface.set_clip(inner.inflate(ui.px(4), 0).clip(previous_clip))
        if self.all_selected:
            width = ui.text_width(self.text, size)
            pygame.draw.rect(
                surface, theme.LEAF_DEEP, (left, inner.top, width, inner.height)
            )
        ui.text(surface, self.text, size, theme.TEXT, (left, inner.centery), "midleft")
        if self.caret_visible:
            pygame.draw.rect(
                surface,
                theme.TEXT,
                (left + before_caret, inner.top, ui.px(2), inner.height),
            )
        surface.set_clip(previous_clip)
