"""Market time.

The IESO labels every hour as "hour ending" 1 to 24 in Eastern Standard Time, all year,
with no daylight saving shift. Hour ending 1 is 00:00 to 01:00 EST. Everything here
converts at the edge so the rest of the code never has to think about it.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

EST = timezone(timedelta(hours=-5), name="EST")


def now_market() -> datetime:
    return datetime.now(EST)


def current_hour_ending(now: datetime | None = None) -> tuple[date, int]:
    """The delivery date and hour ending that contain ``now``."""
    now = (now or now_market()).astimezone(EST)
    return now.date(), now.hour + 1


def previous_hour(d: date, h: int) -> tuple[date, int]:
    return (d - timedelta(days=1), 24) if h == 1 else (d, h - 1)


def interval_start(d: date, hour_ending: int, interval: int = 1) -> datetime:
    """Start time (EST) of a 5-minute interval, 1 to 12, within an hour ending."""
    return datetime(d.year, d.month, d.day, tzinfo=EST) + timedelta(hours=hour_ending - 1, minutes=5 * (interval - 1))


def label(d: date, hour_ending: int, interval: int | None = None) -> str:
    """A human-readable label, e.g. '2026-12-03 19:15 EST (HE20, interval 4)'."""
    start = interval_start(d, hour_ending, interval or 1)
    suffix = f"HE{hour_ending}" + (f", interval {interval}" if interval else "")
    return f"{start:%Y-%m-%d %H:%M} EST ({suffix})"
