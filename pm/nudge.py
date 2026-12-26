"""Once-a-day start nudges for tasks that are due to begin."""
import json
from datetime import datetime

from pm import system
from pm.db import get_setting, set_setting
from pm.risk import TaskRisk
from pm.tasks import Task, running_session, worked_on
from pm.units import fmt_duration

TIMER_MIN = 240  # ask once about a timer that has run this long
TIMER = "nudged_timer"  # internal: the start of the last session asked about


def _window(conn) -> tuple[int, int] | None:
    value = get_setting(conn, "nudge_hours", "08-22")
    try:
        lo, hi = (int(part) for part in value.split("-"))
    except ValueError:
        return None
    return (lo, hi) if 0 <= lo < hi <= 24 else None


def awake(conn, now: datetime) -> bool:
    """Whether now is inside nudge_hours."""
    window = _window(conn)
    return window is not None and window[0] <= now.hour < window[1]


def due(conn, now: datetime, tasks: list[Task], risks: list[TaskRisk]) -> list[str]:
    if not awake(conn, now):
        return []
    today = now.date().isoformat()
    try:
        nudged = json.loads(get_setting(conn, "nudged", "{}"))
    except ValueError:
        nudged = {}
    by_id = {task.id: task for task in tasks}
    messages = []
    for risk in risks:
        task = by_id.get(risk.task_id)
        if task is None or risk.start_by > now.date():
            continue
        if nudged.get(str(task.id)) == today or worked_on(conn, task.id, now.date()):
            continue
        percent = round(risk.p_late * 100)
        if risk.behind:
            messages.append(f"behind on #{task.id} {task.title}: {percent}% late risk, due {task.due}")
        else:
            messages.append(f"start #{task.id} {task.title} today: {percent}% late risk, due {task.due}")
        nudged[str(task.id)] = today
    if messages:
        set_setting(conn, "nudged", json.dumps(nudged))
    return _forgotten(conn, now) + messages


def _forgotten(conn, now: datetime) -> list[str]:
    running = running_session(conn)
    if running is None:
        return []
    task_id, start = running
    ran = int((now - start).total_seconds() // 60)
    if ran < TIMER_MIN or get_setting(conn, TIMER, "") == start.isoformat():
        return []
    set_setting(conn, TIMER, start.isoformat())
    return [f"the timer on #{task_id} has run {fmt_duration(ran)}: still working on it?"]


def send(messages: list[str]) -> None:
    for message in messages:
        system.notify(message)
        print(f"nudge: {message}", flush=True)
