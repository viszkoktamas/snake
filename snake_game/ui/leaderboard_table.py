"""Scrollable leaderboard that fills itself when the data arrives."""

from __future__ import annotations

from concurrent.futures import Future

import pygame

from snake_game.storage.database import ScoreEntry
from snake_game.ui import theme
from snake_game.ui.toolkit import Anchor, Toolkit

HEADER_HEIGHT = 40
ROW_HEIGHT = 32
WHEEL_ROWS = 3

# Title, horizontal anchor position and maximum width as shares of the table.
_COLUMNS: tuple[tuple[str, float, Anchor, float], ...] = (
    ("#", 0.075, "midright", 0.06),
    ("Player", 0.11, "midleft", 0.36),
    ("Score", 0.56, "midright", 0.14),
    ("Difficulty", 0.61, "midleft", 0.14),
    ("Date and time", 0.965, "midright", 0.21),
)


class LeaderboardTable:
    """Shows one difficulty's ranking, optionally marking a new entry."""

    def __init__(self) -> None:
        self.rect = pygame.Rect(0, 0, 0, 0)
        self.entries: list[ScoreEntry] = []
        self.message = ""
        self.first_row = 0
        self.visible_rows = 1
        self.marked_id: int | None = None
        self._pending: Future[list[ScoreEntry]] | None = None

    def load(self, entries: Future[list[ScoreEntry]]) -> None:
        """Show a ranking once it is available."""
        self._pending = entries
        self.entries = []
        self.first_row = 0
        self.message = "Loading scores…"

    def layout(self, rect: pygame.Rect, ui: Toolkit) -> None:
        """Adopt a new area."""
        self.rect = rect
        body_height = rect.height - ui.px(HEADER_HEIGHT) - ui.px(8)
        self.visible_rows = max(1, body_height // ui.px(ROW_HEIGHT))
        self.scroll(0)

    def update(self) -> None:
        """Take over the data when the background query has finished."""
        if self._pending is None or not self._pending.done():
            return
        finished, self._pending = self._pending, None
        if finished.exception() is not None:
            self.message = "The scores could not be loaded."
            return
        self.entries = finished.result()
        self.message = "" if self.entries else "No scores yet. Play a game to be first!"
        self._reveal_marked()

    def mark(self, entry_id: int) -> None:
        """Emphasize an entry and scroll it into view."""
        self.marked_id = entry_id
        self._reveal_marked()

    def _reveal_marked(self) -> None:
        for row, entry in enumerate(self.entries):
            if entry.id == self.marked_id:
                self.first_row = row - self.visible_rows // 2
                self.scroll(0)

    def scroll(self, rows: int) -> None:
        """Scroll by a number of rows, stopping at both ends."""
        last = max(0, len(self.entries) - self.visible_rows)
        self.first_row = min(last, max(0, self.first_row + rows))

    def handle_event(self, event: pygame.event.Event) -> None:
        """Scroll with the mouse wheel or Page Up / Page Down."""
        if event.type == pygame.MOUSEWHEEL:
            self.scroll(-event.y * WHEEL_ROWS)
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_PAGEUP:
            self.scroll(-self.visible_rows)
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_PAGEDOWN:
            self.scroll(self.visible_rows)

    def draw(self, surface: pygame.Surface, ui: Toolkit) -> None:
        """Draw the header and either the visible rows or a message."""
        ui.outlined_box(surface, self.rect, theme.PANEL, theme.PANEL_LINE)
        header = pygame.Rect(self.rect.topleft, (self.rect.width, ui.px(HEADER_HEIGHT)))
        titles = [title for title, _, _, _ in _COLUMNS]
        self._draw_row(surface, ui, header, titles, theme.TEXT_MUTED, bold=False)
        if self.message:
            ui.text(
                surface,
                self.message,
                theme.SIZE_BODY,
                theme.TEXT_MUTED,
                self.rect.center,
                "center",
            )
            return
        height = ui.px(ROW_HEIGHT)
        shown = self.entries[self.first_row : self.first_row + self.visible_rows]
        for index, entry in enumerate(shown):
            area = pygame.Rect(
                self.rect.left, header.bottom + index * height, self.rect.width, height
            )
            self._draw_entry(surface, ui, area, self.first_row + index + 1, entry)
        self._draw_scrollbar(surface, ui, header.bottom)

    def _draw_entry(
        self,
        surface: pygame.Surface,
        ui: Toolkit,
        area: pygame.Rect,
        rank: int,
        entry: ScoreEntry,
    ) -> None:
        marked = entry.id == self.marked_id
        if marked or rank % 2 == 0:
            color = theme.LEAF_DEEP if marked else theme.mix(theme.PANEL, theme.BOARD, 0.6)
            ui.box(surface, area.inflate(-ui.px(16), 0), color, 6)
        texts = [
            str(rank),
            entry.player_name,
            str(entry.score),
            entry.difficulty.label,
            entry.created_at.astimezone().strftime("%Y-%m-%d %H:%M"),
        ]
        self._draw_row(surface, ui, area, texts, theme.TEXT, bold=marked or rank <= 3)
        if not marked:
            dot = pygame.Rect(0, 0, ui.px(8), ui.px(8))
            dot.center = (
                area.left + round(area.width * 0.597),
                area.centery,
            )
            ui.box(surface, dot, theme.DIFFICULTY_COLORS[entry.difficulty], 4)

    @staticmethod
    def _draw_row(
        surface: pygame.Surface,
        ui: Toolkit,
        area: pygame.Rect,
        texts: list[str],
        color: theme.Color,
        *,
        bold: bool,
    ) -> None:
        for text, (_, position, anchor, share) in zip(texts, _COLUMNS, strict=True):
            ui.text(
                surface,
                text,
                theme.SIZE_SMALL,
                color,
                (area.left + round(area.width * position), area.centery),
                anchor,
                bold=bold,
                max_width=round(area.width * share),
            )

    def _draw_scrollbar(self, surface: pygame.Surface, ui: Toolkit, top: int) -> None:
        total = len(self.entries)
        if total <= self.visible_rows:
            return
        height = self.visible_rows * ui.px(ROW_HEIGHT)
        thumb = max(ui.px(24), height * self.visible_rows // total)
        share = self.first_row / (total - self.visible_rows)
        offset = round((height - thumb) * share)
        bar = pygame.Rect(self.rect.right - ui.px(9), top + offset, ui.px(4), thumb)
        ui.box(surface, bar, theme.TEXT_MUTED, 2)
