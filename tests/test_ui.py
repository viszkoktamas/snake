"""Toolkit, controls, board rendering and display modes, all offscreen."""

from __future__ import annotations

import gc
import random
from concurrent.futures import Future
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pygame
import pytest
from conftest import FIXED_NOW, key_down, mouse_down, mouse_motion, mouse_up

from snake_game.audio.effects import Effect
from snake_game.config import DEFAULT_WINDOW_SIZE, MIN_WINDOW_SIZE
from snake_game.core.difficulty import Difficulty
from snake_game.core.direction import Direction
from snake_game.core.game import Cell
from snake_game.settings import DisplayMode
from snake_game.storage.database import ScoreEntry
from snake_game.ui import display as display_module
from snake_game.ui import theme, toolkit
from snake_game.ui.board_view import BoardGeometry, BoardView
from snake_game.ui.display import DisplayManager, limit_window_size, make_icon
from snake_game.ui.leaderboard_table import LeaderboardTable
from snake_game.ui.particles import LIFETIME_SECONDS, SPARKS_PER_BURST, Sparks
from snake_game.ui.text_field import CARET_BLINK_SECONDS, TextField
from snake_game.ui.toolkit import Toolkit
from snake_game.ui.widgets import (
    Button,
    Choice,
    FocusGroup,
    SegmentedControl,
    Slider,
    Widget,
)


def pixels(surface: pygame.Surface, area: pygame.Rect | None = None) -> bytes:
    part = surface if area is None else surface.subsurface(area)
    return pygame.image.tobytes(part, "RGB")


class TestTheme:
    def test_mix(self) -> None:
        assert theme.mix((0, 0, 0), (100, 200, 50), 0.5) == (50, 100, 25)
        assert theme.mix((0, 0, 0), (100, 200, 50), 7) == (100, 200, 50)
        assert theme.mix((1, 2, 3), (100, 200, 50), -1) == (1, 2, 3)

    def test_difficulties_are_visually_distinct(self) -> None:
        assert len(set(theme.DIFFICULTY_COLORS.values())) == len(Difficulty)


class TestToolkit:
    def test_design_frame_is_scaled_and_centred(self, ui: Toolkit) -> None:
        assert ui.place(10, 20, 30, 40) == (10, 20, 30, 40)
        ui.resize((2000, 1240))
        assert ui.scale == 2
        assert ui.place(0, 0, 880, 620) == (120, 0, 1760, 1240)
        assert ui.px(0.1) == 1

    def test_background_covers_the_window(
        self, ui: Toolkit, screen: pygame.Surface
    ) -> None:
        screen.fill((255, 0, 255))
        ui.background(screen)
        ui.background(screen)
        assert screen.get_at((0, 0))[:3] == theme.BACKGROUND_EDGE
        assert screen.get_at((879, 310))[:3] == theme.BACKGROUND

    def test_long_text_is_shortened_to_fit(
        self, ui: Toolkit, screen: pygame.Surface
    ) -> None:
        area = ui.text(screen, "W" * 80, 18, theme.TEXT, (0, 0), max_width=200)
        assert 100 < area.width <= 200
        assert ui.fit("short", 18, 200) == "short"
        assert ui.fit("anything", 18, 0) == toolkit.ELLIPSIS

    def test_anchor(self, ui: Toolkit, screen: pygame.Surface) -> None:
        area = ui.text(screen, "Hello", 18, theme.TEXT, (300, 200), "midright")
        assert area.midright == (300, 200)

    def test_dim_darkens(self, ui: Toolkit, screen: pygame.Surface) -> None:
        screen.fill((200, 200, 200))
        ui.dim(screen, 128)
        assert screen.get_at((5, 5))[0] < 120

    def test_font_lookup(self, ui: Toolkit, tmp_path: Path) -> None:
        for name in ("segoeui.ttf", "segoeuib.ttf"):
            (tmp_path / name).touch()
        regular = toolkit.find_font(bold=False, windows_fonts=tmp_path)
        bold = toolkit.find_font(bold=True, windows_fonts=tmp_path)
        assert regular == str(tmp_path / "segoeui.ttf")
        assert bold == str(tmp_path / "segoeuib.ttf")
        elsewhere = toolkit.find_font(bold=False, windows_fonts=tmp_path / "none")
        assert elsewhere is None or Path(elsewhere).is_file()


