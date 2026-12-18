"""Runs database work on one background thread, away from the game loop."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Mapping
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from snake_game.core.difficulty import Difficulty
from snake_game.storage.database import Database, DatabaseHealth, ScoreEntry

logger = logging.getLogger(__name__)


class StorageService:
    """Asynchronous facade over :class:`Database`.

    A single worker executes the requests in order, so a leaderboard asked for
    after saving a score always contains that score.
    """

    def __init__(self, path: Path, executor: Executor | None = None) -> None:
        self._executor = executor or ThreadPoolExecutor(1, thread_name_prefix="storage")
        self._database = self._executor.submit(Database.open, path).result()
        self._closed = False

    @property
    def health(self) -> DatabaseHealth:
        """Return how opening the database went."""
        return self._database.health

    def load_settings(self) -> dict[str, str]:
        """Load settings, waiting for them; only used during startup."""
        try:
            return self._executor.submit(self._database.load_settings).result()
        except sqlite3.Error:
            logger.exception("Could not load the settings; using defaults")
            return {}

    def save_settings(self, values: Mapping[str, str]) -> Future[None]:
        """Save settings in the background."""
        future = self._executor.submit(self._database.save_settings, dict(values))
        future.add_done_callback(_log_failure)
        return future

    def record_result(
        self, player_name: str, score: int, difficulty: Difficulty, created_at: datetime
    ) -> Future[int]:
        """Save a finished game in the background; resolves to its row id."""
        future = self._executor.submit(
            self._database.record_result, player_name, score, difficulty, created_at
        )
        future.add_done_callback(_log_failure)
        return future

    def leaderboard(self, difficulty: Difficulty) -> Future[list[ScoreEntry]]:
        """Load a leaderboard in the background."""
        future = self._executor.submit(self._database.leaderboard, difficulty)
        future.add_done_callback(_log_failure)
        return future

    def close(self) -> None:
        """Finish pending work and close the connection."""
        if self._closed:
            return
        self._closed = True
        self._executor.submit(self._database.close).result()
        self._executor.shutdown(wait=True)


def _log_failure(future: Future[Any]) -> None:
    error = future.exception()
    if error is not None:
        logger.error("Database operation failed", exc_info=error)
