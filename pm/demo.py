"""Somebody else's term, to look around in: a separate database in a temporary folder, thrown away afterwards."""
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from pm import accuracy, client
from pm.cards import add_cards
from pm.db import connect, set_setting
from pm.study import add_topic, record_review
from pm.system import background
from pm.tasks import add_task
from pm.week import take_off

IDLE = 900  # seconds without a request before the examples close themselves
_DONE = (  # days ago, title, course, kind, estimate, how long it took, days late, the chance pm gave it
    (40, "Problem set 1", "Maths", "pset", 120, 170, 0, 0.12), (37, "Lab report: pendulum", "Physics", "report", 180, 300, 1, 0.41),
    (33, "Problem set 2", "Maths", "pset", 120, 150, 0, 0.08), (30, "Reading: chapter 1-3", "History", "reading", 90, 95, 0, 0.03),
    (26, "Problem set 3", "Maths", "pset", 120, 185, 0, 0.15), (23, "Essay outline", "History", "essay", 60, 110, 0, 0.10),
    (19, "Lab report: circuits", "Physics", "report", 180, 270, 0, 0.35), (16, "Problem set 4", "Maths", "pset", 150, 210, 0, 0.18),
    (12, "Reading: chapter 4-6", "History", "reading", 90, 80, 0, 0.04), (9, "Problem set 5", "Maths", "pset", 150, 240, 1, 0.52),
    (5, "Lab report: optics", "Physics", "report", 200, 280, 0, 0.30), (2, "Problem set 6", "Maths", "pset", 120, 160, 0, 0.14))
_OPEN = (  # title, course, kind, estimate, due in days, worked, first step, repeat
    ("Problem set 7", "Maths", "pset", 150, 3, 40, "Read question 2 again", "weekly"),
    ("Essay: causes of the war", "History", "essay", 840, 7, 60, "Turn the outline into headings", None),
    ("Lab report: heat", "Physics", "report", 200, 5, 0, "Copy the measurements into a table", None),
    ("Presentation slides", "History", "essay", 180, 12, 0, "Pick the three sources", None),
    ("Sort out the housing form", None, "admin", 30, 9, 0, None, None))
_CARDS = {
    ("Integrals", "Maths", 11): [("What is the integral of 1/x?", "ln|x| + C"), ("When do you use integration by parts?", "For a product where one factor gets simpler when you differentiate it"),
                                 ("What does the fundamental theorem of calculus say?", "Differentiating an integral up to x gives the function back"), ("Integral of cos x?", "sin x + C")],
    ("Thermodynamics", "Physics", 15): [("What is the first law?", "The change in internal energy is the heat added minus the work done by the system"), ("What does entropy measure?", "How many arrangements of the parts look the same from outside"),
                                        ("What is an adiabatic process?", "One in which no heat goes in or out")],
}


def fill(conn, now: datetime) -> None:
    """The term as it looks at `now`. Cards go next to the database PM_DB names."""
    rng = random.Random(7)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def work(task_id: int, days_ago: int, minutes: int, hour: int) -> datetime:
        start = today - timedelta(days=days_ago) + timedelta(hours=hour)
        end = start + timedelta(minutes=minutes)
        conn.execute("INSERT INTO sessions(task_id, start, end, energy) VALUES(?,?,?,?)",
                     (task_id, start.isoformat(), end.isoformat(), rng.choice((4, 5, 4) if hour < 12 else (2, 3, 3))))
        return end
    for ago, title, course, kind, est, took, late, chance in _DONE:
        due = (today - timedelta(days=ago - 1 + 2 * late)).date()
        begun = today - timedelta(days=ago + 6)
        task_id = add_task(conn, title, est, now=begun, course=course, kind=kind, due=due)
        half = took // 2
        work(task_id, ago + 2, half, 9)
        end = work(task_id, ago, took - half, rng.choice((9, 10, 14)))
        conn.execute("UPDATE tasks SET done_at=? WHERE id=?", (end.isoformat(), task_id))
        accuracy.record(conn, begun, [(task_id, due, chance)])
    for title, course, kind, est, days, worked, step, repeat in _OPEN:
        task_id = add_task(conn, title, est, now=now - timedelta(days=4), course=course, kind=kind, due=(today + timedelta(days=days)).date(),
                           first_step=step, repeat=repeat, energy="shallow" if kind == "admin" else "deep")
        if worked:
            work(task_id, 1, worked, 9)
    for (name, course, exam), cards in _CARDS.items():
        topic = add_topic(conn, name, course=course, exam_date=(today + timedelta(days=exam)).date())
        add_cards(conn, topic, cards, now - timedelta(days=10))
    for item in conn.execute("SELECT id FROM items ORDER BY id").fetchall()[:5]:
        for ago in (9, 6):
            record_review(conn, item["id"], rng.choice((3, 3, 4, 1)), rng.choice((0.6, 0.8, 0.9)), now - timedelta(days=ago, minutes=rng.randrange(90)))
    sunday = today + timedelta(days=6 - today.weekday())
    take_off(conn, sunday.date(), note="nothing on Sundays")
    set_setting(conn, "demo", "on")
    conn.commit()


@contextmanager
def folder(where: str | None, now: datetime):
    """A new example database in PM_DB, gone afterwards."""
    base = Path(where) if where else Path(tempfile.mkdtemp(prefix="pm-demo-"))
    before = os.environ.get("PM_DB")
    os.environ["PM_DB"] = str(base / "pm.db")
    try:
        conn = connect(base / "pm.db")
        try:
            fill(conn, now)
        finally:
            conn.close()
        yield base / "pm.db"
    finally:
        os.environ.pop("PM_DB") if before is None else os.environ.update(PM_DB=before)
        shutil.rmtree(base, ignore_errors=True)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


_running: tuple[subprocess.Popen, str, Path] | None = None


def launch() -> str:
    """Start the examples as a program of their own, so nothing in them can touch the real database. Returns a link in."""
    global _running
    if _running and _running[0].poll() is None and client.ping(_running[1]):
        return client.link(_running[1], _running[2])
    where = Path(tempfile.mkdtemp(prefix="pm-demo-"))
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    started = background([sys.executable, "-I", "-m", "pm", "demo", "--no-open", "--port", str(port), "--folder", str(where)])
    if not client.wait(url):
        started.kill()
        shutil.rmtree(where, ignore_errors=True)
        raise ValueError("the examples didn't start: try pm demo in a terminal")
    _running = (started, url, where / "pm.db")
    return client.link(url, where / "pm.db")