class Recorder:
    """Collects callback arguments."""

    def __init__(self) -> None:
        self.calls: list[Any] = []

    def __call__(self, *args: Any) -> None:
        self.calls.append(args[0] if args else None)


class TestButton:
    @pytest.fixture
    def clicks(self) -> Recorder:
        return Recorder()

    @pytest.fixture
    def button(self, clicks: Recorder) -> Button:
        button = Button("Go", clicks)
        button.rect = pygame.Rect(10, 10, 100, 40)
        return button

    def test_clicks_on_release(self, button: Button, clicks: Recorder) -> None:
        button.handle_mouse(mouse_down((20, 20)))
        assert button.pressed
        assert clicks.calls == []
        button.handle_mouse(mouse_up((20, 20)))
        assert not button.pressed
        assert len(clicks.calls) == 1

    def test_leaving_before_release_cancels(self, button: Button, clicks: Recorder) -> None:
        button.handle_mouse(mouse_down((20, 20)))
        button.handle_mouse(mouse_motion((500, 500)))
        assert not button.pressed
        button.handle_mouse(mouse_up((500, 500)))
        assert clicks.calls == []

    @pytest.mark.parametrize(
        "events",
        [
            [mouse_down((20, 20), 3), mouse_up((20, 20), 3)],
            [mouse_down((500, 500)), mouse_up((20, 20))],
            [mouse_motion((20, 20)), mouse_up((20, 20))],
        ],
    )
    def test_other_mouse_activity_is_ignored(
        self, button: Button, clicks: Recorder, events: list[pygame.event.Event]
    ) -> None:
        for event in events:
            button.handle_mouse(event)
        assert clicks.calls == []

    def test_keyboard(self, button: Button, clicks: Recorder) -> None:
        for key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_x):
            button.handle_key(key)
        assert len(clicks.calls) == 3

    def test_focus_glow_animates_both_ways(self, button: Button) -> None:
        button.focused = True
        button.update(0.05)
        assert 0 < button.glow < 1
        button.update(1)
        assert button.glow_level == 1
        button.focused = False
        button.update(1)
        assert button.glow == 0

    @pytest.mark.parametrize("primary", [True, False])
    def test_states_look_different(
        self, ui: Toolkit, screen: pygame.Surface, primary: bool
    ) -> None:
        button = Button("Go", lambda: None, primary=primary)
        button.rect = pygame.Rect(10, 10, 100, 40)
        looks = set()
        for glow, captured in ((0, False), (1, False), (1, True)):
            button.glow = glow
            button.captured = button._hovering = captured
            screen.fill((0, 0, 0))
            button.draw(screen, ui)
            looks.add(pixels(screen))
        assert len(looks) == 3


class TestSlider:
    @pytest.fixture
    def changes(self) -> Recorder:
        return Recorder()

    @pytest.fixture
    def settled(self) -> Recorder:
        return Recorder()

    @pytest.fixture
    def slider(self, changes: Recorder, settled: Recorder) -> Slider:
        slider = Slider(100, 200, 150, changes, settled)
        slider.rect = pygame.Rect(0, 0, 200, 40)
        return slider

    def test_dragging(self, slider: Slider, changes: Recorder, settled: Recorder) -> None:
        slider.handle_mouse(mouse_down((50, 20)))
        slider.handle_mouse(mouse_motion((150, 300)))
        slider.handle_mouse(mouse_motion((9999, 20)))
        slider.handle_mouse(mouse_motion((-9999, 20)))
        assert settled.calls == []
        slider.handle_mouse(mouse_up((-9999, 20)))
        slider.handle_mouse(mouse_motion((100, 20)))
        assert changes.calls == [125, 175, 200, 100]
        assert len(settled.calls) == 1

    def test_keyboard(self, slider: Slider, changes: Recorder) -> None:
        keys = [pygame.K_RIGHT, pygame.K_LEFT, pygame.K_HOME, pygame.K_LEFT, pygame.K_END]
        for key in (*keys, pygame.K_x):
            slider.handle_key(key)
        assert changes.calls == [155, 150, 100, 200]

    def test_drawn_knob_follows_the_value(
        self, slider: Slider, ui: Toolkit, screen: pygame.Surface
    ) -> None:
        for value, x in ((100, 12), (150, 100), (200, 188)):
            slider.value = value
            screen.fill((0, 0, 0))
            slider.draw(screen, ui)
            assert screen.get_at((x, 20))[:3] == theme.TEXT
        slider.captured = True
        slider.draw(screen, ui)
        assert screen.get_at((188, 20))[:3] == theme.LEAF


