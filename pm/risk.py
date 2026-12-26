"""Monte Carlo deadline risk: sample each open task's true length, work the queue earliest deadline first.

Three things keep it honest. How slow you are is drawn once per simulated future and kind, so a slow week is slow for
every task in it. Today only holds the hours that are really left. A task that has overrun is sampled from the lengths
that are still possible, and its overrun makes slow futures likelier for the other tasks of its kind.
"""
import math
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from pm.calibrate import CLAMP, FLOOR, Posterior, draw, for_kind, posteriors, ratio_beyond, survival
from pm.db import get_setting
from pm.study import due_count, new_cap, reviewed_on
from pm.tasks import Task, finished_ratios, open_tasks, worked_min

ON_TIME = 0.95
BEHIND = 0.5  # more likely late than not; a smaller chance only says "start now"
LEARNED = 3  # finished tasks before the forecast says more about you than about people in general
REVIEW_MIN = 1  # minutes set aside per review, due or already done today
REVIEW_SHARE = 0.25  # reviews never take more than this share of a day


@dataclass
class TaskRisk:
    task_id: int
    p_late: float
    start_by: date
    behind: bool
    finish_p50: date | None = None
    finish_p95: date | None = None
    late_days: float = 0.0


@dataclass(frozen=True)
class Day:
    """Today's focus time: the whole day's, what is worked, what reviews take, and what is left for tasks."""
    cap: int
    worked: int
    reviews: int
    left: int


def _days(work_min: float, cap_min: int, first_min: int) -> int:
    """How many days from today the work takes, when today has first_min of the usual cap_min left."""
    work = max(1, round(work_min))  # whole minutes, so float noise can't spill into a new day
    return 1 if work <= first_min else 1 + math.ceil((work - first_min) / cap_min)


def _finish(today: date, work_min: float, cap_min: int, first_min: int) -> date:
    return today + timedelta(days=_days(work_min, cap_min, first_min) - 1)


def _futures(dated: list[Task], post: dict[str, Posterior], n: int, rng: random.Random) -> list[list[tuple[float, float]]]:
    """For each task, the (mu, sigma) of every simulated future; tasks sharing a posterior share the list."""
    groups: dict[int, tuple[Posterior, list[Task]]] = {}
    for t in dated:
        p = for_kind(post, t.kind)
        groups.setdefault(id(p), (p, []))[1].append(t)
    futures = {}
    for key, (p, members) in groups.items():
        draws = [draw(p, rng) for _ in range(n)]
        logged = [t.logged_min / t.est_min for t in members if t.logged_min > 0]
        if logged:  # keep each future in proportion to how well it explains tasks still being open
            weights = [math.prod(survival(r, mu, sigma) for r in logged) for mu, sigma in draws]
            if sum(weights) > 0:
                draws = rng.choices(draws, weights, k=n)
        futures[key] = draws
    return [futures[id(for_kind(post, t.kind))] for t in dated]


def simulate(tasks: list[Task], post: dict[str, Posterior], cap_min: int, today: date,
             n: int = 10_000, rng: random.Random | None = None,
             today_min: int | None = None) -> tuple[list[TaskRisk], float]:
    """today_min is what is left of today; None means the whole day."""
    rng = rng or random.Random(0)  # the same forecast twice says the same thing
    first = cap_min if today_min is None else today_min
    dated = sorted((t for t in tasks if t.due), key=lambda t: (t.due, t.id))
    if not dated:
        return [], 0.0
    cums = [[] for _ in dated]
    late = [0] * len(dated)
    late_days = [0] * len(dated)
    any_late = 0
    room = [(t.due - today).days + 1 for t in dated]  # days from today up to and including the due date
    futures = _futures(dated, post, n, rng)
    for i in range(n):
        total, run_late = 0.0, False
        for j, t in enumerate(dated):
            mu, sigma = futures[j][i]
            if t.logged_min > 0:
                r = ratio_beyond(t.logged_min / t.est_min, mu, sigma, rng.random())
            else:
                r = min(max(math.exp(min(rng.gauss(mu, sigma), 50.0)), CLAMP[0]), CLAMP[1])
            total += max(t.est_min * r - t.logged_min, FLOOR * t.est_min)
            cums[j].append(total)
            over = _days(total, cap_min, first) - room[j]
            if over > 0:
                late[j] += 1
                late_days[j] += over
                run_late = True
        any_late += run_late
    risks = []
    for j, t in enumerate(dated):
        column = sorted(cums[j])
        w = column[min(n - 1, int(ON_TIME * n))]
        start_by = max(today, t.due - timedelta(days=_days(w, cap_min, cap_min) - 1))
        finish = _finish(today, w, cap_min, first)
        risks.append(TaskRisk(t.id, late[j] / n, start_by, late[j] / n >= BEHIND,
                              finish_p50=_finish(today, column[n // 2], cap_min, first),
                              finish_p95=finish,
                              late_days=late_days[j] / late[j] if late[j] else 0.0))
    return risks, any_late / n


def cap_min(conn) -> int:
    return round(float(get_setting(conn, "hours_per_day", "4")) * 60)


def day(conn, now: datetime, cap: int | None = None) -> Day:
    cap = cap_min(conn) if cap is None else cap
    worked = worked_min(conn, now.date(), now)
    reviews = REVIEW_MIN * (due_count(conn, now, new_cap(conn)) + reviewed_on(conn, now.date()))
    reviews = min(reviews, int(REVIEW_SHARE * cap))
    midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
    to_midnight = int((midnight - now).total_seconds() // 60)
    return Day(cap, worked, reviews, max(0, min(cap - worked - reviews, to_midnight)))


def forecast(conn, now, rng=None):
    tasks = open_tasks(conn, now)
    post = posteriors(finished_ratios(conn))
    today = day(conn, now)
    risks, crunch = simulate(tasks, post, today.cap, now.date(), rng=rng, today_min=today.left)
    return tasks, post, risks, crunch
