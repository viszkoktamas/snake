"""Frame-rate independent conversion of elapsed time into movement steps."""

from __future__ import annotations

# Progress is counted in (microseconds x cells per second x percent), so one
# cell always costs the same integer amount. Integers make the result
# identical no matter how the elapsed time is split into frames.
STEP_COST = 1_000_000 * 100


class MovementClock:
    """Simulates a one-microsecond fixed timestep, fast-forwarded to steps."""

    def __init__(self) -> None:
        self._progress = 0

    def advance(self, elapsed_us: int, speed: int, percent: int) -> int | None:
        """Run until the next step is due or the time is used up.

        Returns the unused microseconds when a step is due, otherwise None.
        Progress inside a cell survives speed changes, so a boost takes effect
        at once and never causes a jump.
        """
        rate = speed * percent
        needed = -((self._progress - STEP_COST) // rate)
        if elapsed_us < needed:
            self._progress += elapsed_us * rate
            return None
        self._progress += needed * rate - STEP_COST
        return elapsed_us - needed