class TestSegmentedControl:
    @pytest.fixture
    def changes(self) -> Recorder:
        return Recorder()

    @pytest.fixture
    def control(self, changes: Recorder) -> SegmentedControl[str]:
        choices = [Choice(name, name.upper()) for name in "abc"]
        control = SegmentedControl(choices, "b", changes)
        control.rect = pygame.Rect(0, 0, 301, 40)
        return control

    def test_segments_tile_the_control(self, control: SegmentedControl[str]) -> None:
        areas = [control.segment(index) for index in range(3)]
        assert areas[0].left == 0
        assert areas[2].right == 301
        assert areas[0].right == areas[1].left
        assert areas[1].right == areas[2].left

    def test_mouse(self, control: SegmentedControl[str], changes: Recorder) -> None:
        for x in (150, 290, 10):
            control.handle_mouse(mouse_down((x, 20)))
            control.handle_mouse(mouse_up((x, 20)))
        assert changes.calls == ["c", "a"]

    def test_keyboard_stops_at_the_ends(
        self, control: SegmentedControl[str], changes: Recorder
    ) -> None:
        left, right = pygame.K_LEFT, pygame.K_RIGHT
        for key in (left, left, right, right, right, pygame.K_x):
            control.handle_key(key)
        assert changes.calls == ["a", "b", "c"]
        assert control.selected == "c"

    def test_selection_is_filled(
        self, control: SegmentedControl[str], ui: Toolkit, screen: pygame.Surface
    ) -> None:
        control.draw(screen, ui)
        assert screen.get_at((110, 20))[:3] == theme.LEAF
        assert screen.get_at((15, 20))[:3] != theme.LEAF


class TestFocusGroup:
    @pytest.fixture
    def sounds(self) -> Recorder:
        return Recorder()

    @pytest.fixture
    def group(self, sounds: Recorder) -> FocusGroup:
        widgets = [Widget() for _ in range(3)]
        for index, widget in enumerate(widgets):
            widget.rect = pygame.Rect(0, 100 * index, 50, 50)
        return FocusGroup(widgets, sounds)

    def focus_index(self, group: FocusGroup) -> int:
        (index,) = [i for i, widget in enumerate(group.widgets) if widget.focused]
        assert group.focused is group.widgets[index]
        return index

    @pytest.mark.parametrize(
        ("keys", "expected"),
        [
            ([(pygame.K_DOWN, 0)], 1),
            ([(pygame.K_TAB, 0), (pygame.K_TAB, 0), (pygame.K_TAB, 0)], 0),
            ([(pygame.K_UP, 0)], 2),
            ([(pygame.K_TAB, pygame.KMOD_LSHIFT)], 2),
            ([(pygame.K_x, 0)], 0),
        ],
    )
    def test_keyboard_navigation(
        self, group: FocusGroup, keys: list[tuple[int, int]], expected: int
    ) -> None:
        for key, modifiers in keys:
            group.handle_event(key_down(key, modifiers))
        assert self.focus_index(group) == expected

    def test_hover_focuses_with_one_sound(
        self, group: FocusGroup, sounds: Recorder
    ) -> None:
        for position in ((10, 110), (11, 111), (400, 400)):
            group.handle_event(mouse_motion(position))
        assert self.focus_index(group) == 1
        assert sounds.calls == [Effect.NAVIGATE]

    def test_focus_stays_while_dragging(self, group: FocusGroup) -> None:
        group.handle_event(mouse_down((10, 10)))
        group.handle_event(mouse_motion((10, 110)))
        assert self.focus_index(group) == 0
        group.handle_event(mouse_up((10, 110)))
        assert self.focus_index(group) == 0

    def test_reset_and_unrelated_events(self, group: FocusGroup) -> None:
        group.handle_event(mouse_down((10, 10)))
        group.handle_event(pygame.event.Event(pygame.WINDOWEXPOSED))
        assert group.widgets[0].captured
        group.reset()
        assert not group.widgets[0].captured

    def test_update_and_draw_reach_every_widget(
        self, group: FocusGroup, ui: Toolkit, screen: pygame.Surface
    ) -> None:
        group.update(1)
        assert [widget.glow for widget in group.widgets] == [1, 0, 0]
        before = pixels(screen)
        group.draw(screen, ui)
        assert pixels(screen) == before


