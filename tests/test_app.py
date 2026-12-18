"""Complete flows through the application, driven by events and fake time."""

from __future__ import annotations

import importlib
import logging
import random
import signal
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pygame
import pytest
from conftest import FIXED_NOW, AppDriver, key_down, key_up, mouse_down

from snake_game import app as app_module
from snake_game.audio.effects import Effect
from snake_game.config import (
    DATA_DIR_VARIABLE,
    INACTIVE_FPS,
    MAX_FRAME_MICROSECONDS,
    MIN_WINDOW_SIZE,
)
from snake_game.core.difficulty import Difficulty
from snake_game.core.direction import Direction
from snake_game.core.engine import GameEngine
from snake_game.core.game import Cell, Game
from snake_game.settings import DisplayMode
from snake_game.storage.database import DatabaseHealth
from snake_game.ui.scenes.base import Scene
from snake_game.ui.scenes.game import DIRECTION_KEYS, GameScene
from snake_game.ui.scenes.game_over import GameOverScene, resolve_name
from snake_game.ui.scenes.menu import ORNAMENT_CELLS, MenuScene, ornament_path
from snake_game.ui.scenes.options import OptionsScene
from snake_game.ui.scenes.scoreboard import ResultsScene, ScoreboardScene

Launch = Callable[[], AppDriver]
QUIT = pygame.event.Event(pygame.QUIT)


def effect_count(driver: AppDriver, effect: Effect) -> int:
    sound = driver.backend.loaded[list(Effect).index(effect)]
    return sum(played is sound for played in driver.backend.effects)


def crash(driver: AppDriver) -> None:
    """Start a game, score ten points and run into the body."""
    driver.click(driver.scene.play)
    crash_current_game(driver)


def crash_current_game(driver: AppDriver) -> None:
    scene = driver.scene
    body = [Cell(5, 5), Cell(4, 5), Cell(3, 5), Cell(2, 5), Cell(1, 5), Cell(0, 5)]
    scene.engine.game = Game(random.Random(1), body, food=Cell(6, 5))
    for key in (None, pygame.K_s, pygame.K_a, pygame.K_w):
        if key is not None:
            driver.key(key)
        moved = scene.engine.game.body
        while scene.engine.game.running and scene.engine.game.body == moved:
            driver.frame(0.01)
    assert not scene.engine.game.running
    while driver.scene is scene:
        driver.frame(0.1)


class TestMenu:
    def test_exactly_four_buttons(self, driver: AppDriver) -> None:
        labels = [button.label for button in driver.scene.group.widgets]
        assert labels == ["Play", "Scoreboard", "Options", "Exit"]

    @pytest.mark.parametrize(
        ("name", "scene"),
        [
            ("play", GameScene),
            ("scoreboard", ScoreboardScene),
            ("options", OptionsScene),
        ],
    )
    def test_buttons_open_their_screens(
        self, driver: AppDriver, name: str, scene: type[Scene]
    ) -> None:
        driver.click(getattr(driver.scene, name))
        assert isinstance(driver.scene, scene)
        assert effect_count(driver, Effect.CLICK) == 1

    def test_keyboard_navigation(self, driver: AppDriver) -> None:
        driver.key(pygame.K_DOWN)
        driver.key(pygame.K_RETURN)
        assert isinstance(driver.scene, ScoreboardScene)
        assert effect_count(driver, Effect.NAVIGATE) == 1

    def test_play_uses_the_selected_difficulty(self, driver: AppDriver) -> None:
        driver.settings.update(difficulty=Difficulty.HARD)
        driver.click(driver.scene.play)
        assert driver.scene.engine.difficulty is Difficulty.HARD

    def test_ornament_animates_along_a_closed_path(self, driver: AppDriver) -> None:
        path = ornament_path()
        assert len(set(path)) == len(path) == ORNAMENT_CELLS**2
        for cell, following in zip(path, [*path[1:], path[0]], strict=True):
            assert abs(cell.x - following.x) + abs(cell.y - following.y) == 1
        driver.frame(1)
        before = pygame.image.tobytes(driver.display.surface, "RGB")
        driver.frame(0.2, count=3)
        assert pygame.image.tobytes(driver.display.surface, "RGB") != before


