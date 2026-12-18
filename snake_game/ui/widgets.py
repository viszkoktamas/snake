"""Custom controls usable with both mouse and keyboard."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

import pygame

from snake_game.audio.effects import Effect
from snake_game.ui import theme
from snake_game.ui.theme import Color
from snake_game.ui.toolkit import Toolkit, smooth_box

T = TypeVar("T")

LEFT_BUTTON = 1
GLOW_PER_SECOND = 8.0
GLOW_STEPS = 10
KEYBOARD_SLIDER_STEP = 5
ACTIVATION_KEYS = (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE)


class Widget:
    """Base control: an area, a focus state and an animated glow."""

    def __init__(self) -> None:
        self.rect = pygame.Rect(0, 0, 0, 0)
        self.focused = False
        self.glow = 0.0
        self.captured = False
        """True between pressing and releasing the mouse on this control."""

    def update(self, seconds: float) -> None:
        """Move the glow smoothly towards the focus state."""
        target, change = float(self.focused), GLOW_PER_SECOND * seconds
        if self.glow < target:
            self.glow = min(target, self.glow + change)
        else:
            self.glow = max(target, self.glow - change)

    @property
    def glow_level(self) -> float:
        """Return the glow in coarse steps, which keeps shape caches small."""
        return round(self.glow * GLOW_STEPS) / GLOW_STEPS

    def handle_mouse(self, event: pygame.event.Event) -> None:
        """Track the press state and delegate to the hooks below."""
        if event.type == pygame.MOUSEMOTION:
            if self.captured:
                self.on_drag(event.pos)
        elif event.button != LEFT_BUTTON:
            return
        elif event.type == pygame.MOUSEBUTTONDOWN:
            if self.rect.collidepoint(event.pos):
                self.captured = True
                self.on_press(event.pos)
        elif self.captured:
            self.captured = False
            self.on_release(event.pos)

    def on_press(self, position: tuple[int, int]) -> None:
        """React to the mouse going down on the control."""

    def on_drag(self, position: tuple[int, int]) -> None:
        """React to the mouse moving while captured."""

    def on_release(self, position: tuple[int, int]) -> None:
        """React to the mouse going up after a press."""

    def handle_key(self, key: int) -> None:
        """React to a key while focused."""

    def draw(self, surface: pygame.Surface, ui: Toolkit) -> None:
        """Draw the control."""


class Button(Widget):
    """A push button, triggered when the mouse is released over it."""

    def __init__(
        self, label: str, on_click: Callable[[], None], *, primary: bool = False
    ) -> None:
        super().__init__()
        self.label = label
        self._on_click = on_click
        self._primary = primary
        self._hovering = False

    @property
    def pressed(self) -> bool:
        """Return whether releasing the mouse now would click the button."""
        return self.captured and self._hovering

    def on_press(self, position: tuple[int, int]) -> None:
        """Show the pressed state."""
        self._hovering = True

    def on_drag(self, position: tuple[int, int]) -> None:
        """Leaving the button cancels the click, returning restores it."""
        self._hovering = self.rect.collidepoint(position)

    def on_release(self, position: tuple[int, int]) -> None:
        """Click if the mouse is still over the button."""
        if self.rect.collidepoint(position):
            self._on_click()

    def handle_key(self, key: int) -> None:
        """Click with Enter or Space."""
        if key in ACTIVATION_KEYS:
            self._on_click()

    def draw(self, surface: pygame.Surface, ui: Toolkit) -> None:
        """Draw the button; it sinks slightly while pressed."""
        rect = self.rect.move(0, ui.px(2)) if self.pressed else self.rect
        if self._primary:
            fill = theme.mix(theme.LEAF_DEEP, theme.LEAF, 0.65 + 0.35 * self.glow_level)
            line = theme.mix(fill, theme.TEXT, self.glow_level)
            ink = theme.TEXT_ON_ACCENT
        else:
            fill = theme.mix(theme.PANEL, theme.PANEL_RAISED, self.glow_level)
            line = theme.mix(theme.PANEL_LINE, theme.LEAF, self.glow_level)
            ink = theme.TEXT
        if self.pressed:
            fill = theme.mix(fill, theme.BACKGROUND_EDGE, 0.25)
        ui.outlined_box(surface, rect, fill, line)
        ui.text(
            surface, self.label, theme.SIZE_HEADING, ink, rect.center, "center", bold=True
        )


class Slider(Widget):
    """A horizontal slider over whole percentages."""

    def __init__(
        self,
        low: int,
        high: int,
        value: int,
        on_change: Callable[[int], None],
        on_settled: Callable[[], None],
    ) -> None:
        super().__init__()
        self.low = low
        self.high = high
        self.value = value
        self._on_change = on_change
        self._on_settled = on_settled
        self._inset = 0

    def on_press(self, position: tuple[int, int]) -> None:
        """Jump to the pressed position."""
        self._follow(position)

    def on_drag(self, position: tuple[int, int]) -> None:
        """Follow the mouse, also outside the track."""
        self._follow(position)

    def on_release(self, position: tuple[int, int]) -> None:
        """Report that the player has finished dragging."""
        self._on_settled()

    def handle_key(self, key: int) -> None:
        """Adjust with Left/Right, or jump with Home/End."""
        targets = {
            pygame.K_LEFT: self.value - KEYBOARD_SLIDER_STEP,
            pygame.K_RIGHT: self.value + KEYBOARD_SLIDER_STEP,
            pygame.K_HOME: self.low,
            pygame.K_END: self.high,
        }
        if key in targets:
            self._set(targets[key])
            self._on_settled()

    def _track(self) -> tuple[int, int]:
        """Return the left end and the length of the track."""
        return self.rect.left + self._inset, max(1, self.rect.width - 2 * self._inset)

    def _follow(self, position: tuple[int, int]) -> None:
        left, width = self._track()
        share = (position[0] - left) / width
        self._set(round(self.low + share * (self.high - self.low)))

    def _set(self, value: int) -> None:
        value = min(self.high, max(self.low, value))
        if value != self.value:
            self.value = value
            self._on_change(value)

    def draw(self, surface: pygame.Surface, ui: Toolkit) -> None:
        """Draw the track, its filled part and the knob."""
        self._inset = ui.px(12)
        left, width = self._track()
        thickness = ui.px(6)
        top = self.rect.centery - thickness // 2
        ui.box(surface, pygame.Rect(left, top, width, thickness), theme.PANEL_LINE, 3)
        filled = round(width * (self.value - self.low) / (self.high - self.low))
        if filled:
            # Not cached: there can be as many widths as slider positions.
            area = (left, top, filled, thickness)
            pygame.draw.rect(surface, theme.LEAF, area, border_radius=thickness // 2)
        radius = ui.px(8 + 2 * self.glow_level)
        knob = pygame.Rect(0, 0, 2 * radius, 2 * radius)
        knob.center = (left + filled, self.rect.centery)
        color = theme.LEAF if self.captured else theme.TEXT
        surface.blit(smooth_box(knob.size, color, radius), knob)


@dataclass(frozen=True)
class Choice(Generic[T]):
    """One segment of a :class:`SegmentedControl`."""

    value: T
    label: str
    color: Color = theme.LEAF


class SegmentedControl(Widget, Generic[T]):
    """A row of mutually exclusive choices; also used as tabs."""

    def __init__(
        self, choices: Sequence[Choice[T]], selected: T, on_change: Callable[[T], None]
    ) -> None:
        super().__init__()
        self.choices = tuple(choices)
        self.selected = selected
        self._on_change = on_change

    @property
    def selected_index(self) -> int:
        """Return the position of the selected choice."""
        return [choice.value for choice in self.choices].index(self.selected)

    def segment(self, index: int) -> pygame.Rect:
        """Return the area of one choice."""
        left = self.rect.left + self.rect.width * index // len(self.choices)
        right = self.rect.left + self.rect.width * (index + 1) // len(self.choices)
        return pygame.Rect(left, self.rect.top, right - left, self.rect.height)

    def on_release(self, position: tuple[int, int]) -> None:
        """Select the choice under the mouse."""
        for index in range(len(self.choices)):
            if self.segment(index).collidepoint(position):
                self._select(index)

    def handle_key(self, key: int) -> None:
        """Move the selection with Left/Right."""
        if key == pygame.K_LEFT:
            self._select(max(0, self.selected_index - 1))
        elif key == pygame.K_RIGHT:
            self._select(min(len(self.choices) - 1, self.selected_index + 1))

    def _select(self, index: int) -> None:
        value = self.choices[index].value
        if value != self.selected:
            self.selected = value
            self._on_change(value)

    def draw(self, surface: pygame.Surface, ui: Toolkit) -> None:
        """Draw all choices with the selected one filled in its colour."""
        line = theme.mix(theme.PANEL_LINE, theme.TEXT_MUTED, self.glow_level)
        ui.outlined_box(surface, self.rect, theme.BACKGROUND, line)
        for index, choice in enumerate(self.choices):
            area = self.segment(index).inflate(-ui.px(8), -ui.px(8))
            chosen = choice.value == self.selected
            if chosen:
                ui.box(surface, area, choice.color, theme.RADIUS - 4)
            ui.text(
                surface,
                choice.label,
                theme.SIZE_BODY,
                theme.TEXT_ON_ACCENT if chosen else theme.TEXT_MUTED,
                area.center,
                "center",
                bold=True,
                max_width=area.width,
            )


class FocusGroup:
    """Routes input to a screen's widgets; exactly one has the focus.

    Moving the mouse over a widget focuses it, so there is never both a
    hovered and a different keyboard-selected control.
    """

    def __init__(
        self, widgets: Sequence[Widget], play_sound: Callable[[Effect], None]
    ) -> None:
        self.widgets = tuple(widgets)
        self._play_sound = play_sound
        self._index = 0
        self.widgets[0].focused = True

    @property
    def focused(self) -> Widget:
        """Return the widget that receives key presses."""
        return self.widgets[self._index]

    def reset(self) -> None:
        """Drop unfinished mouse presses, e.g. when a screen is re-entered."""
        for widget in self.widgets:
            widget.captured = False

    def focus(self, index: int) -> None:
        """Focus a widget, with a navigation sound if that is a change."""
        if index == self._index:
            return
        self.focused.focused = False
        self._index = index
        self.focused.focused = True
        self._play_sound(Effect.NAVIGATE)

    def handle_event(self, event: pygame.event.Event) -> None:
        """Process a mouse or keyboard event and ignore all others."""
        if event.type == pygame.KEYDOWN:
            self._handle_key(event.key, event.mod)
        elif event.type in (
            pygame.MOUSEMOTION,
            pygame.MOUSEBUTTONDOWN,
            pygame.MOUSEBUTTONUP,
        ):
            self._focus_at(event.pos)
            for widget in self.widgets:
                widget.handle_mouse(event)

    def _focus_at(self, position: tuple[int, int]) -> None:
        if any(widget.captured for widget in self.widgets):
            return
        for index, widget in enumerate(self.widgets):
            if widget.rect.collidepoint(position):
                self.focus(index)

    def _handle_key(self, key: int, modifiers: int) -> None:
        backwards = key == pygame.K_TAB and modifiers & pygame.KMOD_SHIFT
        if key == pygame.K_UP or backwards:
            self.focus((self._index - 1) % len(self.widgets))
        elif key in (pygame.K_DOWN, pygame.K_TAB):
            self.focus((self._index + 1) % len(self.widgets))
        else:
            self.focused.handle_key(key)

    def update(self, seconds: float) -> None:
        """Advance the animations."""
        for widget in self.widgets:
            widget.update(seconds)

    def draw(self, surface: pygame.Surface, ui: Toolkit) -> None:
        """Draw all widgets."""
        for widget in self.widgets:
            widget.draw(surface, ui)