class TestTextField:
    def test_remembered_text_is_replaced_by_typing(self) -> None:
        field = TextField("Anna", 16, "")
        field.insert("B")
        field.insert("éla")
        assert field.text == "Béla"

    @pytest.mark.parametrize("key", [pygame.K_BACKSPACE, pygame.K_DELETE])
    def test_erasing_the_selection(self, key: int) -> None:
        field = TextField("Anna", 16, "")
        field.handle_key(key)
        assert field.text == ""

    def test_editing_in_the_middle(self) -> None:
        field = TextField("abcd", 16, "")
        for key in (pygame.K_RIGHT, pygame.K_LEFT, pygame.K_BACKSPACE):
            field.handle_key(key)
        assert (field.text, field.caret) == ("abd", 2)
        field.insert("X")
        assert field.text == "abXd"
        field.handle_key(pygame.K_DELETE)
        assert field.text == "abX"

    def test_caret_movement(self) -> None:
        field = TextField("abc", 16, "")
        positions = []
        for key in (
            pygame.K_LEFT,
            pygame.K_LEFT,
            pygame.K_BACKSPACE,
            pygame.K_RIGHT,
            pygame.K_END,
            pygame.K_RIGHT,
            pygame.K_HOME,
            pygame.K_F1,
        ):
            field.handle_key(key)
            positions.append(field.caret)
        assert positions == [0, 0, 0, 1, 3, 3, 0, 0]
        assert field.text == "abc"

    def test_limits_length_and_drops_control_characters(self) -> None:
        field = TextField("", 5, "")
        field.insert("\t\x00")
        assert field.text == ""
        field.insert("a\nbcdefgh")
        assert field.text == "abcde"
        field.insert("x")
        assert field.text == "abcde"
        assert TextField("0123456789", 4, "").text == "0123"

    def test_caret_blinks_and_reappears_on_input(self) -> None:
        field = TextField("", 5, "")
        assert field.caret_visible
        field.update(CARET_BLINK_SECONDS * 1.5)
        assert not field.caret_visible
        field.insert("a")
        assert field.caret_visible

    def test_drawing_stays_inside_the_field(
        self, ui: Toolkit, screen: pygame.Surface
    ) -> None:
        looks = set()
        for text, selected, blink in (
            ("", False, 0.0),
            ("W" * 16, True, 0.0),
            ("W" * 16, False, CARET_BLINK_SECONDS),
        ):
            field = TextField(text, 16, "Anonymous")
            field.rect = pygame.Rect(100, 100, 150, 50)
            field.all_selected = selected
            field.update(blink)
            screen.fill((1, 2, 3))
            field.draw(screen, ui)
            looks.add(pixels(screen))
            screen.fill((1, 2, 3), field.rect)
            assert set(pixels(screen)) == {1, 2, 3}
        assert len(looks) == 3


class TestBoardGeometry:
    @pytest.mark.parametrize(
        ("size", "cell"), [((532, 520), 10), ((1500, 820), 16), ((30, 30), 1)]
    )
    def test_cells_are_square_and_always_50_by_50(
        self, size: tuple[int, int], cell: int
    ) -> None:
        geometry = BoardGeometry.fit(pygame.Rect((0, 0), size))
        assert geometry.cell == cell
        assert geometry.rect.size == (50 * cell, 50 * cell)

    def test_strips_span_the_board_and_cross_at_the_cell(self) -> None:
        geometry = BoardGeometry(7, 9, 10)
        row, column = geometry.row_rect(25), geometry.column_rect(12)
        assert (row.left, row.width) == (geometry.rect.left, geometry.rect.width)
        assert (column.top, column.height) == (geometry.rect.top, geometry.rect.height)
        assert row.clip(column) == geometry.cell_rect(Cell(12, 25))


