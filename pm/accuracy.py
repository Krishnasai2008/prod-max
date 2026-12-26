"""How good pm's forecasts turned out to be: each day's chance of being late is kept, and compared with what happened."""
import math
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from statistics import median

from pm.calibrate import for_kind, median_ratio, posteriors
from pm.tasks import finished_ratios

ENOUGH = 10  # deadlines before a verdict means anything
BINS = ((0, 20), (20, 50), (50, 80), (80, 100))
LAST = 60  # finished tasks looked back on
FIRST = 3  # tasks pm learns from before its corrections are judged


@dataclass
class Accuracy:
    n: int  # deadlines with a forecast and an outcome
    expected: float  # how many of them pm expected to slip
    slipped: int
    bins: list[tuple[int, int, int, float, float]]  # from %, to %, tasks, said on average, slipped
    verdict: str  # few, fits, hopeful (more slipped than it said) or gloomy
    guesses: int  # finished tasks with an estimate to judge
    yours: float | None  # how far off your estimates typically were: 0.5 is half as long again, or two thirds
    pms: float | None  # the same for pm's corrected ones


def record(conn, now: datetime, forecasts: list[tuple[int, date, float]]) -> None:
    """Keep today's (task, due, chance of being late), the first one of the day. A busy database only skips this look."""
    today = now.date()
    try:
        have = {r["task_id"] for r in conn.execute("SELECT task_id FROM forecasts WHERE day=?", (today.isoformat(),))}
        fresh = [(task_id, today.isoformat(), due.isoformat(), round(p, 4))
                 for task_id, due, p in forecasts if task_id not in have and due >= today]
        if fresh:
            conn.executemany("INSERT OR IGNORE INTO forecasts(task_id, day, due, p_late) VALUES(?,?,?,?)", fresh)
            conn.commit()
    except (sqlite3.OperationalError, sqlite3.IntegrityError):  # locked, or the task was taken back meanwhile
        conn.rollback()


def _outcomes(conn, today: date) -> list[tuple[float, bool]]:
    """For each deadline that is decided: the first chance pm gave it, and whether it slipped. A forecast for a due date
    that was changed later answered another question, so it is left out."""
    found = []
    for r in conn.execute("SELECT t.due, t.done_at, f.p_late FROM tasks t JOIN forecasts f ON f.task_id = t.id AND f.due = t.due"
                          " WHERE t.dropped = 0 AND f.day = (SELECT min(day) FROM forecasts WHERE task_id = t.id AND due = t.due)"):
        due = date.fromisoformat(r["due"])
        if r["done_at"]:
            found.append((r["p_late"], datetime.fromisoformat(r["done_at"]).date() > due))
        elif today > due:
            found.append((r["p_late"], True))
    return found


def _typical_error(ratios: list[float]) -> float:
    return median(max(r, 1 / r) for r in ratios) - 1


def _estimates(conn) -> tuple[int, float | None, float | None]:
    """Each finished task's length against your guess, and against what pm made of it from the tasks before it."""
    history = finished_ratios(conn)
    start = max(FIRST, len(history) - LAST)
    judged = [(ratio, ratio / median_ratio(for_kind(posteriors(history[:n]), kind)))
              for n, (kind, ratio) in enumerate(history) if n >= start]
    if not judged:
        return 0, None, None
    return len(judged), _typical_error([a for a, _ in judged]), _typical_error([b for _, b in judged])


def measure(conn, today: date) -> Accuracy:
    found = _outcomes(conn, today)
    expected = sum(p for p, _ in found)
    slipped = sum(late for _, late in found)
    bins = []
    for lo, hi in BINS:
        inside = [(p, late) for p, late in found if lo <= p * 100 < hi or (hi == 100 and p >= 1)]
        if inside:
            bins.append((lo, hi, len(inside), sum(p for p, _ in inside) / len(inside), sum(late for _, late in inside) / len(inside)))
    spread = math.sqrt(max(sum(p * (1 - p) for p, _ in found), 0.25))
    if len(found) < ENOUGH:
        verdict = "few"
    elif abs(slipped - expected) <= 2 * spread:
        verdict = "fits"
    else:
        verdict = "hopeful" if slipped > expected else "gloomy"
    return Accuracy(len(found), expected, slipped, bins, verdict, *_estimates(conn))


VERDICTS = {"few": f"Too few to judge yet: after {ENOUGH} deadlines pm says whether that fits.",
            "fits": "That fits: you can go by the chances it gives.",
            "hopeful": "More slipped than pm expected, so take its chances as too hopeful for now.",
            "gloomy": "Fewer slipped than pm expected, so take its chances as too gloomy for now."}
