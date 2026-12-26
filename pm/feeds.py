"""Calendars pm keeps an eye on: a deadline that moves there moves here, and new events wait to be picked."""
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

from pm import ics
from pm.tasks import _ts, add_task, edit_task, get_task

EVERY = timedelta(hours=3)
MAX_FEEDS = 20
KEEP_NOTICES = 20
PATIENCE = timedelta(days=1)  # a calendar that can't be read for this long is worth a word
_ALL = "every "  # before the name of a series that was left out


def notice(conn, text: str, now: datetime) -> None:
    """Something that changed by itself, said on Today until it is read."""
    conn.execute("INSERT INTO notices(ts, text) VALUES(?, ?)", (_ts(now), text))
    conn.execute("DELETE FROM notices WHERE id NOT IN (SELECT id FROM notices ORDER BY id DESC LIMIT ?)", (KEEP_NOTICES,))
    conn.commit()


def notices(conn) -> list[dict]:
    return [{"id": r["id"], "text": r["text"]} for r in conn.execute("SELECT id, text FROM notices ORDER BY id")]


def clear_notices(conn, up_to: int) -> None:
    conn.execute("DELETE FROM notices WHERE id <= ?", (up_to,))
    conn.commit()


def _address(source: str) -> str:
    source = re.sub(r"^webcal://", "https://", source.strip(), flags=re.IGNORECASE)
    if not re.match(r"https?://", source, re.IGNORECASE):
        raise ValueError("pm can only follow a calendar that has an address (https://…); a file has to be read again by hand")
    return source


def feeds(conn) -> list[dict]:
    """An address often is the key to a private calendar, so only its site is given out."""
    return [{"id": r["id"], "name": r["name"], "site": urlsplit(r["source"]).hostname, "est_min": r["est_min"],
             "checked": r["checked"], "error": r["error"]} for r in conn.execute("SELECT * FROM calendars ORDER BY id")]


def follow(conn, source: str, now: datetime, est_min: int | None = None, text: str | None = None) -> int:
    """est_min: add new events as tasks of that length without asking."""
    source = _address(source)
    text = text or ics.read(source)
    if row := conn.execute("SELECT id FROM calendars WHERE source=?", (source,)).fetchone():
        conn.execute("UPDATE calendars SET est_min=? WHERE id=?", (est_min, row["id"]))
        conn.commit()
        return row["id"]
    if len(feeds(conn)) >= MAX_FEEDS:
        raise ValueError(f"at most {MAX_FEEDS} calendars")
    name = ics.name(text) or urlsplit(source).hostname
    feed = conn.execute("INSERT INTO calendars(source, name, est_min, checked) VALUES(?,?,?,?)", (source, name, est_min, _ts(now))).lastrowid
    conn.commit()
    return feed


def unfollow(conn, feed_id: int) -> str:
    row = conn.execute("SELECT name FROM calendars WHERE id=?", (feed_id,)).fetchone()
    if row is None:
        raise LookupError(f"no calendar {feed_id}")
    conn.execute("DELETE FROM calendar_new WHERE calendar_id=?", (feed_id,))
    conn.execute("DELETE FROM calendars WHERE id=?", (feed_id,))
    conn.commit()
    return row["name"]


def waiting(conn, today: date) -> list[ics.Event]:
    """New events in the followed calendars that nobody has decided about."""
    return [ics.Event(r["uid"], r["title"], date.fromisoformat(r["first"]), date.fromisoformat(r["last"]), bool(r["all_day"]), r["course"])
            for r in conn.execute("SELECT * FROM calendar_new WHERE last >= ? ORDER BY first, title", (today.isoformat(),))]