class TestBoardView:
    FOOD = Cell(40, 40)

    @pytest.fixture
    def view(self, screen: pygame.Surface) -> BoardView:
        return BoardView(BoardGeometry(60, 50, 10), border=3)

    def render(
        self,
        view: BoardView,
        screen: pygame.Surface,
        body: list[Cell],
        direction: Direction = Direction.RIGHT,
        food: Cell | None = FOOD,
        flash: float = 0.0,
    ) -> None:
        screen.fill((255, 0, 255))
        view.draw(screen, body, direction, food, 0.0, flash)

    def corner(
        self, view: BoardView, screen: pygame.Surface, cell: Cell
    ) -> tuple[int, ...]:
        return tuple(screen.get_at(view.geometry.cell_rect(cell).topleft))[:3]

    def test_border_is_outside_the_cells(
        self, view: BoardView, screen: pygame.Surface
    ) -> None:
        self.render(view, screen, [Cell(5, 5), Cell(4, 5)])
        board = view.geometry.rect
        for x, y in ((59, 300), (560, 300), (300, 49), (300, 550)):
            assert not board.collidepoint(x, y)
            assert screen.get_at((x, y))[:3] == theme.BOARD_BORDER
        for x, y in (board.topleft, (559, 50), (60, 549), (559, 549)):
            assert screen.get_at((x, y))[:3] in (theme.BOARD, theme.BOARD_ALTERNATE)

    def test_nothing_is_drawn_outside_the_frame(
        self, view: BoardView, screen: pygame.Surface
    ) -> None:
        corners = [Cell(0, 0), Cell(49, 0), Cell(49, 49)]
        self.render(view, screen, corners, Direction.RIGHT, Cell(0, 49), 0.5)
        screen.fill((255, 0, 255), view.frame_rect)
        assert set(pixels(screen)) == {0, 255}

    def test_whole_row_and_column_are_highlighted_at_once(
        self, view: BoardView, screen: pygame.Surface
    ) -> None:
        plain = (theme.BOARD, theme.BOARD_ALTERNATE)
        self.render(view, screen, [Cell(12, 25)])
        lit = {
            Cell(x, y)
            for x in range(50)
            for y in range(50)
            if self.corner(view, screen, Cell(x, y)) not in plain
        }
        near_food = {
            Cell(x, y) for x in range(38, 43) for y in range(38, 43)
        }  # the food's glow
        cross = {Cell(x, 25) for x in range(50)} | {Cell(12, y) for y in range(50)}
        assert lit - near_food == cross

    def test_highlight_moves_with_the_head(
        self, view: BoardView, screen: pygame.Surface
    ) -> None:
        self.render(view, screen, [Cell(12, 25)])
        before = self.corner(view, screen, Cell(3, 25))
        self.render(view, screen, [Cell(12, 26), Cell(12, 25)], Direction.DOWN)
        assert self.corner(view, screen, Cell(3, 26)) == pytest.approx(before, abs=6)
        assert self.corner(view, screen, Cell(3, 25)) != before

    def test_snake_and_food_are_drawn_over_the_highlight(
        self, view: BoardView, screen: pygame.Surface
    ) -> None:
        body = [Cell(12, 25), Cell(11, 25), Cell(10, 25)]
        self.render(view, screen, body, food=Cell(20, 25))
        tail = screen.get_at(view.geometry.cell_rect(Cell(10, 25)).center)[:3]
        food = screen.get_at(view.geometry.cell_rect(Cell(20, 25)).center)[:3]
        assert tail == theme.LEAF_DEEP
        assert food == theme.CORAL

    def test_body_connects_across_the_edges(
        self, view: BoardView, screen: pygame.Surface
    ) -> None:
        self.render(view, screen, [Cell(1, 7), Cell(0, 7), Cell(49, 7), Cell(48, 7)])
        first, last = (view.geometry.cell_rect(Cell(x, 7)) for x in (0, 49))
        for point in ((first.left, first.centery), (last.right - 1, last.centery)):
            _, green, blue = screen.get_at(point)[:3]
            assert green > 130
            assert blue > 100

    def test_flash_and_missing_food(self, view: BoardView, screen: pygame.Surface) -> None:
        body = [Cell(12, 25), Cell(11, 25)]
        self.render(view, screen, body, food=None, flash=1.0)
        centre = view.geometry.cell_rect(Cell(11, 25)).center
        assert screen.get_at(centre)[:3] == theme.CORAL

    @pytest.mark.parametrize("direction", list(Direction))
    def test_eyes_look_ahead(
        self, view: BoardView, screen: pygame.Surface, direction: Direction
    ) -> None:
        self.render(view, screen, [Cell(20, 20)], direction)
        area = view.geometry.cell_rect(Cell(20, 20))
        dark = [
            (x - area.centerx + 0.5, y - area.centery + 0.5)
            for x in range(area.left, area.right)
            for y in range(area.top, area.bottom)
            if screen.get_at((x, y))[:3] == theme.BACKGROUND_EDGE
        ]
        assert dark
        ahead = sum(x * direction.dx + y * direction.dy for x, y in dark)
        assert ahead > 0


