"""Synchronous SQLite access for scores and settings."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from pathlib import Path

from snake_game.config import LEADERBOARD_LIMIT
from snake_game.core.difficulty import Difficulty

logger = logging.getLogger(__name__)

LAST_PLAYER_KEY = "last_player_name"
BUSY_TIMEOUT_SECONDS = 2.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_name TEXT NOT NULL,
    score INTEGER NOT NULL CHECK (score >= 0),
    difficulty TEXT NOT NULL CHECK (difficulty IN ('easy', 'medium', 'hard')),
    created_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS scores_ranking
    ON scores (difficulty, score DESC, created_at, id);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class DatabaseHealth(Enum):
    """How opening the database went."""

    OK = auto()
    RECOVERED = auto()
    """The file was damaged; it was set aside and a new one was created."""
    TEMPORARY = auto()
    """The file is unusable; data lives in memory until the game closes."""


@dataclass(frozen=True)
class ScoreEntry:
    """One leaderboard row."""

    id: int
    player_name: str
    score: int
    difficulty: Difficulty
    created_at: datetime


class Database:
    """Owns one SQLite connection."""

    def __init__(self, connection: sqlite3.Connection, health: DatabaseHealth) -> None:
        self._connection = connection
        self.health = health

    @classmethod
    def open(cls, path: Path) -> Database:
        """Open or create the database; never raises for a bad file."""
        try:
            return cls(_connect(path), DatabaseHealth.OK)
        except (sqlite3.OperationalError, OSError):
            # Locked, unreadable or unwritable: the file itself may be fine,
            # so it must not be touched.
            logger.exception("Database %s is not accessible", path)
        except sqlite3.DatabaseError:
            logger.exception("Database %s is corrupted", path)
            try:
                _set_aside(path)
                return cls(_connect(path), DatabaseHealth.RECOVERED)
            except (sqlite3.Error, OSError):
                logger.exception("Could not replace the corrupted database")
        connection = sqlite3.connect(":memory:")
        connection.executescript(_SCHEMA)
        return cls(connection, DatabaseHealth.TEMPORARY)

    def load_settings(self) -> dict[str, str]:
        """Return every stored key/value pair."""
        return dict(self._connection.execute("SELECT key, value FROM settings"))

    def save_settings(self, values: Mapping[str, str]) -> None:
        """Insert or update several values in one transaction."""
        with self._connection:
            self._write_settings(values)

    def record_result(
        self, player_name: str, score: int, difficulty: Difficulty, created_at: datetime
    ) -> int:
        """Store a score and the last player name atomically; return its id."""
        with self._connection:
            cursor = self._connection.execute(
                "INSERT INTO scores (player_name, score, difficulty, created_at)"
                " VALUES (?, ?, ?, ?) RETURNING id",
                (player_name, score, difficulty.value, created_at.isoformat()),
            )
            row_id = int(cursor.fetchone()[0])
            self._write_settings({LAST_PLAYER_KEY: player_name})
        return row_id

    def leaderboard(
        self, difficulty: Difficulty, limit: int = LEADERBOARD_LIMIT
    ) -> list[ScoreEntry]:
        """Return the best scores; among equals the earlier one ranks first."""
        rows = self._connection.execute(
            "SELECT id, player_name, score, difficulty, created_at FROM scores"
            " WHERE difficulty = ?"
            " ORDER BY score DESC, created_at ASC, id ASC LIMIT ?",
            (difficulty.value, limit),
        )
        return [
            ScoreEntry(
                row_id, name, score, Difficulty(level), datetime.fromisoformat(created)
            )
            for row_id, name, score, level, created in rows
        ]

    def close(self) -> None:
        """Close the connection; calling it twice is harmless."""
        self._connection.close()

    def _write_settings(self, values: Mapping[str, str]) -> None:
        self._connection.executemany(
            "INSERT INTO settings (key, value) VALUES (?, ?)"
            " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            list(values.items()),
        )


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS)
    try:
        verdict = connection.execute("PRAGMA quick_check").fetchone()[0]
        if verdict != "ok":
            raise sqlite3.DatabaseError(f"Integrity check failed: {verdict}")
        connection.executescript(_SCHEMA)
    except BaseException:
        # An open handle would prevent renaming the file on Windows.
        connection.close()
        raise
    return connection


def _set_aside(path: Path) -> None:
    """Rename a damaged file so that its content can still be rescued."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path.replace(path.with_name(f"{path.name}.corrupt-{stamp}"))