def _moved(conn, event: ics.Event, row, now: datetime) -> str | None:
    """A task made from this event follows it, unless you gave it a date of your own."""
    if row["task_id"] is None or row["day"] == event.last.isoformat():
        return None
    first = conn.execute("UPDATE calendar_seen SET day=? WHERE uid=? AND day=?", (event.last.isoformat(), event.uid, row["day"])).rowcount
    conn.commit()
    if not first:  # the app and the daemon looked at the same time
        return None
    try:
        task = get_task(conn, row["task_id"], now)
    except LookupError:
        return None
    if task.done_at or task.due is None or task.due.isoformat() != row["day"]:
        return None
    edit_task(conn, task.id, now, due=event.last)
    return f"#{task.id} {task.title} moved to {event.last:%a %Y-%m-%d} (it was {task.due:%a %Y-%m-%d})"


def _apply(conn, feed, found: list[ics.Event], now: datetime) -> list[str]:
    said = []
    known = {r["uid"]: r for r in conn.execute("SELECT * FROM calendar_seen")}

    def left_out(event: ics.Event) -> bool:
        """Leaving out one Monday's lecture leaves out the others."""
        whole = ics.series(event.uid) or event.uid
        return event.repeats and (_ALL + whole in known or (whole in known and known[whole]["task_id"] is None))
    fresh = [e for e in found if e.uid not in known and not left_out(e) and not ics.own(e.uid)]
    for event in found:
        if event.uid in known and (line := _moved(conn, event, known[event.uid], now)):
            said.append(line)
    if feed["est_min"]:
        for event in fresh:
            if not ics.mark(conn, event.uid, now):  # another pm was first
                continue
            task_id = add_task(conn, event.title, feed["est_min"], now=now, due=event.last, course=event.course)
            ics.mark(conn, event.uid, now, task_id, event.last)
            said.append(f"new from {feed['name']}: #{task_id} {event.title}, due {event.last:%a %Y-%m-%d}")
        fresh = []
    before = {r["uid"] for r in conn.execute("SELECT uid FROM calendar_new")}
    conn.execute("DELETE FROM calendar_new WHERE calendar_id=?", (feed["id"],))
    conn.executemany("INSERT OR REPLACE INTO calendar_new(uid, calendar_id, title, first, last, all_day, course) VALUES(?,?,?,?,?,?,?)",
                     [(e.uid, feed["id"], e.title, e.first.isoformat(), e.last.isoformat(), e.all_day, e.course) for e in fresh])
    conn.commit()
    if new := sum(e.uid not in before for e in fresh):
        said.append(f"{new} new event{'' if new == 1 else 's'} in {feed['name']}: choose what to do with {'it' if new == 1 else 'them'} under Import")
    return said


def sync(conn, now: datetime, force: bool = False) -> tuple[list[str], list[str]]:
    """Look at the calendars whose turn it is. Returns (what changed, what went wrong for the first time)."""
    said, wrong = [], []
    for feed in conn.execute("SELECT * FROM calendars ORDER BY id").fetchall():
        last = datetime.fromisoformat(feed["checked"]) if feed["checked"] else None
        if not force and last is not None and timedelta(0) <= now - last < EVERY:
            continue
        error = None
        try:
            found = ics.events(ics.read(feed["source"]), now.date())
        except ValueError as e:
            error = str(e)
            if force or error != feed["error"]:
                wrong.append(f"{feed['name']}: {error}")
        failed = None if error is None else feed["failed"] or _ts(now)
        conn.execute("UPDATE calendars SET checked=?, error=?, failed=? WHERE id=?", (_ts(now), error, failed, feed["id"]))
        conn.commit()
        if error and last and (since := datetime.fromisoformat(failed)) + PATIENCE <= now and last < since + PATIENCE:
            said.append(f"{feed['name']} can't be read since {since:%a %Y-%m-%d}, so its deadlines aren't kept up to date: see Import")
        if error is None:
            said += _apply(conn, feed, found, now)
    for line in said:
        notice(conn, line, now)
    return said, wrong


def settle(conn, uids: list[str], now: datetime) -> None:
    """These events are left out: don't offer them again, nor their next times."""
    for uid in uids:
        ics.mark(conn, uid, now)
        if whole := ics.series(uid):
            ics.mark(conn, _ALL + whole, now)