class TestSparks:
    def test_life_cycle(self, screen: pygame.Surface) -> None:
        sparks = Sparks()
        sparks.burst(0.0, 0.0)
        assert len(sparks) == SPARKS_PER_BURST
        sparks.update(0.1)
        screen.fill((0, 0, 0))
        board = pygame.Rect(100, 100, 200, 200)
        sparks.draw(screen, board, 10)
        assert set(pixels(screen, board)) != {0}
        screen.fill((0, 0, 0), board)
        assert set(pixels(screen)) == {0}
        sparks.update(LIFETIME_SECONDS)
        assert len(sparks) == 0

    def test_does_not_touch_the_shared_random_state(self) -> None:
        random.seed(1)
        expected = random.random()
        random.seed(1)
        Sparks().burst(1, 1)
        assert random.random() == expected


def entries(count: int) -> list[ScoreEntry]:
    return [
        ScoreEntry(
            n, f"Player {n}", 1000 - n, Difficulty.EASY, FIXED_NOW - timedelta(days=n)
        )
        for n in range(count)
    ]


def resolved(value: Any) -> Future[Any]:
    future: Future[Any] = Future()
    if isinstance(value, Exception):
        future.set_exception(value)
    else:
        future.set_result(value)
    return future


class TestLeaderboardTable:
    @pytest.fixture
    def table(self, ui: Toolkit) -> LeaderboardTable:
        table = LeaderboardTable()
        table.layout(ui.place(90, 104, 698, 408), ui)
        return table

    def test_waits_for_the_data(self, table: LeaderboardTable) -> None:
        pending: Future[list[ScoreEntry]] = Future()
        table.load(pending)
        table.update()
        assert table.message.startswith("Loading")
        pending.set_result(entries(2))
        table.update()
        table.update()
        assert (len(table.entries), table.message) == (2, "")

    def test_empty_and_failed(self, table: LeaderboardTable) -> None:
        table.load(resolved([]))
        table.update()
        assert "No scores yet" in table.message
        table.load(resolved(OSError()))
        table.update()
        assert "could not be loaded" in table.message

    def test_scrolling_stops_at_both_ends(self, table: LeaderboardTable) -> None:
        table.load(resolved(entries(30)))
        table.update()
        page = table.visible_rows
        assert page == 11
        seen = []
        for event in (
            pygame.event.Event(pygame.MOUSEWHEEL, y=1),
            pygame.event.Event(pygame.MOUSEWHEEL, y=-1),
            key_down(pygame.K_PAGEDOWN),
            key_down(pygame.K_PAGEDOWN),
            key_down(pygame.K_PAGEUP),
            key_down(pygame.K_x),
        ):
            table.handle_event(event)
            seen.append(table.first_row)
        assert seen == [0, 3, 3 + page, 30 - page, 30 - 2 * page, 30 - 2 * page]

    def test_marked_entry_is_scrolled_into_view(self, table: LeaderboardTable) -> None:
        table.load(resolved(entries(30)))
        table.mark(20)
        table.update()
        assert table.first_row <= 20 < table.first_row + table.visible_rows

    def test_drawing(
        self, table: LeaderboardTable, ui: Toolkit, screen: pygame.Surface
    ) -> None:
        looks = set()
        for rows, marked in ((0, None), (3, None), (3, 1), (30, None)):
            table.marked_id = marked
            table.load(resolved(entries(rows)))
            table.update()
            screen.fill((0, 0, 0))
            table.draw(screen, ui)
            looks.add(pixels(screen))
            screen.fill((0, 0, 0), table.rect)
            assert set(pixels(screen)) == {0}
        assert len(looks) == 4


