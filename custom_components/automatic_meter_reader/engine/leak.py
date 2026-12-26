"""Find leaks. Every home stops using water now and then, but a leak does not."""

from dataclasses import dataclass

import numpy as np

from .picture import Picture

MINUTE, DAY = 60, 86400
# A meter that is read less often misses too many pauses
INTERVAL = 30 * MINUTE
# With more time between two readings, nobody knows if the water stopped. A photo can be
# missing now and then.
GAP = 2 * INTERVAL + MINUTE
# Liters. No home uses this between two readings, so one of them was misread.
JUMP = 5000
# Liters. Less is no big leak, and a home that uses less per day pauses more often.
LITTLE = 300


@dataclass
class Leak:
    """What the readings say so far. Times are in seconds, and water in liters."""

    time: float = 0  # The last reading
    total: float = 0
    wheel: Picture | None = None  # The last wheel when it moved, and the time
    moved: float = 0
    start: float = 0  # Total after the last pause of 20 minutes
    pause: float = 0  # Time of the last pause of an hour
    usual: float = 0  # Use per day, and in how many days this was learned
    days: float = 0

    def update(
        self, wheel: Picture, total: float, digit: float, time: float
    ) -> bool | None:
        """Add a reading, and return if there is a leak, or None if nobody knows.

        One digit of the last wheel can be a liter, or a whole m³.
        """
        passed, used = time - self.time, total - self.total
        self.time, self.total = time, total
        if not 0 < passed <= GAP or not 0 <= used < JUMP:
            self.wheel, self.moved, self.pause, self.start = wheel, time, time, total
            return None
        self.days = min(self.days + passed / DAY, 30)
        self.usual += (used - self.usual * passed / DAY) / self.days

        # The wheel looks different when it turned by a tenth of a digit
        if self.wheel is None or _alike(self.wheel, wheel) < 0.95:
            self.wheel, self.moved = wheel, time
        elif used > 0:  # The last digit can be a printed 0 that never turns
            self.moved = time
        # A minute less, because readings are not exactly on time
        elif time - self.moved >= 19 * MINUTE:
            self.start = total
            if time - self.moved >= 59 * MINUTE:
                self.pause = time

        longest = DAY if self.usual < LITTLE else 2 * DAY
        # While the last wheel turns, the total is up to two digits behind
        most = max(LITTLE, 3 * self.usual) + 2 * digit
        return time - self.pause > longest or total - self.start > most


def _alike(one: Picture, other: Picture) -> float:
    return float(np.corrcoef(one.ravel(), other.ravel())[0, 1])
