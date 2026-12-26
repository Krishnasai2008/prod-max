import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from pm import repeat as rhythm
from pm.db import get_setting, set_setting

LONG_SESSION_MIN = 360  # a timer that ran longer was probably forgotten: ask, and don't learn from it until told
UNTIMED = timedelta(days=3)  # a finished task without time is asked about for so long
UNTIMED_SEEN = "untimed_seen"  # internal: when the last one was finished that nobody could say it of


@dataclass
class Task:
    id: int
    title: str
    course: str | None
    kind: str
    est_min: int
    due: date | None
    energy: str
    first_step: str | None
    done_at: datetime | None
    logged_min: int
    running: bool
    dropped: bool = False
    repeat: str | None = None


@dataclass
class Session:
    id: int
    task_id: int
    start: datetime
    minutes: int
    running: bool
    logged: bool  # pm log: no real clock time
    doubtful: bool  # ran suspiciously long, and nobody said it is right


def _ts(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _minutes(a: datetime, b: datetime) -> int:
    return max(0, int((b - a).total_seconds() // 60))  # a clock set back mid-session is no negative time


def _task(conn: sqlite3.Connection, row: sqlite3.Row, now: datetime) -> Task:
    logged, running = 0, False
    for s in conn.execute("SELECT start, end FROM sessions WHERE task_id=?", (row["id"],)):
        end = datetime.fromisoformat(s["end"]) if s["end"] else now
        running = running or s["end"] is None
        logged += _minutes(datetime.fromisoformat(s["start"]), end)
    return Task(
        row["id"], row["title"], row["course"], row["kind"], row["est_min"],
        date.fromisoformat(row["due"]) if row["due"] else None, row["energy"], row["first_step"],
        datetime.fromisoformat(row["done_at"]) if row["done_at"] else None, logged, running,
        bool(row["dropped"]), row["repeat"],
    )


def add_task(conn, title: str, est_min: int, *, now: datetime, course: str | None = None,
             kind: str = "task", due: date | None = None, energy: str = "deep",
             first_step: str | None = None, repeat: str | None = None) -> int:
    if energy not in ("deep", "shallow"):
        raise ValueError("energy must be deep or shallow")
    title = title.strip()
    if not title:
        raise ValueError("title can't be empty")
    repeat = rhythm.check(repeat, due)
    cur = conn.execute(
        "INSERT INTO tasks(title, course, kind, est_min, due, energy, first_step, repeat, created)"
        " VALUES(?,?,?,?,?,?,?,?,?)",
        (title, course, kind, est_min, due.isoformat() if due else None, energy, first_step, repeat, _ts(now)),
    )
    conn.commit()
    return cur.lastrowid


def edit_task(conn, task_id: int, now: datetime, *, title: str | None = None,
              course: str | None = None, kind: str | None = None, due: date | None = None,
              energy: str | None = None, first_step: str | None = None, est_min: int | None = None,
              repeat: str | None = None, clear: tuple[str, ...] = ()) -> Task:
    task = get_task(conn, task_id, now)
    if task.done_at or task.dropped:
        raise ValueError(f"#{task_id} is already done")
    updates: dict[str, object] = {}
    if title is not None:
        title = title.strip()
        if not title:
            raise ValueError("title can't be empty")
        updates["title"] = title
    if energy is not None and energy not in ("deep", "shallow"):
        raise ValueError("energy must be deep or shallow")
    if est_min is not None and est_min <= 0:
        raise ValueError("estimate must be positive")
    if kind is not None and not kind.strip():
        raise ValueError("kind can't be empty")
    if est_min is not None and est_min != task.est_min:
        if task.logged_min > 0:
            raise ValueError("the estimate is locked once time is logged; pm learns from it")
        updates["est_min"] = est_min
    if course is not None:
        updates["course"] = course
    if kind is not None:
        updates["kind"] = kind
    if due is not None:
        updates["due"] = due.isoformat()
    if energy is not None:
        updates["energy"] = energy
    if first_step is not None:
        updates["first_step"] = first_step
    for name in clear:
        if name not in ("due", "course", "first_step", "repeat"):
            raise ValueError(f"can't clear '{name}'")
        updates[name] = None
    if repeat is not None:
        updates["repeat"] = repeat
    if "due" in updates or "repeat" in updates:
        after = updates["due"] if "due" in updates else task.due
        rhythm.check(updates["repeat"] if "repeat" in updates else task.repeat, after)
    if not updates:
        raise ValueError("nothing to change")
    conn.execute(f"UPDATE tasks SET {', '.join(f'{name}=?' for name in updates)} WHERE id=?",
                 (*updates.values(), task_id))
    conn.commit()
    return get_task(conn, task_id, now)


def get_task(conn, task_id: int, now: datetime) -> Task:
    row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    if row is None:
        raise LookupError(f"no task #{task_id}")
    return _task(conn, row, now)


def _energy(energy) -> int:
    if isinstance(energy, bool) or not isinstance(energy, int) or not 1 <= energy <= 5:
        raise ValueError("energy must be 1-5")
    return energy


def stop(conn, now: datetime, note: str | None = None, minutes: int | None = None,
         energy: int | None = None) -> tuple[Task, int] | None:
    if energy is not None:
        _energy(energy)
    s = conn.execute("SELECT id, task_id, start FROM sessions WHERE end IS NULL").fetchone()
    if s is None:
        return None
    begun = datetime.fromisoformat(s["start"])
    if minutes is not None and minutes > _minutes(begun, now):
        raise ValueError(f"only {_minutes(begun, now)}m have passed since you started")
    end = begun + timedelta(minutes=minutes) if minutes is not None else now
    conn.execute("UPDATE sessions SET end=?, note=coalesce(?, note), energy=coalesce(?, energy), checked=? WHERE id=?",
                 (_ts(end), note, energy, minutes is not None, s["id"]))
    conn.commit()
    return get_task(conn, s["task_id"], now), _minutes(begun, end)


RATE_WINDOW_MIN = 30


def _last_ended(conn):
    return conn.execute("SELECT id, end, energy FROM sessions WHERE end IS NOT NULL"
                        " ORDER BY end DESC, id DESC LIMIT 1").fetchone()


def unrated(conn, now: datetime) -> bool:
    """The session that ended last has no energy yet and ended at most 30 minutes ago."""
    row = _last_ended(conn)
    if row is None or row["energy"] is not None:
        return False
    return now - datetime.fromisoformat(row["end"]) <= timedelta(minutes=RATE_WINDOW_MIN)


def rate_session(conn, energy: int, now: datetime) -> None:
    _energy(energy)
    if not unrated(conn, now):
        raise ValueError("nothing to rate")
    conn.execute("UPDATE sessions SET energy=? WHERE id=?", (energy, _last_ended(conn)["id"]))
    conn.commit()


def start(conn, task_id: int, now: datetime) -> Task:
    try:
        conn.execute("BEGIN IMMEDIATE")  # the check is inside: another pm can't finish the task in between
        task = get_task(conn, task_id, now)
        if task.done_at or task.dropped:
            raise ValueError(f"#{task_id} is already done")
        conn.execute("UPDATE sessions SET end=? WHERE end IS NULL", (_ts(now),))
        conn.execute("INSERT INTO sessions(task_id, start) VALUES(?, ?)", (task_id, _ts(now)))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return get_task(conn, task_id, now)


def _session(row, now: datetime) -> Session:
    end = datetime.fromisoformat(row["end"]) if row["end"] else now
    start = datetime.fromisoformat(row["start"])
    minutes = _minutes(start, end)
    return Session(row["id"], row["task_id"], start, minutes, row["end"] is None, bool(row["logged"]),
                   minutes > LONG_SESSION_MIN and not row["logged"] and not row["checked"])


def sessions(conn, task_id: int, now: datetime) -> list[Session]:
    """Every stretch of time on a task, the oldest first."""
    get_task(conn, task_id, now)
    return [_session(r, now) for r in conn.execute("SELECT * FROM sessions WHERE task_id=? ORDER BY start, id", (task_id,))]


def last_session(conn, task_id: int, now: datetime) -> Session | None:
    row = conn.execute("SELECT * FROM sessions WHERE task_id=? ORDER BY start DESC, id DESC LIMIT 1", (task_id,)).fetchone()
    return _session(row, now) if row else None


def _stopped_session(conn, session_id: int):
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if row is None:
        raise LookupError(f"no session {session_id}")
    if row["end"] is None:
        raise ValueError("that timer is still running: stop it first")
    return row


def set_session(conn, session_id: int, minutes: int) -> int:
    """Say how long a session really was. Returns its task."""
    row = _stopped_session(conn, session_id)
    if minutes < 1:
        raise ValueError("a session is at least a minute: remove it instead")
    end = datetime.fromisoformat(row["start"]) + timedelta(minutes=minutes)
    conn.execute("UPDATE sessions SET end=?, checked=1 WHERE id=?", (_ts(end), session_id))
    conn.commit()
    return row["task_id"]


def drop_session(conn, session_id: int) -> int:
    row = _stopped_session(conn, session_id)
    conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))
    conn.commit()
    return row["task_id"]


def log_time(conn, task_id: int, minutes: int, now: datetime) -> None:
    task = get_task(conn, task_id, now)
    if task.done_at or task.dropped:
        raise ValueError(f"#{task_id} is already done")
    conn.execute("INSERT INTO sessions(task_id, start, end, logged) VALUES(?,?,?,1)",
                 (task_id, _ts(now - timedelta(minutes=minutes)), _ts(now)))
    conn.commit()


def done(conn, task_id: int, now: datetime) -> Task:
    task = get_task(conn, task_id, now)
    if task.done_at or task.dropped:
        raise ValueError(f"#{task_id} is already done")
    conn.execute("UPDATE sessions SET end=? WHERE task_id=? AND end IS NULL", (_ts(now), task_id))
    conn.execute("UPDATE tasks SET done_at=? WHERE id=?", (_ts(now), task_id))
    conn.commit()
    if task.repeat and task.due:
        _add_next(conn, task, now)
    return get_task(conn, task_id, now)


def took(conn, task_id: int, minutes: int, now: datetime) -> Task:
    """How long a finished task took, roughly, when nothing was logged on it: that is what pm learns from."""
    task = get_task(conn, task_id, now)
    if not task.done_at or task.dropped:
        raise ValueError(f"#{task_id} isn't finished")
    if task.logged_min:
        raise ValueError(f"#{task_id} has time on it already: pm time {task_id} corrects it")
    conn.execute("INSERT INTO sessions(task_id, start, end, logged) VALUES(?,?,?,1)",
                 (task_id, _ts(task.done_at - timedelta(minutes=minutes)), _ts(task.done_at)))
    conn.commit()
    return get_task(conn, task_id, now)


def untimed(conn, now: datetime) -> Task | None:
    """The task finished in the last days that nothing was logged on, if there is one and nobody said they don't know."""
    since = max(_ts(now - UNTIMED), get_setting(conn, UNTIMED_SEEN, ""))
    for row in conn.execute("SELECT * FROM tasks WHERE done_at > ? AND dropped=0 ORDER BY done_at, id", (since,)):
        if not (task := _task(conn, row, now)).logged_min:
            return task
    return None


def forget_untimed(conn, task_id: int, now: datetime) -> None:
    """Don't ask about this one, or those before it, again."""
    if done_at := get_task(conn, task_id, now).done_at:
        set_setting(conn, UNTIMED_SEEN, max(_ts(done_at), get_setting(conn, UNTIMED_SEEN, "")))


def _add_next(conn, task: Task, now: datetime) -> None:
    next_id = add_task(conn, task.title, task.est_min, now=now, course=task.course, kind=task.kind, energy=task.energy,
                       due=rhythm.next_due(task.due, task.repeat, now.date()), first_step=task.first_step, repeat=task.repeat)
    conn.execute("INSERT INTO task_links(task_id, target) SELECT ?, target FROM task_links WHERE task_id=? ORDER BY id", (next_id, task.id))
    conn.execute("UPDATE tasks SET next_id=? WHERE id=?", (next_id, task.id))
    conn.commit()


def next_of(conn, task_id: int, now: datetime) -> Task | None:
    """The task that finishing this one added, if it is still open."""
    row = conn.execute("SELECT n.* FROM tasks t JOIN tasks n ON n.id = t.next_id WHERE t.id=? AND n.done_at IS NULL", (task_id,)).fetchone()
    return _task(conn, row, now) if row else None


def drop_task(conn, task_id: int, now: datetime) -> Task:
    task = get_task(conn, task_id, now)
    if task.done_at or task.dropped:
        raise ValueError(f"#{task_id} is already done")
    if running_task_id(conn) == task_id:
        stop(conn, now)
    conn.execute("UPDATE tasks SET done_at=?, dropped=1 WHERE id=?", (_ts(now), task_id))
    conn.commit()
    return get_task(conn, task_id, now)


def reopen(conn, task_id: int, now: datetime) -> Task:
    """Undo done or drop. The logged time was never touched, so nothing else needs restoring."""
    task = get_task(conn, task_id, now)
    if not (task.done_at or task.dropped):
        raise ValueError(f"#{task_id} is still open")
    after = next_of(conn, task_id, now)
    if after and not after.logged_min and not after.running and conn.execute("SELECT 1 FROM sessions WHERE task_id=?", (after.id,)).fetchone() is None:
        conn.execute("DELETE FROM task_links WHERE task_id=?", (after.id,))  # finishing it added this one: take it back
        conn.execute("DELETE FROM tasks WHERE id=?", (after.id,))
    conn.execute("UPDATE tasks SET done_at=NULL, dropped=0, next_id=NULL WHERE id=?", (task_id,))
    conn.commit()
    return get_task(conn, task_id, now)


def closed_tasks(conn, limit: int = 20) -> list[Task]:
    """Finished and dropped tasks, the latest first."""
    rows = conn.execute("SELECT * FROM tasks WHERE done_at IS NOT NULL ORDER BY done_at DESC, id DESC LIMIT ?",
                        (limit,)).fetchall()
    return [_task(conn, r, datetime.min) for r in rows]


def open_tasks(conn, now: datetime) -> list[Task]:
    rows = conn.execute("SELECT * FROM tasks WHERE done_at IS NULL ORDER BY id").fetchall()
    return [_task(conn, r, now) for r in rows]


def running_task_id(conn) -> int | None:
    row = conn.execute("SELECT task_id FROM sessions WHERE end IS NULL").fetchone()
    return row["task_id"] if row else None


def running_session(conn) -> tuple[int, datetime] | None:
    row = conn.execute("SELECT task_id, start FROM sessions WHERE end IS NULL").fetchone()
    return (row["task_id"], datetime.fromisoformat(row["start"])) if row else None


def finished_tasks(conn) -> list[Task]:
    rows = conn.execute("SELECT * FROM tasks WHERE done_at IS NOT NULL AND dropped=0"
                        " ORDER BY done_at, id").fetchall()
    return [_task(conn, r, datetime.min) for r in rows]  # done tasks have no running session, so no clock is needed


def doubtful_tasks(conn) -> set[int]:
    """Tasks with a stopped timer that ran too long to be true, and that nobody confirmed."""
    return {r["task_id"] for r in conn.execute("SELECT task_id, start, end FROM sessions"
                                               " WHERE end IS NOT NULL AND logged=0 AND checked=0")
            if _minutes(datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["end"])) > LONG_SESSION_MIN}