class TestDisplayManager:
    @pytest.fixture
    def display(self, screen: pygame.Surface) -> DisplayManager:
        return DisplayManager()

    @pytest.fixture
    def modes(self, monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, int]]:
        """Record the requested window modes while still applying them."""
        requested: list[tuple[Any, int]] = []
        real = pygame.display.set_mode

        def set_mode(size: tuple[int, int], flags: int = 0) -> pygame.Surface:
            requested.append((tuple(size), flags))
            return real(size, flags)

        monkeypatch.setattr(pygame.display, "set_mode", set_mode)
        return requested

    def test_each_mode_uses_the_right_window(
        self, display: DisplayManager, modes: list[tuple[Any, int]]
    ) -> None:
        desktop = pygame.display.get_desktop_sizes()[0]
        for mode in DisplayMode:
            assert display.apply(mode) is mode
            assert display.mode is mode
        assert modes == [
            (DEFAULT_WINDOW_SIZE, pygame.RESIZABLE),
            (desktop, pygame.FULLSCREEN),
            (desktop, pygame.NOFRAME),
        ]

    def test_window_events_refer_to_a_living_window(self, display: DisplayManager) -> None:
        """Guard against a crash inside Pygame, see DisplayManager.__init__."""
        windows = []
        for mode in [*DisplayMode] * 5:
            display.apply(mode)
            gc.collect()
            events = pygame.event.get()
            windows += [e.window is display._window for e in events if hasattr(e, "window")]
        assert windows
        assert all(windows)

    @pytest.mark.parametrize("mode", [DisplayMode.FULLSCREEN, DisplayMode.BORDERLESS])
    def test_window_size_is_restored_after_fullscreen(
        self, display: DisplayManager, mode: DisplayMode
    ) -> None:
        display.apply(DisplayMode.WINDOWED)
        pygame.display.set_mode((1000, 700), pygame.RESIZABLE)
        display.handle_resize()
        display.apply(mode)
        display.handle_resize()
        display.apply(DisplayMode.WINDOWED)
        assert display.surface.get_size() == (1000, 700)

    def test_too_small_window_is_enlarged(self, display: DisplayManager) -> None:
        display.apply(DisplayMode.WINDOWED)
        pygame.display.set_mode((300, 900), pygame.RESIZABLE)
        display.handle_resize()
        assert display.surface.get_size() == (MIN_WINDOW_SIZE[0], 900)

    def test_refused_fullscreen_falls_back_to_a_window(
        self, display: DisplayManager, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real = pygame.display.set_mode

        def set_mode(size: tuple[int, int], flags: int = 0) -> pygame.Surface:
            if flags & pygame.FULLSCREEN:
                raise pygame.error("refused")
            return real(size, flags)

        monkeypatch.setattr(pygame.display, "set_mode", set_mode)
        assert display.apply(DisplayMode.FULLSCREEN) is DisplayMode.WINDOWED
        assert display.surface.get_size() == DEFAULT_WINDOW_SIZE

    def test_no_window_at_all_is_an_error(
        self, display: DisplayManager, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(*args: object) -> None:
            raise pygame.error("no display")

        monkeypatch.setattr(pygame.display, "set_mode", refuse)
        with pytest.raises(pygame.error):
            display.apply(DisplayMode.WINDOWED)

    def test_operating_system_is_told_the_minimum(
        self, screen: pygame.Surface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[tuple[int, int]] = []

        def get_window(window_id: int) -> int:
            assert window_id == 42
            return 1

        sdl = SimpleNamespace(
            SDL_GetWindowFromID=get_window,
            SDL_SetWindowMinimumSize=lambda window, w, h: calls.append((w, h)),
        )
        monkeypatch.setattr(display_module.ctypes, "CDLL", lambda path: sdl)
        (tmp_path / "pygame").mkdir()
        (tmp_path / "pygame" / "SDL2.dll").touch()
        assert limit_window_size(42, (880, 620), tmp_path)
        assert calls == [(880, 620)]

    def test_minimum_size_without_usable_sdl_library(
        self, screen: pygame.Surface, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        assert not limit_window_size(42, (880, 620), tmp_path)
        (tmp_path / "pygame").mkdir()
        (tmp_path / "pygame" / "SDL2.dll").write_text("not a library")
        assert not limit_window_size(42, (880, 620), tmp_path)
        assert "Could not access SDL" in caplog.text

    def test_icon_is_drawn(self, screen: pygame.Surface) -> None:
        icon = make_icon()
        assert icon.get_size() == (64, 64)
        assert icon.get_at((0, 0)).a == 0
        assert len({tuple(icon.get_at((x, 24))) for x in range(64)}) > 5
