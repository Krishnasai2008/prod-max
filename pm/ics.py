"""Reading a calendar (.ics): what is coming up, to turn into tasks or days off."""
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

MAX_BYTES = 20_000_000
MAX_EVENTS = 300
_STEP = {"DAILY": 1, "WEEKLY": 7}
_WEEK = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


@dataclass
class Event:
    uid: str
    title: str
    first: date  # the day it happens or is due, in local time
    last: date
    all_day: bool
    course: str | None = None
    repeats: bool = False


def read(source: str) -> str:
    """The text of a calendar file, or of the calendar at an address."""
    if re.match(r"(?:https?|webcal)://", source, re.IGNORECASE):
        url = re.sub(r"^webcal://", "https://", source, flags=re.IGNORECASE)
        try:
            if not urlsplit(url).hostname:
                raise ValueError
            with urlopen(Request(url, headers={"User-Agent": "calendar-reader"}), timeout=20) as response:
                data = response.read(MAX_BYTES + 1)
        except HTTPError as e:
            with e:
                gone = "its address may have changed" if e.code in (401, 403, 404, 410) else "try again later"
            raise ValueError(f"can't read that calendar: the site answers {e.code}; {gone}") from None
        except OSError:
            raise ValueError(f"can't read that calendar: {urlsplit(url).hostname} can't be reached; is the internet on?") from None
        except ValueError:
            raise ValueError("can't read that calendar: check its address") from None
    else:
        try:
            path = Path(source).expanduser()
            with open(path, "rb") as f:
                data = f.read(MAX_BYTES + 1)
        except (OSError, RuntimeError) as e:
            raise ValueError(f"can't read {source}: {getattr(e, 'strerror', None) or e}") from None
    if len(data) > MAX_BYTES:
        raise ValueError("that calendar is too large")
    text = data.decode("utf-8-sig", "replace")
    if "BEGIN:VCALENDAR" not in text.upper():
        raise ValueError("that isn't a calendar (.ics)")
    return text


def _unescape(value: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], value).strip()


def _when(params: str, value: str) -> tuple[datetime, bool]:
    """(local time, is it a whole day)"""
    value = value.strip()
    if re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value, "%Y%m%d"), True
    moment = datetime.strptime(value.rstrip("Zz")[:15], "%Y%m%dT%H%M%S")
    if value[-1:] in "Zz":
        return moment.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None), False
    if zone := re.search(r'TZID="?([^";:]+)', params, re.IGNORECASE):
        try:
            return moment.replace(tzinfo=ZoneInfo(zone[1])).astimezone().replace(tzinfo=None), False
        except (OSError, ValueError, LookupError):
            pass  # a zone this computer doesn't know: take the clock time as it is
    return moment, False


def _rule(text: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in text.upper().split(";") if "=" in part)


def _in_month(year: int, month: int, day: int, by_day: str) -> date | None:
    """That day of the month, or the one by_day names (2TU: the second Tuesday, -1FR: the last Friday); None when it has none."""
    days = monthrange(year, month)[1]
    if by_day:
        nth, weekday = int(by_day[:-2]), _WEEK.index(by_day[-2:])
        start = date(year, month, 1) if nth > 0 else date(year, month, days)
        ahead = (weekday - start.weekday()) % 7 + 7 * (nth - 1) if nth > 0 else -((start.weekday() - weekday) % 7) + 7 * (nth + 1)
        found = start + timedelta(days=ahead)
        return found if found.month == month else None
    return date(year, month, day) if day <= days else None


