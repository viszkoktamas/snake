"""Application-wide constants that the player cannot change."""

from __future__ import annotations

import os
from pathlib import Path

APP_TITLE = "Snake"

# Board -----------------------------------------------------------------------
BOARD_COLUMNS = 50
BOARD_ROWS = 50
DEFAULT_CELL_PIXELS = 10

# Window ----------------------------------------------------------------------
# Every screen is designed for MIN_WINDOW_SIZE and scaled up from there, so
# nothing can be cut off at the smallest size the window allows.
MIN_WINDOW_SIZE = (880, 620)
DEFAULT_WINDOW_SIZE = (900, 640)
ACTIVE_FPS = 60
INACTIVE_FPS = 10

# Longest frame the simulation accepts; a stalled process must not make the
# snake leap across the board when it wakes up.
MAX_FRAME_MICROSECONDS = 250_000

# Sprint boost ----------------------------------------------------------------
BOOST_MIN_PERCENT = 100
BOOST_MAX_PERCENT = 200
BOOST_DEFAULT_PERCENT = 150

# Players and leaderboards ----------------------------------------------------
ANONYMOUS_NAME = "Anonymous"
MAX_NAME_LENGTH = 16
LEADERBOARD_LIMIT = 100

# Storage ---------------------------------------------------------------------
DATA_DIR_VARIABLE = "SNAKE_DATA_DIR"
DATABASE_FILENAME = "snake.sqlite3"


def data_directory() -> Path:
    """Return the folder for the database and log file.

    Defaults to ``data`` next to ``main.py`` and can be redirected with the
    ``SNAKE_DATA_DIR`` environment variable.
    """
    override = os.environ.get(DATA_DIR_VARIABLE)
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "data"
