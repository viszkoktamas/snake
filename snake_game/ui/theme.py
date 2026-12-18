"""Design system: colours, spacing and type sizes shared by every screen."""

from __future__ import annotations

from snake_game.core.difficulty import Difficulty

Color = tuple[int, int, int]

# Surfaces
BACKGROUND: Color = (13, 27, 30)
BACKGROUND_EDGE: Color = (8, 17, 20)
PANEL: Color = (21, 42, 45)
PANEL_RAISED: Color = (31, 59, 62)
PANEL_LINE: Color = (46, 80, 82)

# Text
TEXT: Color = (244, 238, 222)
TEXT_MUTED: Color = (152, 178, 172)
TEXT_ON_ACCENT: Color = (25, 27, 22)

# Accents
LEAF: Color = (166, 222, 112)
LEAF_DEEP: Color = (42, 146, 124)
CORAL: Color = (255, 125, 94)
GOLD: Color = (247, 200, 102)

# Board
BOARD: Color = (17, 35, 38)
BOARD_ALTERNATE: Color = (20, 40, 43)
BOARD_BORDER: Color = (104, 158, 146)
HIGHLIGHT: Color = (247, 218, 150)

DIFFICULTY_COLORS = {
    Difficulty.EASY: LEAF,
    Difficulty.MEDIUM: GOLD,
    Difficulty.HARD: CORAL,
}

# Type sizes and corner radius at the minimum window size
SIZE_DISPLAY = 76
SIZE_TITLE = 38
SIZE_SCORE = 46
SIZE_HEADING = 22
SIZE_BODY = 18
SIZE_SMALL = 15
RADIUS = 12


def mix(first: Color, second: Color, amount: float) -> Color:
    """Blend two colours; 0 returns the first and 1 the second."""
    amount = min(1.0, max(0.0, amount))
    red, green, blue = (
        round(a + (b - a) * amount) for a, b in zip(first, second, strict=True)
    )
    return red, green, blue
