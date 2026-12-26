"""How many focus hours each day holds: the usual day, weekdays that differ, and single days off or cut short."""
from bisect import bisect_left
from datetime import date, timedelta
from itertools import accumulate

from pm.db import get_setting, parse_week

AHEAD = 400  # days looked at one by one; work beyond them runs at the average week's speed
MAX_RANGE = 366


class Caps:
    """The minutes of focus time in every day from `today` on."""

    def __init__(self, today: date, usual: list[int], special: dict[date, int], first: int | None = None):
        """usual: minutes per weekday, Monday first. first: what is left of today, when it isn't the whole day."""
        self.today = today
        self._week = max(1, sum(usual))
        self.days = [special.get(day, usual[day.weekday()]) for day in (today + timedelta(days=n) for n in range(AHEAD))]
        whole = self.days[0]
        self._total = list(accumulate([whole if first is None else first, *self.days[1:]]))

    def days_for(self, minutes: float) -> int:
        """How many days from today, today included, the work takes."""
        work = max(1, round(minutes))  # whole minutes, so float noise can't spill into a new day
        if work <= self._total[-1]:
            return bisect_left(self._total, work) + 1
        return AHEAD + -(-(work - self._total[-1]) * 7 // self._week)

    def start_by(self, minutes: float, due: date) -> date:
        """The last day to start and still finish by the end of due; never before today."""
        work = max(1, round(minutes))
        last = (due - self.today).days
        if last >= AHEAD:  # far away: at the average week's speed
            return max(self.today, due - timedelta(days=-(-work * 7 // self._week) - 1))
        for n in range(last, 0, -1):
            work -= self.days[n]
            if work <= 0:
                return self.today + timedelta(days=n)
        return self.today

    def key(self) -> tuple:
        return tuple(self._total)


def same(minutes: int, today: date, first: int | None = None) -> Caps:
    return Caps(today, [minutes] * 7, {}, first)


def usual(conn, hours: float | None = None) -> list[int]:
    """Minutes per weekday, Monday first. hours stands in for hours_per_day (a what-if)."""
    base = float(get_setting(conn, "hours_per_day", "4")) if hours is None else hours
    week = parse_week(get_setting(conn, "week_hours", ""))
    return [round(week.get(n, base) * 60) for n in range(7)]


def caps(conn, today: date, hours: float | None = None, first: int | None = None) -> Caps:
    special = {date.fromisoformat(r["day"]): round(r["hours"] * 60)
               for r in conn.execute("SELECT day, hours FROM days_off WHERE day >= ?", (today.isoformat(),))}
    return Caps(today, usual(conn, hours), special, first)


def cap_on(conn, day: date, hours: float | None = None) -> int:
    row = conn.execute("SELECT hours FROM days_off WHERE day=?", (day.isoformat(),)).fetchone()
    return round(row["hours"] * 60) if row else usual(conn, hours)[day.weekday()]


def take_off(conn, first: date, last: date | None = None, hours: float = 0, note: str | None = None) -> int:
    """Mark days as off, or as having only so many hours. Returns how many."""
    last = last or first
    count = (last - first).days + 1
    if count < 1:
        raise ValueError("the last day is before the first")
    if count > MAX_RANGE:
        raise ValueError("at most a year at a time")
    if not 0 <= hours <= 16:
        raise ValueError("hours must be between 0 and 16")
    conn.executemany("INSERT INTO days_off(day, hours, note) VALUES(?,?,?)"
                     " ON CONFLICT(day) DO UPDATE SET hours=excluded.hours, note=excluded.note",
                     [((first + timedelta(days=n)).isoformat(), hours, (note or "").strip()[:200] or None) for n in range(count)])
    conn.commit()
    return count


def back_on(conn, first: date, last: date | None = None) -> int:
    gone = conn.execute("DELETE FROM days_off WHERE day BETWEEN ? AND ?", (first.isoformat(), (last or first).isoformat())).rowcount
    conn.commit()
    return gone


def off_days(conn, today: date) -> list[dict]:
    """The marked days from today on, neighbours with the same hours and note joined."""
    found: list[dict] = []
    for row in conn.execute("SELECT day, hours, note FROM days_off WHERE day >= ? ORDER BY day", (today.isoformat(),)):
        day = date.fromisoformat(row["day"])
        last = found[-1] if found else None
        if last and last["to"] + timedelta(days=1) == day and (last["hours"], last["note"]) == (row["hours"], row["note"]):
            last["to"] = day
        else:
            found.append({"from": day, "to": day, "hours": row["hours"], "note": row["note"]})
    return found
