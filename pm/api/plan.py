"""The forecast, days off, calendars and stats."""
import math
import random
import threading
from datetime import datetime, timedelta

from pm import accuracy, feeds, ics, lh, stats, weekly
from pm.api.common import Raw, _day, _text, _title
from pm.calibrate import posteriors
from pm.db import DEFAULTS, get_setting
from pm.risk import LEARNED, day as risk_day, simulate
from pm.tasks import add_task, finished_ratios, open_tasks
from pm.units import fmt_duration, parse_duration
from pm.week import caps, take_off

_CACHE: dict[tuple, tuple] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 16


def _forecast(conn, now: datetime, hours: float | None = None, skip: int = 0):
    """hours stands in for hours_per_day; skip starts that many days later."""
    left = None if skip else risk_day(conn, now, hours).left  # a later start day is still whole
    today = now.date() + timedelta(days=skip)
    room = caps(conn, today, hours, left)
    tasks = open_tasks(conn, now)
    ratios = finished_ratios(conn)
    post = posteriors(ratios)
    key = (today, room.key(), tuple(room.days),
           tuple((t.id, t.kind, t.est_min, t.due, t.logged_min) for t in tasks),
           tuple(ratios))
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry is None:
            entry = simulate(tasks, post, room, today, rng=random.Random(0))
            _CACHE[key] = entry
            if len(_CACHE) > _CACHE_MAX:
                del _CACHE[next(iter(_CACHE))]
    risks, crunch = entry
    return tasks, post, risks, crunch


def _risk(conn, query: dict[str, str], now: datetime) -> dict:
    setting = float(get_setting(conn, "hours_per_day", DEFAULTS["hours_per_day"]))
    raw_hours = query.get("hours")
    if raw_hours is None:
        hours = setting
    else:
        try:
            hours = float(raw_hours)
        except (TypeError, ValueError):
            raise ValueError("hours must be between 0.1 and 16") from None
        if not math.isfinite(hours) or not 0.1 <= hours <= 16:
            raise ValueError("hours must be between 0.1 and 16")
    raw_skip = query.get("skip")
    if raw_skip is None:
        skip = 0
    else:
        if (not isinstance(raw_skip, str) or not raw_skip.isascii()
                or not raw_skip.isdigit() or int(raw_skip) > 60):
            raise ValueError("skip must be between 0 and 60")
        skip = int(raw_skip)
    today = now.date() + timedelta(days=skip)
    base_crunch = _forecast(conn, now)[3]
    tasks, _, risks, crunch = _forecast(conn, now, hours, skip)
    by_id = {t.id: t for t in tasks}
    queue_by = min((r.start_by for r in risks), default=None)
    return {
        "today": today.isoformat(),
        "hours": hours,
        "skip": skip,
        "set_hours": setting,
        "crunch": crunch,
        "base_crunch": base_crunch,
        "start_queue_by": queue_by.isoformat() if queue_by else None,
        "undated": sum(1 for t in tasks if t.due is None),
        "tasks": [
            {
                "id": r.task_id,
                "title": by_id[r.task_id].title,
                "course": by_id[r.task_id].course,
                "due": by_id[r.task_id].due.isoformat(),
                "p_late": r.p_late,
                "start_by": r.start_by.isoformat(),
                "behind": r.behind,
                "finish_p50": r.finish_p50.isoformat() if r.finish_p50 else None,
                "finish_p95": r.finish_p95.isoformat() if r.finish_p95 else None,
                "late_days": round(r.late_days, 1),
            }
            for r in risks
        ],
    }


def _stats(conn, now: datetime) -> dict:
    tasks, _, risks, crunch = _forecast(conn, now)
    summary = stats.build(conn, now, tasks, risks, crunch)
    return {**summary, "notes": stats.notes_minutes(conn), "lh": lh.minutes_by_day(conn)}


def _days_off(conn, body: dict, now: datetime) -> dict:
    first = _day(body, "from", now)
    last = _day(body, "to", now) if body.get("to") else first
    hours = body.get("hours") or 0
    try:
        hours = float(hours)
    except (TypeError, ValueError):
        raise ValueError("hours must be a number") from None
    return {"days": take_off(conn, first, last, hours, _text(body, "note"))}


def _accuracy(conn, now: datetime) -> dict:
    a = accuracy.measure(conn, now.date())
    return {"n": a.n, "expected": round(a.expected, 2), "slipped": a.slipped, "verdict": a.verdict, "says": accuracy.VERDICTS[a.verdict],
            "bins": [{"lo": lo, "hi": hi, "n": n, "said": said, "slipped": late} for lo, hi, n, said, late in a.bins],
            "guesses": a.guesses, "yours": a.yours, "pms": a.pms}