def finished_ratios(conn) -> list[tuple[str, float]]:
    """(kind, actual / estimate) to learn from; a task with a timer that was probably forgotten waits until it is checked."""
    doubtful = doubtful_tasks(conn)
    return [(t.kind, t.logged_min / t.est_min) for t in finished_tasks(conn) if t.logged_min > 0 and t.id not in doubtful]


def last_note(conn, task_id: int) -> str | None:
    row = conn.execute("SELECT note FROM sessions WHERE task_id=? AND note IS NOT NULL"
                       " ORDER BY start DESC, id DESC LIMIT 1", (task_id,)).fetchone()
    return row["note"] if row else None


def worked_min(conn, day: date, now: datetime) -> int:
    start = f"{day.isoformat()}T00:00:00"
    end = f"{(day + timedelta(days=1)).isoformat()}T00:00:00"
    total = 0
    for s in conn.execute("SELECT start, end FROM sessions WHERE start >= ? AND start < ?",
                          (start, end)):
        begun = datetime.fromisoformat(s["start"])
        finished = datetime.fromisoformat(s["end"]) if s["end"] else now
        total += _minutes(begun, finished)
    return total


def worked_on(conn, task_id: int, day: date) -> bool:
    start = f"{day.isoformat()}T00:00:00"
    end = f"{(day + timedelta(days=1)).isoformat()}T00:00:00"
    row = conn.execute(
        "SELECT 1 FROM sessions WHERE task_id=? AND start < ?"
        " AND (end IS NULL OR end > ?) LIMIT 1", (task_id, end, start)).fetchone()
    return row is not None
