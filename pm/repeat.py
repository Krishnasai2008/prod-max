"""Repeating tasks: which rhythms there are, and when the next one is due."""
import calendar
from datetime import date, timedelta

REPEATS = ("daily", "weekdays", "weekly", "fortnightly", "monthly")


def _step(day: date, repeat: str) -> date:
    if repeat == "weekdays":
        return day + timedelta(days={4: 3, 5: 2}.get(day.weekday(), 1))
    if repeat == "monthly":
        last = calendar.monthrange(day.year, day.month)[1]
        year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
        length = calendar.monthrange(year, month)[1]
        return date(year, month, length if day.day == last else min(day.day, length))  # the last day stays the last day
    return day + timedelta(days={"daily": 1, "weekly": 7, "fortnightly": 14}[repeat])


def next_due(due: date, repeat: str, today: date) -> date:
    """The next date after due that isn't in the past already."""
    due = _step(due, repeat)
    while due < today:
        due = _step(due, repeat)
    return due


def check(repeat: str | None, due: date | None) -> str | None:
    if not repeat:
        return None
    if repeat not in REPEATS:
        raise ValueError(f"repeat must be one of {', '.join(REPEATS)}")
    if due is None:
        raise ValueError("a repeating task needs a due date")
    return repeat
