"""Decide whether a reading can be trusted."""

from datetime import datetime, timedelta

from .align import MIN_MATCH
from .reader import Reading


class ReadingFilter:
    """Keep the last valid total when a reading is unreliable.

    Never silently recalibrates, and never accepts an implausible reading merely
    because it repeats.
    """

    def __init__(
        self, *, min_confidence: float, max_increase_per_hour: float, decimals: int
    ) -> None:
        """Initialize the filter."""
        self._min_confidence = min_confidence
        self._max_increase_per_hour = max_increase_per_hour
        self._decimals = decimals
        # Wheels do not roll over at the same instant, so a reading can briefly lag
        self._slack = 10.0 ** (1 - decimals)
        self.value: float | None = None
        self._time: datetime | None = None
        # The lowest reading that was impossible, and when it was first seen
        self.jump: tuple[float, datetime] | None = None

    def set(self, value: float, time: datetime | None = None) -> None:
        """Set the current total."""
        self.value, self._time, self.jump = value, time, None

    def confirm(self, value: float, time: datetime) -> None:
        """Take over a total explicitly confirmed during calibration."""
        steps = 10**self._decimals
        # While the last wheel turns it counts as 0; do not step backwards for that
        if self.value and round(value * steps) == round(self.value * steps) // 10 * 10:
            value = self.value
        self.set(value, time)

    def _changed(self, reading: Reading) -> list[tuple[str, float]]:
        """Return the non-last digits that differ from the last total."""
        digits = reading.digits
        last = "" if self.value is None else str(round(self.value * 10**self._decimals))
        return [
            (digit, confidence)
            for digit, before, confidence in zip(
                digits[:-1],
                last.zfill(len(digits)) if last else "?" * len(digits),
                reading.confidences,
                strict=False,
            )
            if digit != before
        ]

    def evaluate(self, reading: Reading, time: datetime) -> str:
        """Evaluate a reading and return 'accepted' or a rejection reason."""
        if reading.alignment < MIN_MATCH:
            return "rejected_alignment"
        value, changed = reading.value, self._changed(reading)
        if value is None:
            if self.value is None or [digit for digit, _ in changed] != ["x"]:
                return "indeterminate_digit"
            # One wheel parked between digits when no utility is used
            self.set(self.value, time)
            return "accepted"
        if not all(confidence >= self._min_confidence for _, confidence in changed):
            return "rejected_low_confidence"
        if self.value is not None:
            if value <= self.value - self._slack:
                return "rejected_regression"
            # An impossible reading does not become possible by waiting
            if not self.jump or value <= self.jump[0] - self._slack:
                self.jump = value, time
            waited = self.jump[1] - self._time if self._time else timedelta(hours=1)
            hours = max(waited / timedelta(hours=1), 0) + 0.1
            # A total that was read while the last wheel turned is too low
            if value > self.value + self._slack + self._max_increase_per_hour * hours:
                return "rejected_jump"
            value = max(value, self.value)
        self.set(value, time)
        return "accepted"
