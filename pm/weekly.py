"""The weekly look back and ahead: what got done, what slipped, what took longer, and whether the coming days fit."""
from datetime import date, datetime, timedelta

from pm.calibrate import for_kind, left_min
from pm.risk import day as risk_day
from pm.tasks import doubtful_tasks, finished_tasks, worked_min
from pm.week import cap_on, off_days

OVER = 1.25  # finished tasks that took this many times the guess are worth a look
MAX_BACK = 52


def usual_back(today: date) -> int:
    """From Friday on it is this week that is worth looking at; before that, the last one."""
    return 0 if today.weekday() >= 4 else 1


def _behind(conn, first: date, last: date, now: datetime) -> dict:
    finished = [t for t in finished_tasks(conn) if first <= t.done_at.date() <= last]
    doubtful = doubtful_tasks(conn)
    days = [first + timedelta(days=n) for n in range(7)]
    gone = [d for d in days if d <= now.date()]
    reviews = conn.execute("SELECT count(*) AS n, coalesce(sum(recalled), 0) AS good FROM reviews WHERE ts >= ? AND ts < ?",
                           (first.isoformat(), (last + timedelta(days=1)).isoformat())).fetchone()
    slipped = conn.execute(
        "SELECT id, title, due, done_at FROM tasks WHERE dropped=0 AND due BETWEEN ? AND ?"
        " AND ((done_at IS NULL AND due < ?) OR substr(done_at, 1, 10) > due) ORDER BY due, id",
        (first.isoformat(), last.isoformat(), now.date().isoformat())).fetchall()
    return {
        "days": [{"day": d.isoformat(), "min": worked_min(conn, d, now) if d in gone else 0, "off": cap_on(conn, d) == 0} for d in days],
        "worked_min": sum(worked_min(conn, d, now) for d in gone),
        "planned_min": sum(cap_on(conn, d) for d in gone),
        "finished": [{"id": t.id, "title": t.title, "est_min": t.est_min, "logged_min": t.logged_min,
                      "late": bool(t.due and t.done_at.date() > t.due)} for t in finished],
        "over": [{"id": t.id, "title": t.title, "ratio": round(t.logged_min / t.est_min, 2)}
                 for t in sorted(finished, key=lambda t: -t.logged_min / t.est_min)
                 if t.logged_min >= OVER * t.est_min and t.id not in doubtful][:3],
        "slipped": [{"id": r["id"], "title": r["title"], "due": r["due"], "done": r["done_at"][:10] if r["done_at"] else None}
                    for r in slipped],
        "reviews": reviews["n"], "recalled": reviews["good"],
    }


def _ahead(conn, now: datetime, last: date, tasks, post, risks) -> dict:
    """From today to the end of the coming week."""
    today = now.date()
    by_id = {r.task_id: r for r in risks}
    due = sorted((t for t in tasks if t.due and t.due <= last), key=lambda t: (t.due, t.id))
    need = sum(max(1, round(left_min(for_kind(post, t.kind), t.est_min, t.logged_min))) for t in due)
    room = risk_day(conn, now).left + sum(cap_on(conn, today + timedelta(days=n)) for n in range(1, (last - today).days + 1))
    return {
        "to": last.isoformat(), "need_min": need, "room_min": room,
        "due": [{"id": t.id, "title": t.title, "due": t.due.isoformat(), "p_late": round(by_id[t.id].p_late, 2),
                 "start_by": by_id[t.id].start_by.isoformat(), "behind": by_id[t.id].behind} for t in due if t.id in by_id],
        "off": [{"from": o["from"].isoformat(), "to": min(o["to"], last).isoformat(), "hours": o["hours"], "note": o["note"]}
                for o in off_days(conn, today) if o["from"] <= last],
    }


def review(conn, now: datetime, forecast: tuple, back: int | None = None) -> dict:
    """forecast: (tasks, posteriors, risks, overall risk). back: 0 is this week, 1 the last one; None picks."""
    today = now.date()
    if back is None:
        back = usual_back(today)
    if not 0 <= back <= MAX_BACK:
        raise ValueError(f"back must be between 0 and {MAX_BACK}")
    tasks, post, risks, _ = forecast
    first = today - timedelta(days=today.weekday() + 7 * back)
    last = first + timedelta(days=6)
    sunday = today + timedelta(days=6 - today.weekday())
    end = sunday + timedelta(days=7 if usual_back(today) == 0 else 0)  # late in the week, "ahead" is the next one too
    return {"back": back, "from": first.isoformat(), "to": last.isoformat(), **_behind(conn, first, last, now),
            "ahead": _ahead(conn, now, end, tasks, post, risks)}
