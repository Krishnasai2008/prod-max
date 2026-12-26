"""Tasks and the timer."""
from datetime import datetime
from pathlib import Path

from pm import system
from pm.api.common import _int, _text, _title
from pm.links import open_links
from pm.tasks import (
    LONG_SESSION_MIN, add_task, done, doubtful_tasks, edit_task, finished_tasks, forget_untimed, get_task, last_session, log_time, next_of,
    sessions, set_session, start, stop, took, untimed,
)
from pm.units import parse_due, parse_duration


def _add(conn, body: dict, now: datetime) -> int:
    title = _title(body.get("title"))
    est = _text(body, "est")
    due = _text(body, "due")
    course = _text(body, "course")
    kind = _text(body, "kind")
    energy = _text(body, "energy")
    first = _text(body, "first")
    repeat = _text(body, "repeat")
    if est is None:
        raise ValueError("give an estimate, like 90m or 2h")
    if kind is not None and not kind.strip():
        raise ValueError("kind can't be empty")
    return add_task(conn, title, parse_duration(est), now=now, course=course,
                    kind=kind.strip() if kind is not None else "task",
                    due=parse_due(due, now.date()) if due else None,
                    energy=energy if energy is not None else "deep",
                    first_step=first, repeat=repeat)


def _edit(conn, task_id: int, body: dict, now: datetime) -> None:
    values: dict[str, object] = {}
    clear = []
    title = body.get("title")
    est = _text(body, "est")
    due = _text(body, "due")
    course = _text(body, "course")
    kind = _text(body, "kind")
    energy = _text(body, "energy")
    first = _text(body, "first")
    if title is not None:
        values["title"] = _title(title)
    if est is not None:
        values["est_min"] = parse_duration(est)
    if due is not None:
        if due == "":
            clear.append("due")
        else:
            values["due"] = parse_due(due, now.date())
    if course is not None:
        if course == "":
            clear.append("course")
        else:
            values["course"] = course
    if kind is not None:
        if not kind.strip():
            raise ValueError("kind can't be empty")
        values["kind"] = kind
    if energy is not None:
        values["energy"] = energy
    repeat = _text(body, "repeat")
    if repeat == "":
        clear.append("repeat")
    elif repeat is not None:
        values["repeat"] = repeat
    if first is not None:
        if first == "":
            clear.append("first_step")
        else:
            values["first_step"] = first
    edit_task(conn, task_id, now, clear=tuple(clear), **values)


def _log(conn, task_id: int, body: dict, now: datetime) -> None:
    duration = _text(body, "duration")
    if duration is None:
        raise ValueError("give a duration, like 30m or 2h")
    log_time(conn, task_id, parse_duration(duration), now)


def _stop(conn, body: dict, now: datetime) -> dict:
    note = _text(body, "note")
    override = _text(body, "as")
    minutes = parse_duration(override) if override is not None else None
    energy = _int(body, "energy", 1, 5) if body.get("energy") is not None else None
    result = stop(conn, now, note=note, minutes=minutes, energy=energy)
    if result is None:
        raise ValueError("nothing running")
    task, mins = result
    return {"task_id": task.id, "minutes": mins,
            "long": mins > LONG_SESSION_MIN and "as" not in body}


def _took(conn, task_id: int, body: dict, now: datetime) -> dict:
    """How long a finished task took; without "took" the person doesn't know, and isn't asked again."""
    if said := _text(body, "took"):
        took(conn, task_id, parse_duration(said), now)
    else:
        forget_untimed(conn, task_id, now)
    return {}


def _untimed(conn, now: datetime) -> dict | None:
    task = untimed(conn, now)
    return {"id": task.id, "title": task.title, "est_min": task.est_min} if task else None


def _done(conn, task_id: int, now: datetime) -> dict:
    done(conn, task_id, now)
    last = last_session(conn, task_id, now)
    after = next_of(conn, task_id, now)
    return {"minutes": last.minutes if last else 0, "long": bool(last and last.doubtful),
            "next": after.due.isoformat() if after and after.due else None}


def _time(conn, task_id: int, now: datetime) -> dict:
    task = get_task(conn, task_id, now)
    return {"id": task.id, "title": task.title, "est_min": task.est_min, "logged_min": task.logged_min,
            "sessions": [{"id": s.id, "start": s.start.isoformat(timespec="seconds"), "minutes": s.minutes,
                          "running": s.running, "logged": s.logged, "doubtful": s.doubtful}
                         for s in sessions(conn, task_id, now)]}


def _time_set(conn, session_id: int, body: dict) -> dict:
    duration = _text(body, "duration")
    if duration is None:
        raise ValueError("give a duration, like 30m or 2h")
    return {"task_id": set_session(conn, session_id, parse_duration(duration))}


def _finished(conn) -> dict:
    doubtful = doubtful_tasks(conn)
    return {"tasks": [
        {
            "id": t.id,
            "title": t.title,
            "kind": t.kind,
            "est_min": t.est_min,
            "logged_min": t.logged_min,
            "ratio": round(t.logged_min / t.est_min, 2) if t.logged_min else None,
            "due": t.due.isoformat() if t.due else None,
            "done": t.done_at.isoformat(timespec="seconds") if t.done_at else None,
            "late": t.done_at.date() > t.due if t.due and t.done_at else None,
            "doubtful": t.id in doubtful,
        }
        for t in reversed(finished_tasks(conn)[-10:])
    ]}


def _link_json(link) -> dict:
    short = link.target if link.kind == "url" else system.short(Path(link.target))
    return {"id": link.id, "target": link.target, "short": short, "kind": link.kind}


def _start(conn, task_id: int, body: dict, now: datetime) -> dict:
    start(conn, task_id, now)
    if body.get("open") is not True:
        return {}
    opened, skipped = open_links(conn, task_id)  # after the start: a failing opener never undoes it
    return {"opened": opened, "skipped": skipped}