class TestShutdown:
    def assert_released(self, driver: AppDriver) -> None:
        assert driver.backend.closed == 1
        assert not pygame.display.get_init()
        assert not pygame.font.get_init()
        with pytest.raises(sqlite3.ProgrammingError):
            driver.storage._database.load_settings()

    def run_with(self, driver: AppDriver, action: Callable[[], None]) -> int:
        """Run the real main loop, performing the action in the third frame."""
        real_tick, frames = driver.app.tick, []

        def tick() -> None:
            frames.append(1)
            assert len(frames) < 10, "the main loop did not end"
            if len(frames) == 3:
                action()
            real_tick()

        driver.app.tick = tick  # type: ignore[method-assign]
        return driver.app.run()

    def test_exit_button(self, driver: AppDriver) -> None:
        assert self.run_with(driver, lambda: driver.click(driver.scene.exit)) == 0
        self.assert_released(driver)

    def test_window_close_button(self, driver: AppDriver) -> None:
        assert self.run_with(driver, lambda: pygame.event.post(QUIT) and None) == 0
        self.assert_released(driver)

    def test_close_button_works_during_a_game(self, driver: AppDriver) -> None:
        def close() -> None:
            driver.app.start_game()
            pygame.event.post(QUIT)

        assert self.run_with(driver, close) == 0
        self.assert_released(driver)

    def test_events_after_quitting_are_ignored(self, driver: AppDriver) -> None:
        scene = driver.scene
        driver.app.handle_event(QUIT)
        driver.key(pygame.K_RETURN)
        assert driver.scene is scene

    def test_termination_signal(
        self, driver: AppDriver, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        handlers: dict[int, Any] = {}
        monkeypatch.setattr(signal, "signal", handlers.__setitem__)
        app_module.install_signal_handlers(driver.app)
        assert set(handlers) == {signal.SIGINT, signal.SIGTERM}
        code = self.run_with(driver, lambda: handlers[signal.SIGTERM](15, None))
        assert code == 0
        self.assert_released(driver)

    @pytest.mark.parametrize(("error", "code"), [(KeyboardInterrupt, 0), (ValueError, 1)])
    def test_exceptions_still_release_everything(
        self, driver: AppDriver, error: type[BaseException], code: int
    ) -> None:
        def fail() -> None:
            raise error

        assert self.run_with(driver, fail) == code
        self.assert_released(driver)

    def test_pending_settings_are_saved(self, driver: AppDriver, launch: Launch) -> None:
        driver.settings.update(music_volume=13)
        driver.app.shutdown()
        assert launch().settings.current.music_volume == 13

    def test_one_failing_resource_does_not_block_the_others(
        self, driver: AppDriver, caplog: pytest.LogCaptureFixture
    ) -> None:
        def fail() -> None:
            raise OSError("stuck")

        driver.audio.shutdown = fail  # type: ignore[method-assign]
        driver.app.shutdown()
        driver.app.shutdown()
        assert caplog.text.count("could not be released") == 1
        assert not pygame.display.get_init()
        with pytest.raises(sqlite3.ProgrammingError):
            driver.storage._database.load_settings()


class TestOptions:
    @pytest.fixture
    def options(self, driver: AppDriver) -> AppDriver:
        driver.click(driver.scene.options)
        driver.frame()
        return driver

    def test_volume_sliders_are_independent_and_immediate(self, options: AppDriver) -> None:
        options.frame()
        (tune,), effects = options.backend.music, options.backend.loaded[:4]
        scene = options.scene
        options.app.handle_event(
            mouse_down((scene.music.rect.left, scene.music.rect.centery))
        )
        assert tune.volume == 0
        assert {sound.volume for sound in effects} == {0.7}
        scene.group.reset()
        options.app.handle_event(
            mouse_down((scene.effects.rect.right - 1, scene.effects.rect.centery))
        )
        assert tune.volume == 0
        assert {sound.volume for sound in effects} == {1.0}

    def test_all_settings_survive_a_restart(
        self, options: AppDriver, launch: Launch
    ) -> None:
        scene = options.scene
        scene.music.handle_key(pygame.K_HOME)
        scene.effects.handle_key(pygame.K_END)
        scene.boost.handle_key(pygame.K_END)
        scene.difficulty.handle_key(pygame.K_LEFT)
        scene.display_mode.handle_key(pygame.K_RIGHT)
        options.frame(0.2, count=4)
        expected = options.settings.current
        options.app.shutdown()

        restarted = launch()
        current = restarted.settings.current
        assert current == expected
        assert (current.music_volume, current.effects_volume) == (0, 100)
        assert (current.boost_percent, current.difficulty) == (200, Difficulty.EASY)
        assert restarted.display.mode is DisplayMode.FULLSCREEN
        restarted.frame()
        assert restarted.backend.music[0].volume == 0

    def test_display_modes_apply_and_refusal_is_reported(
        self, options: AppDriver, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        control = options.scene.display_mode
        for mode in (DisplayMode.FULLSCREEN, DisplayMode.BORDERLESS):
            control.handle_key(pygame.K_RIGHT)
            assert options.display.mode is mode
        control.handle_key(pygame.K_LEFT)
        control.handle_key(pygame.K_LEFT)
        assert options.display.mode is DisplayMode.WINDOWED

        real = pygame.display.set_mode

        def set_mode(size: tuple[int, int], flags: int = 0) -> pygame.Surface:
            if flags & pygame.FULLSCREEN:
                raise pygame.error("refused")
            return real(size, flags)

        monkeypatch.setattr(pygame.display, "set_mode", set_mode)
        control.handle_key(pygame.K_RIGHT)
        options.frame()
        assert control.selected is DisplayMode.WINDOWED
        assert options.settings.current.display_mode is DisplayMode.WINDOWED
        assert "not available" in options.app.notice

    @pytest.mark.parametrize("by_key", [True, False])
    def test_back(self, options: AppDriver, by_key: bool) -> None:
        if by_key:
            options.key(pygame.K_ESCAPE)
        else:
            options.click(options.scene.back)
        assert isinstance(options.scene, MenuScene)

    @pytest.mark.parametrize("size", [MIN_WINDOW_SIZE, (1920, 1080), (900, 1400)])
    def test_every_control_is_visible_and_separate(
        self, options: AppDriver, size: tuple[int, int]
    ) -> None:
        pygame.display.set_mode(size, pygame.RESIZABLE)
        options.frame()
        window = pygame.Rect((0, 0), size)
        areas = [widget.rect for widget in options.scene.group.widgets]
        assert len(areas) == 6
        assert all(window.contains(area) for area in areas)
        for index, area in enumerate(areas):
            assert area.collidelist(areas[index + 1 :]) == -1


class TestGame:
    @pytest.fixture
    def game(self, driver: AppDriver) -> AppDriver:
        driver.click(driver.scene.play)
        return driver

    @pytest.mark.parametrize(
        ("arrow", "letter", "direction"),
        [
            (pygame.K_UP, pygame.K_w, Direction.UP),
            (pygame.K_DOWN, pygame.K_s, Direction.DOWN),
            (pygame.K_LEFT, pygame.K_a, Direction.LEFT),
            (pygame.K_RIGHT, pygame.K_d, Direction.RIGHT),
        ],
    )
    def test_arrows_and_wasd(self, arrow: int, letter: int, direction: Direction) -> None:
        assert DIRECTION_KEYS[arrow] is DIRECTION_KEYS[letter] is direction

    def test_steering(self, game: AppDriver) -> None:
        game.key(pygame.K_w)
        game.key(pygame.K_x)
        game.frame(0.07)
        assert game.scene.engine.game.direction is Direction.UP

    def test_holding_and_releasing_the_direction(self, game: AppDriver) -> None:
        engine = game.scene.engine
        game.app.handle_event(key_down(pygame.K_RIGHT))
        game.frame()
        assert engine.speed == 24
        game.app.handle_event(key_up(pygame.K_RIGHT))
        game.frame()
        assert engine.speed == 16

    def test_stalled_frame_is_limited(self, game: AppDriver) -> None:
        game.frame(60)
        steps = game.scene.engine.game.head.x - 25
        assert steps == 16 * MAX_FRAME_MICROSECONDS // 1_000_000

    def test_eating_gives_feedback(self, game: AppDriver) -> None:
        scene = game.scene
        scene.engine.game = Game(random.Random(1), food=Cell(26, 25))
        game.frame(0.07)
        assert (scene.engine.game.score, scene.best) == (10, 10)
        assert effect_count(game, Effect.EAT) == 1
        assert len(scene.sparks) > 0

    def test_pause_freezes_and_resumes(self, game: AppDriver) -> None:
        scene = game.scene
        for toggle in (pygame.K_ESCAPE, pygame.K_p):
            game.key(toggle)
            assert scene.paused
            before = scene.engine.game.body
            game.key(pygame.K_w)
            game.frame(0.2, count=3)
            assert scene.engine.game.body == before
            game.key(toggle)
            assert not scene.paused
        game.frame(0.07)
        assert scene.engine.game.direction is Direction.RIGHT

    def test_losing_the_focus_pauses_and_releases_keys(self, game: AppDriver) -> None:
        game.app.handle_event(key_down(pygame.K_RIGHT))
        game.app.handle_event(pygame.event.Event(pygame.WINDOWFOCUSLOST))
        game.app.handle_event(pygame.event.Event(pygame.WINDOWFOCUSLOST))
        assert game.scene.paused
        game.click(game.scene.resume)
        assert not game.scene.paused
        assert not game.scene.engine.boosting

    def test_options_during_a_game_keep_it_and_apply_at_once(self, game: AppDriver) -> None:
        scene = game.scene
        game.frame(0.07, count=3)
        body = scene.engine.game.body
        game.key(pygame.K_ESCAPE)
        game.click(scene.options)
        options = game.scene
        options.boost.handle_key(pygame.K_END)
        options.difficulty.handle_key(pygame.K_RIGHT)
        for key in (pygame.K_RIGHT, pygame.K_RIGHT, pygame.K_LEFT, pygame.K_LEFT):
            options.display_mode.handle_key(key)
            game.frame()
        game.key(pygame.K_ESCAPE)
        assert game.scene is scene
        assert scene.paused
        assert scene.engine.game.body == body
        game.key(pygame.K_ESCAPE)
        game.app.handle_event(key_down(pygame.K_RIGHT))
        game.frame()
        # Boost changes at once; the difficulty belongs to the next game.
        assert scene.engine.speed == 16 * 2
        assert scene.engine.difficulty is Difficulty.MEDIUM

    def test_pause_menu_returns_to_the_main_menu(self, game: AppDriver) -> None:
        game.key(pygame.K_ESCAPE)
        game.click(game.scene.menu)
        assert isinstance(game.scene, MenuScene)

    @pytest.mark.parametrize(
        ("size", "cell"),
        [(MIN_WINDOW_SIZE, 10), ((900, 640), 10), ((1920, 1080), 18), ((700, 500), 8)],
    )
    def test_board_and_panel_fit_every_window(
        self, game: AppDriver, size: tuple[int, int], cell: int
    ) -> None:
        pygame.display.set_mode(size, pygame.RESIZABLE)
        game.frame()
        scene, window = game.scene, pygame.Rect((0, 0), size)
        assert scene.board.geometry.cell == cell
        assert window.contains(scene.board.frame_rect)
        assert window.contains(scene.panel)
        assert not scene.panel.colliderect(scene.board.frame_rect)

    def test_best_score_comes_from_the_database(self, driver: AppDriver) -> None:
        driver.storage.record_result("Ada", 500, Difficulty.MEDIUM, FIXED_NOW)
        driver.storage.record_result("Bob", 900, Difficulty.HARD, FIXED_NOW)
        driver.click(driver.scene.play)
        driver.frame()
        assert driver.scene.best == 500

    def test_best_score_may_arrive_late_or_never(self, driver: AppDriver) -> None:
        pending: Future[Any] = Future()
        driver.storage.leaderboard = lambda difficulty: pending  # type: ignore
        driver.click(driver.scene.play)
        driver.frame()
        pending.set_exception(OSError())
        driver.frame()
        assert driver.scene.best == 0
        assert isinstance(driver.scene, GameScene)

    def test_filling_the_board_is_a_win(self, driver: AppDriver) -> None:
        path = [Cell(x if y % 2 else 49 - x, y) for y in range(50) for x in range(50)]
        body = list(reversed(path[:-1]))
        direction = next(d for d in Direction if body[1].neighbour(d) == body[0])
        game = Game(random.Random(1), body, direction)
        engine = GameEngine(Difficulty.EASY, 150, random.Random(1), game)
        scene = GameScene(driver.app.context, engine)
        driver.app._change_scenes([scene])
        driver.frame(0.11)
        driver.frame(0.2)
        assert scene.flash == 0
        assert effect_count(driver, Effect.GAME_OVER) == 0
        driver.frame(0.2, count=5)
        assert isinstance(driver.scene, GameOverScene)
        assert driver.scene._result.board_filled
        driver.frame()


class TestPostGame:
    def test_collision_leads_to_the_name_entry(self, driver: AppDriver) -> None:
        driver.click(driver.scene.play)
        scene = driver.scene
        crash_current_game(driver)
        assert isinstance(driver.scene, GameOverScene)
        assert effect_count(driver, Effect.GAME_OVER) == 1
        assert scene.flash == 1
        scene.pause()
        assert not scene.paused

    @pytest.mark.parametrize(
        ("typed", "stored"), [("", "Anonymous"), ("   ", "Anonymous"), (" Ada ", "Ada")]
    )
    def test_name_resolution(self, typed: str, stored: str) -> None:
        assert resolve_name(typed) == stored

    def test_full_flow_saves_and_shows_the_right_leaderboard(
        self, driver: AppDriver
    ) -> None:
        driver.settings.update(difficulty=Difficulty.HARD)
        crash(driver)
        driver.frame(0.2, count=3)
        driver.type("Ada")
        driver.key(pygame.K_RETURN)
        assert isinstance(driver.scene, ResultsScene)
        driver.frame()
        (entry,) = driver.scene.table.entries
        assert (entry.player_name, entry.score) == ("Ada", 10)
        assert (entry.difficulty, entry.created_at) == (Difficulty.HARD, FIXED_NOW)
        assert driver.scene.table.marked_id == entry.id
        assert driver.storage.leaderboard(Difficulty.MEDIUM).result() == []
        labels = [button.label for button in driver.scene.group.widgets]
        assert labels == ["Play Again", "Menu"]

    def test_empty_name_becomes_anonymous_and_is_remembered(
        self, driver: AppDriver, launch: Launch
    ) -> None:
        crash(driver)
        driver.frame(0.2, count=3)
        assert driver.scene.field.text == ""
        driver.click(driver.scene.submit)
        driver.frame()
        assert driver.scene.table.entries[0].player_name == "Anonymous"
        driver.app.shutdown()
        restarted = launch()
        crash(restarted)
        assert restarted.scene.field.text == "Anonymous"

    def test_last_name_is_filled_in_next_time(
        self, driver: AppDriver, launch: Launch
    ) -> None:
        crash(driver)
        driver.frame(0.2, count=3)
        driver.type("Béla")
        driver.key(pygame.K_KP_ENTER)
        driver.click(driver.scene.play_again)
        crash_current_game(driver)
        assert driver.scene.field.text == "Béla"
        driver.app.shutdown()
        restarted = launch()
        crash(restarted)
        assert restarted.scene.field.text == "Béla"

    def test_keys_from_the_game_do_not_reach_the_name(self, driver: AppDriver) -> None:
        crash(driver)
        text = pygame.event.Event(pygame.TEXTINPUT, text="w")
        driver.type("w")
        driver.key(pygame.K_RETURN)
        assert isinstance(driver.scene, GameOverScene)
        driver.frame(0.2, count=3)
        driver.app.handle_event(text)  # still held: no new key press
        assert driver.scene.field.text == ""
        driver.type("x")
        assert driver.scene.field.text == "x"

    def test_key_repeat_is_limited_to_the_name_entry(self, driver: AppDriver) -> None:
        assert pygame.key.get_repeat() == (0, 0)
        crash(driver)
        assert pygame.key.get_repeat() == (400, 40)
        driver.click(driver.scene.submit)
        assert pygame.key.get_repeat() == (0, 0)

    def test_play_again_starts_fresh_with_the_same_difficulty(
        self, driver: AppDriver
    ) -> None:
        driver.settings.update(difficulty=Difficulty.EASY)
        crash(driver)
        driver.click(driver.scene.submit)
        driver.key(pygame.K_RIGHT)
        driver.key(pygame.K_LEFT)
        driver.key(pygame.K_RETURN)
        assert isinstance(driver.scene, GameScene)
        game = driver.scene.engine.game
        assert driver.scene.engine.difficulty is Difficulty.EASY
        assert (game.score, game.length, game.running) == (0, 4, True)

    def test_menu_button(self, driver: AppDriver) -> None:
        crash(driver)
        driver.click(driver.scene.submit)
        driver.click(driver.scene.menu)
        assert isinstance(driver.scene, MenuScene)

    def test_failed_save_is_reported(self, driver: AppDriver) -> None:
        crash(driver)
        pending: Future[int] = Future()
        driver.storage.record_result = lambda *args: pending  # type: ignore
        driver.click(driver.scene.submit)
        driver.frame()
        assert not driver.scene.save_failed
        pending.set_exception(OSError())
        driver.frame()
        assert driver.scene.save_failed


class TestScoreboard:
    def test_three_tabs_show_separate_scores(self, driver: AppDriver) -> None:
        for difficulty in Difficulty:
            driver.storage.record_result(difficulty.label, 10, difficulty, FIXED_NOW)
        driver.click(driver.scene.scoreboard)
        scene = driver.scene
        assert [choice.label for choice in scene.tabs.choices] == ["Easy", "Medium", "Hard"]
        for key, name in (
            (None, "Medium"),
            (pygame.K_RIGHT, "Hard"),
            (pygame.K_LEFT, "Medium"),
            (pygame.K_LEFT, "Easy"),
        ):
            if key is not None:
                driver.key(key)
            driver.frame()
            assert [entry.player_name for entry in scene.table.entries] == [name]

    @pytest.mark.parametrize("by_key", [True, False])
    def test_back(self, driver: AppDriver, by_key: bool) -> None:
        driver.click(driver.scene.scoreboard)
        if by_key:
            driver.key(pygame.K_ESCAPE)
        else:
            driver.click(driver.scene.back)
        assert isinstance(driver.scene, MenuScene)


class TestWindow:
    def test_resize_event_enforces_the_minimum(self, driver: AppDriver) -> None:
        pygame.display.set_mode((400, 300), pygame.RESIZABLE)
        driver.app.handle_event(pygame.event.Event(pygame.VIDEORESIZE))
        driver.frame()
        assert driver.display.surface.get_size() == MIN_WINDOW_SIZE

    def test_screens_fade_into_each_other(self, driver: AppDriver) -> None:
        driver.frame(0.2, count=5)
        driver.app.open_options()
        driver.frame(0.02)
        fading = pygame.image.tobytes(driver.display.surface, "RGB")
        driver.frame(0.2, count=5)
        assert pygame.image.tobytes(driver.display.surface, "RGB") != fading
        assert driver.app._previous_frame is None

    def test_hidden_window_uses_less_cpu(
        self, driver: AppDriver, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        rates: list[int] = []
        driver.app._frame_limiter = type(
            "Limiter", (), {"tick": lambda self, fps: rates.append(fps)}
        )()
        monkeypatch.setattr(pygame.display, "get_active", lambda: False)
        driver.frame()
        assert rates == [INACTIVE_FPS]

    @pytest.mark.parametrize(
        ("health", "words"),
        [(DatabaseHealth.RECOVERED, "damaged"), (DatabaseHealth.TEMPORARY, "cannot")],
    )
    def test_storage_problems_are_shown(
        self, launch: Launch, database_path: Path, health: DatabaseHealth, words: str
    ) -> None:
        if health is DatabaseHealth.RECOVERED:
            database_path.write_bytes(b"garbage" * 500)
        else:
            database_path.mkdir()
        driver = launch()
        assert driver.storage.health is health
        assert words in driver.app.notice
        driver.frame()
        driver.frame(0.25, count=30)
        assert driver.app._notice_left == 0


@pytest.mark.usefixtures("quick_music")
class TestStartup:
    @pytest.fixture(autouse=True)
    def isolated(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
        monkeypatch.setenv(DATA_DIR_VARIABLE, str(tmp_path / "data"))
        monkeypatch.setattr(signal, "signal", lambda *args: None)
        root = logging.getLogger()
        handlers, level = root.handlers[:], root.level
        root.handlers.clear()
        yield
        for handler in root.handlers:
            handler.close()
        root.handlers[:] = handlers
        root.setLevel(level)
        pygame.quit()

    def test_real_wiring_from_start_to_shutdown(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Everything but the hardware is real: SDL runs its dummy drivers."""
        real_start = app_module.Application.start

        def start_and_close(application: app_module.Application) -> None:
            real_start(application)
            assert pygame.display.get_driver() == "dummy"
            assert application.context.now().tzinfo is not None
            pygame.event.post(QUIT)

        monkeypatch.setattr(app_module.Application, "start", start_and_close)
        assert app_module.main() == 0
        assert not pygame.display.get_init()
        assert pygame.mixer.get_init() is None
        assert {path.name for path in (tmp_path / "data").iterdir()} == {
            "snake.sqlite3",
            "snake.log",
        }

    def test_startup_failure_is_reported(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        def fail() -> None:
            raise pygame.error("no display")

        monkeypatch.setattr(app_module, "DisplayManager", fail)
        assert app_module.main() == 1
        assert "no display" in (tmp_path / "data" / "snake.log").read_text()

    def test_unwritable_log_folder_is_not_fatal(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        blocked = tmp_path / "file"
        blocked.touch()
        app_module.configure_logging(blocked)
        assert "No log file" in capsys.readouterr().err

    def test_entry_point_delegates_to_the_application(self) -> None:
        assert importlib.import_module("main").main is app_module.main


def test_scene_defaults_do_nothing(screen: pygame.Surface) -> None:
    scene = Scene()
    before = pygame.image.tobytes(screen, "RGB")
    scene.enter()
    scene.leave()
    scene.layout()
    scene.handle_event(QUIT)
    scene.update(1000)
    scene.draw(screen)
    assert pygame.image.tobytes(screen, "RGB") == before