def _week(conn, query: dict, now: datetime) -> dict:
    back = query.get("back")
    if back is not None and not (back.isascii() and back.isdigit() and len(back) < 4):
        raise ValueError(f"back must be between 0 and {weekly.MAX_BACK}")
    return weekly.review(conn, now, _forecast(conn, now), None if back is None else int(back))


def _guide(conn) -> list[dict] | None:
    """The first steps and which are done; None once somebody knows their way around, or closed them."""
    finished = conn.execute("SELECT count(*) FROM tasks WHERE done_at IS NOT NULL AND dropped=0").fetchone()[0]
    if finished >= LEARNED or get_setting(conn, "guide", "") == "off" or get_setting(conn, "demo", "") == "on":
        return None

    def any_of(sql: str) -> bool:
        return conn.execute(f"SELECT EXISTS({sql})").fetchone()[0] == 1
    return [{"id": "due", "done": any_of("SELECT 1 FROM tasks WHERE due IS NOT NULL")},
            {"id": "timer", "done": any_of("SELECT 1 FROM sessions")},
            {"id": "finish", "done": finished > 0},
            {"id": "bring", "done": any_of("SELECT 1 FROM calendar_seen UNION ALL SELECT 1 FROM calendars UNION ALL SELECT 1 FROM items")}]


def _event(e: ics.Event, known: bool = False) -> dict:
    return {"uid": e.uid, "title": e.title, "first": e.first.isoformat(), "last": e.last.isoformat(),
            "all_day": e.all_day, "course": e.course, "known": known}


def _calendar_read(conn, body: dict, now: datetime) -> dict:
    known = ics.seen(conn)
    source = (_text(body, "source") or "").strip()
    text = ics.read(source)
    return {"events": [_event(e, e.uid in known) for e in ics.events(text, now.date()) if not ics.own(e.uid)],
            "name": ics.name(text), "address": "://" in source}


def _calendars(conn, now: datetime) -> dict:
    return {"feeds": feeds.feeds(conn), "waiting": [_event(e) for e in feeds.waiting(conn, now.date())]}


def _calendar_sync(conn, now: datetime) -> dict:
    said, wrong = feeds.sync(conn, now, force=True)
    return {"changed": len(said), "wrong": wrong}


def _export(conn, now: datetime) -> Raw:
    tasks, _, risks, _ = _forecast(conn, now)
    start = {r.task_id: r.start_by for r in risks}
    rows = [{"id": t.id, "title": t.title, "due": t.due, "start_by": start[t.id], "est": fmt_duration(t.est_min)} for t in tasks if t.id in start]
    return Raw("text/calendar; charset=utf-8", ics.write(rows, now).encode())


def _calendar_add(conn, body: dict, now: datetime) -> dict:
    """follow: the address to keep an eye on from now on; auto_est: and to add its new events by itself, with that estimate.
    rest: events shown but left out, which are not offered again."""
    chosen, follow, rest = body.get("events", []), (_text(body, "follow") or "").strip(), body.get("rest", [])
    if not isinstance(chosen, list) or len(chosen) > ics.MAX_EVENTS or not all(isinstance(e, dict) for e in chosen):
        raise ValueError("choose at least one event")
    if not isinstance(rest, list) or len(rest) > ics.MAX_EVENTS or not all(isinstance(uid, str) and len(uid) <= 400 for uid in rest):
        raise ValueError("rest must be a list of events")
    if not (chosen or follow or rest):
        raise ValueError("choose at least one event")
    auto = parse_duration(_text(body, "auto_est")) if _text(body, "auto_est") else None
    todo = []  # everything is checked before anything is added
    for e in chosen:
        uid, title = _text(e, "uid"), _title(e.get("title"))
        if e.get("as") == "task":
            todo.append((uid, title, parse_duration(_text(e, "est") or ""), _day(e, "last", now), _text(e, "course") or None))
        elif e.get("as") == "off":
            todo.append((uid, title, None, _day(e, "first", now), _day(e, "last", now)))
        else:
            raise ValueError("an event becomes a task or a day off")
    if follow:
        feeds.follow(conn, follow, now, auto)
    tasks = days = 0
    for uid, title, est, when, extra in todo:
        task_id = None
        if est is None:
            days += take_off(conn, max(when, now.date()), extra, note=title)
        else:
            task_id = add_task(conn, title, est, now=now, due=when, course=extra)
            tasks += 1
        if uid:
            ics.mark(conn, uid, now, task_id, when)
    feeds.settle(conn, rest, now)
    return {"tasks": tasks, "days": days, "following": bool(follow)}
