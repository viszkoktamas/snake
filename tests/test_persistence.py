"""Database, background storage service and settings."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import InlineExecutor

from snake_game import config
from snake_game.core.difficulty import Difficulty
from snake_game.settings import SAVE_DELAY_SECONDS, DisplayMode, Settings, SettingsService
from snake_game.storage import database as database_module
from snake_game.storage.database import LAST_PLAYER_KEY, Database, DatabaseHealth
from snake_game.storage.service import StorageService

NOW = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
EASY, MEDIUM, HARD = Difficulty


@pytest.fixture
def database(database_path: Path) -> Iterator[Database]:
    opened = Database.open(database_path)
    yield opened
    opened.close()


class TestScores:
    def test_round_trip(self, database: Database) -> None:
        row_id = database.record_result("Ada", 120, HARD, NOW)
        (entry,) = database.leaderboard(HARD)
        assert (entry.id, entry.player_name, entry.score) == (row_id, "Ada", 120)
        assert (entry.difficulty, entry.created_at) == (HARD, NOW)

    def test_sorted_descending_with_stable_ties(self, database: Database) -> None:
        database.record_result("late", 50, EASY, NOW + timedelta(hours=1))
        database.record_result("early", 50, EASY, NOW)
        database.record_result("early twin", 50, EASY, NOW)
        database.record_result("low", 10, EASY, NOW)
        database.record_result("top", 90, EASY, NOW)
        names = [entry.player_name for entry in database.leaderboard(EASY)]
        assert names == ["top", "early", "early twin", "late", "low"]

    def test_difficulties_are_separate(self, database: Database) -> None:
        for difficulty in Difficulty:
            database.record_result(difficulty.label, 10, difficulty, NOW)
        for difficulty in Difficulty:
            entries = database.leaderboard(difficulty)
            assert [entry.player_name for entry in entries] == [difficulty.label]

    def test_limited_to_the_top_100(self, database: Database) -> None:
        for score in range(105):
            database.record_result("x", score, EASY, NOW)
        scores = [entry.score for entry in database.leaderboard(EASY)]
        assert scores == list(range(104, 4, -1))

    def test_names_are_data_not_sql(self, database: Database) -> None:
        name = "'); DROP TABLE scores; --"
        database.record_result(name, 1, EASY, NOW)
        assert database.leaderboard(EASY)[0].player_name == name

    def test_failed_score_does_not_change_the_last_name(self, database: Database) -> None:
        database.record_result("Ada", 1, EASY, NOW)
        with pytest.raises(sqlite3.IntegrityError):
            database.record_result("Eve", -1, EASY, NOW)
        assert database.load_settings()[LAST_PLAYER_KEY] == "Ada"
        assert len(database.leaderboard(EASY)) == 1


class TestOpening:
    def test_creates_folders_and_tables(self, tmp_path: Path) -> None:
        path = tmp_path / "new" / "folder" / "game.sqlite3"
        database = Database.open(path)
        database.close()
        connection = sqlite3.connect(path)
        columns = {
            table: [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]
            for table in ("scores", "settings")
        }
        connection.close()
        assert database.health is DatabaseHealth.OK
        assert columns == {
            "scores": ["id", "player_name", "score", "difficulty", "created_at"],
            "settings": ["key", "value"],
        }

    def test_data_survives_reopening(self, database_path: Path) -> None:
        first = Database.open(database_path)
        first.record_result("Ada", 70, MEDIUM, NOW)
        first.close()
        second = Database.open(database_path)
        assert second.leaderboard(MEDIUM)[0].player_name == "Ada"
        assert second.load_settings() == {LAST_PLAYER_KEY: "Ada"}
        second.close()

    def test_corrupted_file_is_set_aside(self, database_path: Path) -> None:
        database_path.write_bytes(b"this is not a database" * 100)
        database = Database.open(database_path)
        assert database.health is DatabaseHealth.RECOVERED
        database.record_result("Ada", 1, EASY, NOW)
        database.close()
        (backup,) = database_path.parent.glob("*.corrupt-*")
        assert backup.read_bytes().startswith(b"this is not a database")

    def test_failed_integrity_check_counts_as_corruption(self, database_path: Path) -> None:
        Database.open(database_path).close()
        data = bytearray(database_path.read_bytes())
        # The header claims unused pages that do not exist. SQLite can open
        # such a file; only the integrity check notices.
        data[36:40] = (5).to_bytes(4, "big")
        database_path.write_bytes(data)
        database = Database.open(database_path)
        database.close()
        assert database.health is DatabaseHealth.RECOVERED

    def test_corrupted_file_that_cannot_be_moved(
        self, database_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(path: Path) -> None:
            raise PermissionError(path)

        monkeypatch.setattr(database_module, "_set_aside", refuse)
        database_path.write_bytes(b"garbage" * 200)
        database = Database.open(database_path)
        assert database.health is DatabaseHealth.TEMPORARY
        database.close()

    def test_inaccessible_path_falls_back_to_memory(self, tmp_path: Path) -> None:
        # A folder cannot be opened as a database file.
        database = Database.open(tmp_path)
        assert database.health is DatabaseHealth.TEMPORARY
        database.record_result("Ada", 5, EASY, NOW)
        assert database.leaderboard(EASY)[0].score == 5
        database.close()
        assert tmp_path.is_dir()


class TestStorageService:
    def test_real_worker_thread_keeps_the_order(self, database_path: Path) -> None:
        storage = StorageService(database_path)
        saved = [storage.record_result("Ada", n, EASY, NOW) for n in range(20)]
        entries = storage.leaderboard(EASY).result(timeout=10)
        assert {entry.id for entry in entries} == {future.result() for future in saved}
        storage.close()
        storage.close()
        assert not [t for t in threading.enumerate() if t.name.startswith("storage")]

    def test_close_finishes_pending_writes(self, database_path: Path) -> None:
        storage = StorageService(database_path)
        storage.save_settings({"music_volume": "12"})
        storage.close()
        reopened = StorageService(database_path)
        assert reopened.load_settings() == {"music_volume": "12"}
        assert reopened.health is DatabaseHealth.OK
        reopened.close()

    def test_errors_are_logged_and_delivered(
        self, database_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        storage = StorageService(database_path, InlineExecutor())
        saboteur = sqlite3.connect(database_path)
        saboteur.executescript("DROP TABLE scores; DROP TABLE settings;")
        saboteur.close()
        assert storage.load_settings() == {}
        for future in (
            storage.save_settings({"a": "b"}),
            storage.record_result("Ada", 1, EASY, NOW),
            storage.leaderboard(EASY),
        ):
            assert isinstance(future.exception(), sqlite3.OperationalError)
        assert caplog.text.count("Database operation failed") == 3
        storage.close()


class TestSettings:
    def test_defaults(self) -> None:
        settings = Settings()
        assert settings.display_mode is DisplayMode.WINDOWED
        assert settings.difficulty is MEDIUM
        assert settings.boost_percent == 150

    def test_exactly_three_modes_and_difficulties(self) -> None:
        assert [mode.value for mode in DisplayMode] == [
            "windowed",
            "fullscreen",
            "borderless",
        ]
        assert [difficulty.label for difficulty in Difficulty] == ["Easy", "Medium", "Hard"]

    @pytest.mark.parametrize(
        "changes",
        [
            {"display_mode": DisplayMode.BORDERLESS},
            {"music_volume": 0},
            {"effects_volume": 100},
            {"difficulty": HARD},
            {"boost_percent": 200},
        ],
    )
    def test_each_setting_persists(
        self, database_path: Path, changes: dict[str, Any]
    ) -> None:
        first = Database.open(database_path)
        service = SettingsService(Settings(), first.save_settings)
        service.update(**changes)
        service.flush()
        first.close()
        second = Database.open(database_path)
        assert Settings.from_storage(second.load_settings()) == Settings(**changes)
        second.close()

    def test_invalid_stored_values_fall_back_individually(self) -> None:
        stored = {
            "display_mode": "hologram",
            "music_volume": "loud",
            "effects_volume": "101",
            "boost_percent": "99",
            "difficulty": "hard",
            LAST_PLAYER_KEY: "ignored",
        }
        assert Settings.from_storage(stored) == Settings(difficulty=HARD)

    @pytest.mark.parametrize(
        "bad", [{"music_volume": -1}, {"effects_volume": 101}, {"boost_percent": 201}]
    )
    def test_out_of_range_updates_are_rejected(self, bad: dict[str, int]) -> None:
        service = SettingsService(Settings(), lambda values: None)
        with pytest.raises(ValueError, match="between"):
            service.update(**bad)
        assert service.current == Settings()


class TestSettingsService:
    @pytest.fixture
    def saved(self) -> list[dict[str, str]]:
        return []

    @pytest.fixture
    def service(self, saved: list[dict[str, str]]) -> SettingsService:
        return SettingsService(Settings(), lambda values: saved.append(dict(values)))

    def test_listeners_get_old_and_new(self, service: SettingsService) -> None:
        changes: list[tuple[int, int]] = []
        service.subscribe(lambda a, b: changes.append((a.music_volume, b.music_volume)))
        service.update(music_volume=10)
        service.update(music_volume=10)
        assert changes == [(60, 10)]

    def test_saves_once_after_changes_settle(
        self, service: SettingsService, saved: list[dict[str, str]]
    ) -> None:
        service.tick(10)
        for volume in range(20):
            service.update(music_volume=volume)
            service.tick(SAVE_DELAY_SECONDS / 2)
        assert saved == []
        service.tick(SAVE_DELAY_SECONDS / 2)
        service.tick(10)
        service.flush()
        assert [values["music_volume"] for values in saved] == ["19"]


def test_data_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(config.DATA_DIR_VARIABLE, raising=False)
    project = Path(config.__file__).resolve().parent.parent
    assert config.data_directory() == project / "data"
    monkeypatch.setenv(config.DATA_DIR_VARIABLE, str(tmp_path))
    assert config.data_directory() == tmp_path
