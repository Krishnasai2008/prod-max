"""The day's plan, the forecast, days off and calendars."""
from datetime import date, datetime

from pm import ics
from pm.calibrate import PRIOR, median_ratio, posteriors
from pm.cli.common import _plural, _span
from pm.db import DEFAULTS, get_setting
from pm.energy import by_hour, suggest as suggest_peak
from pm.risk import LEARNED, day as risk_day, forecast
from pm.study import topics
from pm.tasks import add_task, finished_ratios
from pm.today import plan_day
from pm.units import fmt_duration as d
from pm.week import back_on, off_days, take_off


def _off_cmd(args, conn, now: datetime) -> int | None:
    if args.day is None:
        found = off_days(conn, now.date())
        if not found:
            print("no days off ahead (pm off 2026-12-24 2026-12-26, or pm off fri --hours 2)")
        for day in found:
            print(_span(day["from"], day["to"]) + (f"  {day['hours']:g}h" if day["hours"] else "  off")
                  + (f"  {day['note']}" if day["note"] else ""))
    elif args.rm:
        gone = back_on(conn, args.day, args.to)
        print(f"{gone} {_plural(gone, 'day')} back to normal")
    else:
        take_off(conn, args.day, args.to, args.hours, args.note)
        print(_span(args.day, args.to or args.day) + (f": {args.hours:g}h" if args.hours else ": off"))


def _calendar_cmd(args, conn, now: datetime) -> int | None:
    found = ics.events(ics.read(args.source), now.date())
    for n in [*args.tasks, *args.off]:
        if not 1 <= n <= len(found):
            raise ValueError(f"there is no event {n}: the list has {len(found)}")
    if args.tasks and not args.est:
        raise ValueError("how long does each take? Add --est 2h (you can change them one by one later)")
    for n in args.tasks:
        event = found[n - 1]
        tid = add_task(conn, event.title, args.est, now=now, due=event.last, course=event.course)
        ics.mark(conn, event.uid, now)
        print(f"added #{tid} {event.title}, due {event.last}")
    for n in args.off:
        event = found[n - 1]
        take_off(conn, max(event.first, now.date()), event.last, note=event.title)
        ics.mark(conn, event.uid, now)
        print(f"{_span(event.first, event.last)}: off, {event.title}")
    if args.tasks or args.off:
        return 0
    known = ics.seen(conn)
    for n, event in enumerate(found, 1):
        print(f"{n:3}  {_span(event.first, event.last)}  {event.title}" + (f"  [{event.course}]" if event.course else "")
              + ("  (added before)" if event.uid in known else ""))
    print("add some with --tasks 1,3 --est 2h, or take days off with --off 2" if found else "no events ahead in that calendar")


def _risk_cmd(args, conn, now: datetime) -> int | None:
    tasks, _, risks, crunch = forecast(conn, now)
    if not risks:
        print("nothing with a due date")
        return 0
    by_id = {t.id: t for t in tasks}
    for r in risks:
        t = by_id[r.task_id]
        print(f"#{t.id}  {t.title}  due {t.due}  late {round(r.p_late * 100)}%  start by {r.start_by}"
              + ("  BEHIND" if r.behind else ""))
    print(f"overall risk {round(crunch * 100)}%  start the queue by {min(r.start_by for r in risks)}")
    if (n := len(finished_ratios(conn))) < LEARNED:
        print(f"still learning how long things take you ({n} of {LEARNED} finished tasks): until then pm assumes"
              f" x{median_ratio(PRIOR):.1f} your estimates")


def _bias_cmd(args, conn, now: datetime) -> int | None:
    post = posteriors(finished_ratios(conn))
    if post["*"].n == 0:
        print(f"no finished tasks yet (assuming x{median_ratio(PRIOR):.2f})")
        return 0
    for kind, p in post.items():
        print(f"{'all' if kind == '*' else kind}  n={p.n}  median x{median_ratio(p):.2f}")


def _energy_cmd(args, conn, now: datetime) -> int | None:
    hours = by_hour(conn)
    if not hours:
        print("no rated sessions yet (pm stop --energy 1-5)")
        return 0
    for hour, (mean, minutes) in hours.items():
        print(f"{hour:02d}-{(hour + 1) % 24:02d}  {mean:.1f}  ({d(round(minutes))})")
    peak = get_setting(conn, "peak", DEFAULTS["peak"])
    best = suggest_peak(conn)
    if best is None:
        print("not enough ratings yet for a suggestion")
    elif best == peak:
        print(f"your peak setting matches ({peak})")
    else:
        print(f"suggested peak {best} (now {peak}): pm set peak {best}")


def _today_cmd(args, conn, now: datetime) -> int | None:
    tasks, post, risks, _ = forecast(conn, now)
    left = risk_day(conn, now)
    plan = plan_day(tasks, {r.task_id: r for r in risks}, post, left.left)
    if not tasks:
        print("nothing to do")
        if not finished_ratios(conn) and not topics(conn):
            print('new here? pm setup asks a few questions, pm add "Read chapter 1" --est 1h --due +2 adds a task')
    elif not plan:
        first = min(tasks, key=lambda t: (t.due or date.max, t.id))
        print(f"no focus time left today ({d(left.worked)} worked of {d(left.cap)})")
        print(f"next up: #{first.id} {first.title}" + (f", due {first.due}" if first.due else ""))
    elif left.worked or left.reviews:
        print(f"{d(left.left)} left today: {d(left.worked)} worked of {d(left.cap)}"
              + (f", {d(left.reviews)} for reviews" if left.reviews else ""))
    peak = get_setting(conn, "peak", DEFAULTS["peak"])
    for energy, header in (("deep", f"Deep work (peak {peak}):"), ("shallow", "Shallow:")):
        items = [(t, m) for t, m in plan if t.energy == energy]
        if items:
            print(header)
        for t, m in items:
            print(f"  #{t.id} {t.title}  ~{d(m)}" + (f"  first step: {t.first_step}" if t.first_step else ""))
