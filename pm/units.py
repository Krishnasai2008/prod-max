import re
from datetime import date, timedelta

_DURATION = re.compile(r"(?:(\d+(?:\.\d+)?)\s*(?:h|hrs?|hours?))?\s*(?:(\d+)\s*(?:m|mins?|minutes?))?", re.IGNORECASE)
MAX_MINUTES = 1000 * 60  # bigger is a typo (a date in the estimate box) and would push the forecast past year 9999
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
MAX_DAYS = 3660  # due dates within ten years of today, for the same reason


def parse_duration(s: str) -> int:
    """'90m', '4h', '1h30m', '2.5h' or '1 hour 30 min' -> minutes. A bare number is refused: 90 could mean minutes or hours."""
    s = s.strip()
    if len(s) > 20:
        raise ValueError(f"bad duration {s[:20]!r}... (try 90m, 4h, 1h30m)")
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        raise ValueError(f"give a unit: {s}m or {s}h")
    m = _DURATION.fullmatch(s)
    if not s or not m:
        raise ValueError(f"bad duration {s!r} (try 90m, 4h, 1h30m)")
    minutes = round(float(m[1] or 0) * 60) + int(m[2] or 0)
    if minutes <= 0:
        raise ValueError(f"duration must be positive: {s!r}")
    if minutes > MAX_MINUTES:
        raise ValueError(f"duration too long: {s!r} (at most 1000h)")
    return minutes


def fmt_duration(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    if h and m:
        return f"{h}h{m}m"
    return f"{h}h" if h else f"{m}m"


def _month(word: str) -> int:
    return next((n for n, name in enumerate(_MONTHS, 1) if len(word) >= 3 and (name.startswith(word) or word == "sept" == name[:4])), 0)


def _written(word: str, today: date) -> date | None:
    """'31/12', '31.12.2027', '31 dec' or 'dec 31': without a year, the next one. None when it is something else."""
    if m := re.fullmatch(r"(\d{1,2})[/.](\d{1,2})(?:[/.](\d{4}))?", word):
        a, b, year = int(m[1]), int(m[2]), m[3]
        if a <= 12 and b <= 12 and a != b:
            raise ValueError(f"{word!r} could be {a} {_MONTHS[b - 1][:3].title()} or {b} {_MONTHS[a - 1][:3].title()}: write"
                             f" '{a} {_MONTHS[b - 1][:3]}' or '{b} {_MONTHS[a - 1][:3]}'")
        day, month = (a, b) if b <= 12 else (b, a)
    elif m := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?[ -]?([a-z]+)\.?(?:[ -](\d{4}))?", word):
        day, month, year = int(m[1]), _month(m[2]), m[3]
    elif m := re.fullmatch(r"([a-z]+)\.?[ -]?(\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))?", word):
        day, month, year = int(m[2]), _month(m[1]), m[3]
    else:
        return None
    if not 1 <= month <= 12:
        return None
    for y in [int(year)] if year else range(today.year, today.year + 9):  # 29 Feb can be eight years away
        try:
            when = date(y, month, day)
        except ValueError:
            continue
        if year or when >= today:
            return when
    return None


def parse_due(s: str, today: date) -> date:
    """'YYYY-MM-DD', '31/12', '31 dec', '+N' days from today, 'yesterday', 'today', 'tomorrow', or a weekday ('fri': the
    next one after today)."""
    word = s.strip().lower()
    if re.fullmatch(r"\+\d{1,6}", s):
        when = today + timedelta(days=int(s[1:]))
    elif word in ("yesterday", "today", "tomorrow"):
        when = today + timedelta(days=("yesterday", "today", "tomorrow").index(word) - 1)
    elif len(word) >= 3 and any(day.startswith(word) for day in _WEEKDAYS):
        target = next(i for i, day in enumerate(_WEEKDAYS) if day.startswith(word))
        when = today + timedelta(days=(target - today.weekday() - 1) % 7 + 1)
    else:
        try:
            when = date.fromisoformat(s.strip())
        except ValueError:
            when = _written(word, today)
            if when is None:
                raise ValueError(f"bad date {s[:40]!r} (try 2026-11-20, 20 nov, +3 or fri)") from None
    if abs((when - today).days) > MAX_DAYS:
        raise ValueError(f"due date must be within ten years: {s!r}")
    return when