def _monthly(first: date, rule: dict[str, str], today: date, every: int) -> date | None:
    """The next day of a monthly or yearly event."""
    by_day, by_date = rule.get("BYDAY", ""), rule.get("BYMONTHDAY", str(first.day))
    if (by_day and not re.fullmatch(r"(?:[1-5]|-[1-5])(?:MO|TU|WE|TH|FR|SA|SU)", by_day)) or not re.fullmatch(r"[1-9]\d?", by_date):
        return None  # a rule this doesn't know
    start = first.year * 12 + first.month - 1
    gone = max(0, (today.year * 12 + today.month - 1 - start) // every)
    for n in range(gone, gone + 60):
        if rule.get("COUNT", "").isdigit() and n >= int(rule["COUNT"]):
            return None
        year, month = divmod(start + n * every, 12)
        day = _in_month(year, month + 1, int(by_date), by_day)
        if day and day >= today:
            return day
    return None


def _upcoming(first: date, rule: dict[str, str], today: date) -> date | None:
    """The first day of a repeating event from today on; None when it is over, or repeats in a way this doesn't know."""
    if first >= today or not rule:
        return first
    until = None
    if match := re.match(r"\d{8}", rule.get("UNTIL", "")):
        until = datetime.strptime(match[0], "%Y%m%d").date()
    every = max(1, int(rule["INTERVAL"])) if rule.get("INTERVAL", "").isdigit() else 1
    if rule.get("FREQ") in ("MONTHLY", "YEARLY"):
        day = _monthly(first, rule, today, every * (12 if rule["FREQ"] == "YEARLY" else 1))
        return None if day is None or (until and day > until) else day
    if rule.get("FREQ") not in _STEP:
        return None
    step = _STEP[rule["FREQ"]] * every
    days = [first]
    if rule["FREQ"] == "WEEKLY" and (names := rule.get("BYDAY")):
        monday = first - timedelta(days=first.weekday())
        days = [monday + timedelta(days=_WEEK.index(n)) for n in names.split(",") if n in _WEEK] or [first]
    found = []
    for day in days:
        times = max(0, -(-(today - day).days // step))
        if rule.get("COUNT", "").isdigit() and times * len(days) >= int(rule["COUNT"]):
            continue
        found.append(day + timedelta(days=times * step))
    day = min(found, default=None)
    return None if day is None or (until and day > until) else day


def _entries(text: str) -> list[dict]:
    """The events and to-dos in the file: {name: (parameters, value)}, and every EXDATE in a list."""
    found, entry, depth = [], None, 0
    for line in re.sub(r"\r?\n[ \t]", "", text).splitlines():
        name, _, value = line.partition(":")
        name = name.upper()
        if name == "BEGIN" and value.strip().upper() in ("VEVENT", "VTODO"):
            entry, depth = {"EXDATE": []}, 0
        elif entry is None:
            continue
        elif name == "BEGIN":
            depth += 1  # an alarm inside the event
        elif name == "END" and depth:
            depth -= 1
        elif name == "END":
            found.append(entry)
            entry = None
        elif not depth:
            while line.count('"') and '"' in name and name.count('"') % 2:  # a colon inside a quoted parameter
                more, _, value = value.partition(":")
                name += ":" + more.upper()
            key, _, params = name.partition(";")
            if key == "EXDATE":
                entry[key] += [(params, part) for part in value.split(",")]
            else:
                entry.setdefault(key, (params, value))
    return found


def events(text: str, today: date, days: int = 400) -> list[Event]:
    """What is still to come, the soonest first. Of something that repeats, that is the next time only."""
    entries = _entries(text)
    changed: dict[str, list] = {}  # single dates of a series that have an entry of their own
    for entry in entries:
        if "RECURRENCE-ID" in entry:
            changed.setdefault(entry.get("UID", ("", ""))[1].strip(), []).append(entry["RECURRENCE-ID"])
    begins: dict[str, date] = {}  # the first day of every series
    found = []
    for entry in sorted(entries, key=lambda e: "RECURRENCE-ID" in e):
        if event := _event(entry, today, changed, begins):
            found.append(event)
    end = today + timedelta(days=days)
    coming = {e.uid: e for e in reversed(found) if e.last >= today and e.first <= end}
    return sorted(coming.values(), key=lambda e: (e.first, e.title))[:MAX_EVENTS]


def _event(entry: dict, today: date, changed: dict[str, list], begins: dict[str, date]) -> Event | None:
    title = " ".join(_unescape(entry.get("SUMMARY", ("", ""))[1]).split())[:200]
    start = entry.get("DUE") or entry.get("DTSTART")
    uid = entry.get("UID", ("", ""))[1].strip()
    if start is None:
        return None
    try:
        begun, all_day = _when(*start)
        ended = _when(*entry["DTEND"])[0] if "DTEND" in entry else begun
        first = begun.date()
        shift = timedelta(0)
        if all_day:
            last = max(first, ended.date() - timedelta(days=1))  # an all-day event ends the morning after
        else:
            last = max(first, ended.date())
            if begun.hour == begun.minute == 0 and ended <= begun:  # "due 00:00" means the night before
                shift = timedelta(days=1)
                first = last = first - shift
        length = last - first
        rule = _rule(entry.get("RRULE", ("", ""))[1])
        if "RECURRENCE-ID" in entry:
            moved = first
            planned = _when(*entry["RECURRENCE-ID"])[0].date() - shift
            if planned != begins.get(uid):
                uid += f"@{planned}"  # what that time of the series is called below
        else:
            begins.setdefault(uid, first)
            skipped = {_when(*when)[0].date() - shift for when in [*entry["EXDATE"], *(changed.get(uid, []) if rule else [])]}
            moved = _upcoming(first, rule, today)
            while moved in skipped:
                moved = _upcoming(first, rule, moved + timedelta(days=1)) if rule else None
        until = moved + length if moved else None
    except (ValueError, OverflowError):
        return None
    if moved is None or not title or entry.get("STATUS", ("", ""))[1].strip().upper() in ("CANCELLED", "COMPLETED"):
        return None
    uid = uid or f"{title}@{first}"
    if moved != first:
        uid += f"@{moved}"
    course = _unescape(entry.get("CATEGORIES", ("", ""))[1]).split(",")[0].strip()[:60] or None
    return Event(uid[:300], title, moved, until, all_day, course, bool(rule) or "RECURRENCE-ID" in entry)


def series(uid: str) -> str | None:
    """What a repeating event is called as a whole, when uid is one of its later times."""
    whole = re.sub(r"@\d{4}-\d\d-\d\d$", "", uid)
    return whole if whole != uid else None


def seen(conn) -> set[str]:
    return {r["uid"] for r in conn.execute("SELECT uid FROM calendar_seen")}


def mark(conn, uid: str, now: datetime, task_id: int | None = None, day: date | None = None) -> bool:
    """This event is dealt with; task_id and day when it became a task. False when it was marked before."""
    new = conn.execute("INSERT OR IGNORE INTO calendar_seen(uid, seen) VALUES(?, ?)", (uid, now.isoformat(timespec="seconds"))).rowcount
    if task_id is not None:
        conn.execute("UPDATE calendar_seen SET task_id=?, day=? WHERE uid=?", (task_id, day.isoformat(), uid))
    conn.execute("DELETE FROM calendar_new WHERE uid=?", (uid,))
    conn.commit()
    return new == 1


def name(text: str) -> str | None:
    """What the calendar calls itself."""
    found = re.search(r"^X-WR-CALNAME(?:;[^:\r\n]*)?:(.*)$", re.sub(r"\r?\n[ \t]", "", text), re.IGNORECASE | re.MULTILINE)
    return " ".join(_unescape(found[1]).split())[:80] or None if found else None


# --- writing one -----------------------------------------------------------------------------------

_OWN = "@pm.prod-max"


def own(uid: str) -> bool:
    """Whether the event came from write: a calendar that holds pm's own deadlines must not add them again."""
    return _OWN in uid


def _escape(value: str) -> str:
    return re.sub(r"([\\;,])", r"\\\1", value).replace("\r", "").replace("\n", "\\n")


def _fold(line: str) -> str:
    """At most 75 bytes a line; the rest goes on after a space."""
    parts, size = [""], 0
    for ch in line:
        width = len(ch.encode())
        if size + width > 74:
            parts.append(" ")
            size = 1
        parts[-1] += ch
        size += width
    return "\r\n".join(parts)


def write(tasks: list[dict], now: datetime) -> str:
    """The open deadlines ({id, title, due, start_by, est}) as a calendar file."""
    stamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//prod-max//pm//EN", "X-WR-CALNAME:pm deadlines"]
    for t in tasks:
        lines += ["BEGIN:VEVENT", f"UID:task-{t['id']}{_OWN}", f"DTSTAMP:{stamp}", f"DTSTART;VALUE=DATE:{t['due']:%Y%m%d}",
                  f"DTEND;VALUE=DATE:{t['due'] + timedelta(days=1):%Y%m%d}", f"SUMMARY:{_escape(t['title'])}",
                  f"DESCRIPTION:{_escape(f'Start by {t['start_by']}. Your estimate: {t['est']}.')}", "TRANSP:TRANSPARENT", "END:VEVENT"]
    return "\r\n".join(_fold(line) for line in [*lines, "END:VCALENDAR"]) + "\r\n"
