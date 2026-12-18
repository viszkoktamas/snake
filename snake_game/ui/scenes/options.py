"""Options screen."""

from __future__ import annotations

from functools import partial

import pygame

from snake_game.audio.effects import Effect
from snake_game.config import BOOST_MAX_PERCENT, BOOST_MIN_PERCENT
from snake_game.core.difficulty import Difficulty
from snake_game.settings import DisplayMode
from snake_game.ui import theme
from snake_game.ui.scenes.base import MICROSECONDS, Context, Scene
from snake_game.ui.widgets import Button, Choice, FocusGroup, SegmentedControl, Slider

FIRST_ROW = 104
ROW_HEIGHT = 80


class OptionsScene(Scene):
    """Edits the settings; every change applies immediately."""

    def __init__(self, context: Context) -> None:
        self._context = context
        current = context.settings.current
        settled = partial(context.audio.play, Effect.CLICK)
        self.display_mode = SegmentedControl(
            (
                Choice(DisplayMode.WINDOWED, "Windowed"),
                Choice(DisplayMode.FULLSCREEN, "Fullscreen"),
                Choice(DisplayMode.BORDERLESS, "Borderless"),
            ),
            current.display_mode,
            lambda value: self._choose("display_mode", value),
        )
        self.music = Slider(
            0,
            100,
            current.music_volume,
            lambda value: context.settings.update(music_volume=value),
            settled,
        )
        self.effects = Slider(
            0,
            100,
            current.effects_volume,
            lambda value: context.settings.update(effects_volume=value),
            settled,
        )
        self.difficulty = SegmentedControl(
            [Choice(d, d.label, theme.DIFFICULTY_COLORS[d]) for d in Difficulty],
            current.difficulty,
            lambda value: self._choose("difficulty", value),
        )
        self.boost = Slider(
            BOOST_MIN_PERCENT,
            BOOST_MAX_PERCENT,
            current.boost_percent,
            lambda value: context.settings.update(boost_percent=value),
            settled,
        )
        self.back = Button("Back", self._go_back, primary=True)
        self._rows = (
            ("Display mode", "Borderless is a fullscreen window", self.display_mode),
            ("Music volume", "0% is silent", self.music),
            ("Sound effects volume", "0% is silent", self.effects),
            ("Difficulty", "Speed only, from the next game on", self.difficulty),
            ("Sprint boost", "Speed while holding the direction", self.boost),
        )
        self.group = FocusGroup(
            (*(control for _, _, control in self._rows), self.back), context.audio.play
        )
        self.layout()

    def _choose(self, name: str, value: object) -> None:
        self._context.audio.play(Effect.CLICK)
        self._context.settings.update(**{name: value})

    def _go_back(self) -> None:
        self._context.audio.play(Effect.CLICK)
        self._context.navigator.go_back()

    def layout(self) -> None:
        """Place one control per row and the Back button."""
        ui = self._context.ui
        for index, (_, _, control) in enumerate(self._rows):
            width = 330 if isinstance(control, Slider) else 400
            top = FIRST_ROW + index * ROW_HEIGHT + 14
            control.rect = ui.place(388, top, width, 48)
        self.back.rect = ui.place(588, 530, 200, 54)

    def handle_event(self, event: pygame.event.Event) -> None:
        """Escape goes back; everything else is for the controls."""
        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            self._go_back()
        else:
            self.group.handle_event(event)

    def update(self, elapsed_us: int) -> None:
        """Advance animations and mirror changes made outside this screen."""
        # A refused fullscreen mode, for example, falls back to windowed.
        self.display_mode.selected = self._context.settings.current.display_mode
        self.group.update(elapsed_us / MICROSECONDS)

    def draw(self, surface: pygame.Surface) -> None:
        """Draw the options."""
        ui = self._context.ui
        ui.background(surface)
        title = ui.place(90, 36, 0, 0).topleft
        ui.text(surface, "Options", theme.SIZE_TITLE, theme.TEXT, title, bold=True)
        for index, (label, hint, control) in enumerate(self._rows):
            row = ui.place(92, FIRST_ROW + index * ROW_HEIGHT, 696, ROW_HEIGHT)
            middle = row.top + ui.px(38)
            ui.text(
                surface,
                label,
                theme.SIZE_HEADING,
                theme.TEXT,
                (row.left, middle),
                "bottomleft",
                bold=True,
            )
            ui.text(surface, hint, theme.SIZE_SMALL, theme.TEXT_MUTED, (row.left, middle))
            if isinstance(control, Slider):
                ui.text(
                    surface,
                    f"{control.value}%",
                    theme.SIZE_HEADING,
                    theme.TEXT,
                    (row.right, middle),
                    "midright",
                    bold=True,
                )
        self.group.draw(surface, ui)
