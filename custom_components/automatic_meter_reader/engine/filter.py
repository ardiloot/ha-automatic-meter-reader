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

    def _known(self, reading: Reading) -> str:
        """Return the digits, with an x for those that changed and are not clear."""
        old = "?" * len(reading.digits)
        if self.value is not None:
            old = str(round(self.value * 10**self._decimals)).zfill(len(old))
        known, same = "", True
        for digit, sure, before in zip(
            reading.digits, reading.confidences, old, strict=False
        ):
            same = same and digit == before
            known += digit if same or sure >= self._min_confidence else "x"
        return known

    def evaluate(self, reading: Reading, time: datetime) -> str:
        """Evaluate a reading and return 'accepted' or a rejection reason."""
        if reading.alignment < MIN_MATCH:
            return "rejected_alignment"
        known, total, steps = self._known(reading), self.value, 10**self._decimals
        wheels, last_wheel = known[:-1], known[-1].replace("x", "0")
        if "x" in wheels:
            # The meter can stop while a wheel turns. Then the total must still fit.
            if (
                total is not None
                and wheels.count("x") == 1
                and any(
                    abs(int(wheels.replace("x", digit) + last_wheel) / steps - total)
                    <= self._slack
                    for digit in "0123456789"
                )
            ):
                self.set(total, time)
                return "accepted"
            between = "x" in reading.digits[:-1]
            return "indeterminate_digit" if between else "rejected_low_confidence"
        value = int(wheels + last_wheel) / steps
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
