"""How often something that keeps failing may be started again."""

MOST = 5
PERIOD = 3600.0
FIRST_WAIT = 5.0


class RestartLimit:
    """Waits a little longer after each restart, and allows only `most` in any `period`.

    After that it waits until the oldest one is an hour old. It never gives up for good,
    because nobody may be near the laptop. Times are seconds from a clock that never jumps.
    """

    def __init__(self, most=MOST, period=PERIOD, first_wait=FIRST_WAIT):
        self.most, self.period, self.first_wait = most, period, first_wait
        self.times: list[float] = []

    def add(self, now: float):
        self.times = [t for t in self.times if now - t < self.period] + [now]

    def reached(self, now: float) -> bool:
        return sum(now - t < self.period for t in self.times) >= self.most

    def delay(self, now: float) -> float:
        """Seconds to wait before the next restart, for something that failed at `now`."""
        recent = [t for t in self.times if now - t < self.period]
        if len(recent) >= self.most:
            return recent[-self.most] + self.period - now
        return self.first_wait * 2 ** len(recent)
