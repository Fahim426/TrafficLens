"""India time. The road is in India, so every shown time is, wherever the laptop is.

Times are kept as seconds in UTC (Unix time) and only turned into text here.
India has no summer time, so a fixed offset is exact.
"""

from datetime import datetime, timedelta, timezone

OFFSET_MINUTES = 330
INDIA = timezone(timedelta(minutes=OFFSET_MINUTES), "IST")


def india(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, INDIA)


def stamp(seconds: float, form="%Y-%m-%d %H:%M:%S") -> str:
    return india(seconds).strftime(form)


def day_start(day: str) -> float:
    """Midnight in India at the start of a day such as 2026-12-25. Raises ValueError."""
    return datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=INDIA).timestamp()
