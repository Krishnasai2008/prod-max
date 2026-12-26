"""The forecast, days off, calendars and stats."""
import math
import random
import threading
from datetime import datetime, timedelta

from pm import ics, lh, stats
from pm.api.common import _day, _text, _title
from pm.calibrate import posteriors
from pm.db import DEFAULTS, get_setting
from pm.risk import day as risk_day, simulate
from pm.tasks import add_task, finished_ratios, open_tasks
from pm.units import parse_duration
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


def _calendar_read(conn, body: dict, now: datetime) -> dict:
    known = ics.seen(conn)
    found = ics.events(ics.read((_text(body, "source") or "").strip()), now.date())
    return {"events": [{"uid": e.uid, "title": e.title, "first": e.first.isoformat(), "last": e.last.isoformat(),
                        "all_day": e.all_day, "course": e.course, "known": e.uid in known} for e in found]}


def _calendar_add(conn, body: dict, now: datetime) -> dict:
    chosen = body.get("events")
    if not isinstance(chosen, list) or not 1 <= len(chosen) <= ics.MAX_EVENTS or not all(isinstance(e, dict) for e in chosen):
        raise ValueError("choose at least one event")
    todo = []  # everything is checked before anything is added
    for e in chosen:
        uid, title = _text(e, "uid"), _title(e.get("title"))
        if e.get("as") == "task":
            todo.append((uid, title, parse_duration(_text(e, "est") or ""), _day(e, "last", now), _text(e, "course") or None))
        elif e.get("as") == "off":
            todo.append((uid, title, None, _day(e, "first", now), _day(e, "last", now)))
        else:
            raise ValueError("an event becomes a task or a day off")
    tasks = days = 0
    for uid, title, est, when, extra in todo:
        if est is None:
            days += take_off(conn, max(when, now.date()), extra, note=title)
        else:
            add_task(conn, title, est, now=now, due=when, course=extra)
            tasks += 1
        if uid:
            ics.mark(conn, uid, now)
    return {"tasks": tasks, "days": days}
