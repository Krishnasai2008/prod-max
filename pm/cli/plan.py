"""The day's plan, the forecast, days off and calendars."""
from datetime import date, datetime

from pm import accuracy, feeds, ics, weekly
from pm.calibrate import PRIOR, median_ratio, posteriors
from pm.cli.common import _full, _plural, _span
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


def _print_events(found: list[ics.Event], known: set[str]) -> None:
    for n, event in enumerate(found, 1):
        print(f"{n:3}  {_span(event.first, event.last)}  {event.title}" + (f"  [{event.course}]" if event.course else "")
              + ("  (added before)" if event.uid in known else ""))


def _calendar_list(conn, now: datetime) -> None:
    """The followed calendars, and what is new in them."""
    following = feeds.feeds(conn)
    for f in following:
        print(f"calendar {f['id']}: {f['name']} ({f['site']}), " + (f"last read {f['checked'][:16].replace('T', ' ')}" if f["checked"] else "not read yet")
              + (f", new events become tasks of {d(f['est_min'])}" if f["est_min"] else "") + (f". Trouble: {f['error']}" if f["error"] else ""))
    found = feeds.waiting(conn, now.date())
    _print_events(found, set())
    if found:
        print("new events: pm calendar --tasks 1,3 --est 2h adds some, --off 2 takes days off, --clear leaves the rest out")
    elif not following:
        print("give a calendar file or its address: pm calendar https://…  (--follow keeps an eye on it)")


def _calendar_cmd(args, conn, now: datetime) -> int | None:
    if args.export:
        tasks, _, risks, _ = forecast(conn, now)
        start = {r.task_id: r.start_by for r in risks}
        rows = [{"id": t.id, "title": t.title, "due": t.due, "start_by": start[t.id], "est": d(t.est_min)} for t in tasks if t.id in start]
        dest = _full(args.export)
        try:
            dest.write_bytes(ics.write(rows, now).encode())
        except OSError as e:
            raise ValueError(f"can't write {dest}: {e.strerror or e}") from None
        print(f"{len(rows)} {_plural(len(rows), 'deadline')} in {dest}")
        return 0
    if args.unfollow is not None:
        print(f"no longer following {feeds.unfollow(conn, args.unfollow)}; the tasks from it stay")
        return 0
    if args.sync:
        said, wrong = feeds.sync(conn, now, force=True)
        print("\n".join([*said, *wrong]) or "nothing changed")
        return 1 if wrong else 0
    if args.source is None:
        found = feeds.waiting(conn, now.date())
    else:
        text = ics.read(args.source)
        found = [e for e in ics.events(text, now.date()) if not ics.own(e.uid)]
    for n in [*args.tasks, *args.off]:
        if not 1 <= n <= len(found):
            raise ValueError(f"there is no event {n}: the list has {len(found)}")
    if args.tasks and not args.est:
        raise ValueError("how long does each take? Add --est 2h (you can change them one by one later)")
    if args.follow:
        if args.source is None:
            raise ValueError("which calendar? pm calendar https://… --follow")
        feeds.follow(conn, args.source, now, None if args.tasks else args.est, text)
    for n in args.tasks:
        event = found[n - 1]
        tid = add_task(conn, event.title, args.est, now=now, due=event.last, course=event.course)
        ics.mark(conn, event.uid, now, tid, event.last)
        print(f"added #{tid} {event.title}, due {event.last}")
    for n in args.off:
        event = found[n - 1]
        take_off(conn, max(event.first, now.date()), event.last, note=event.title)
        ics.mark(conn, event.uid, now)
        print(f"{_span(event.first, event.last)}: off, {event.title}")
    if args.clear:
        rest = [e.uid for n, e in enumerate(found, 1) if n not in [*args.tasks, *args.off]]
        feeds.settle(conn, rest, now)
        print(f"left out {len(rest)} {_plural(len(rest), 'event')}")
    if args.follow:
        print("following it: a deadline that moves there moves here (pm watch looks every three hours)")
        for line in feeds.sync(conn, now, force=True)[0]:
            print(line)
    if args.tasks or args.off or args.clear or args.follow:
        return 0
    if args.source is None:
        _calendar_list(conn, now)
        return 0
    _print_events(found, ics.seen(conn))
    print("add some with --tasks 1,3 --est 2h, or take days off with --off 2" if found else "no events ahead in that calendar")


def _record(conn, now: datetime, tasks, risks) -> None:
    due = {t.id: t.due for t in tasks}
    accuracy.record(conn, now, [(r.task_id, due[r.task_id], r.p_late) for r in risks])


def _accuracy_cmd(args, conn, now: datetime) -> int | None:
    a = accuracy.measure(conn, now.date())
    if a.n:
        print(f"of {a.n} {_plural(a.n, 'deadline')}, pm expected {a.expected:.1f} to slip and {a.slipped} did")
        for lo, hi, n, said, slipped in a.bins:
            print(f"  when it said {lo}-{hi}%:  {n} {_plural(n, 'task')}, {round(said * 100)}% on average, {round(slipped * 100)}% slipped")
        print(accuracy.VERDICTS[a.verdict])
    else:
        print("no deadline with a forecast has passed yet. pm keeps its forecasts from now on, and compares them with what happens")
    if a.guesses:
        print(f"how long things take: your guesses were typically {round(a.yours * 100)}% off, pm's corrected ones {round(a.pms * 100)}%"
              f" (last {a.guesses} finished {_plural(a.guesses, 'task')})")


def _week_cmd(args, conn, now: datetime) -> int | None:
    w = weekly.review(conn, now, forecast(conn, now), 1 if args.last else args.back)
    print(f"{_span(date.fromisoformat(w['from']), date.fromisoformat(w['to']))}: {d(w['worked_min'])} worked of {d(w['planned_min'])} planned"
          + (f", {w['reviews']} reviews ({round(100 * w['recalled'] / w['reviews'])}% recalled)" if w["reviews"] else ""))
    print("finished: " + (", ".join(t["title"] for t in w["finished"]) or "nothing"))
    for t in w["over"]:
        print(f"took longer: {t['title']}, {t['ratio']:g} times your guess")
    for t in w["slipped"]:
        print(f"slipped: #{t['id']} {t['title']}, due {t['due']}" + (f", done {t['done']}" if t["done"] else ", still open"))
    ahead = w["ahead"]
    print(f"\nuntil {date.fromisoformat(ahead['to']):%a %Y-%m-%d}: " + (f"{d(ahead['need_min'])} of work is due, and you have {d(ahead['room_min'])}"
          if ahead["due"] else "nothing is due"))
    for t in ahead["due"]:
        print(f"  #{t['id']} {t['title']}  due {t['due']}  late {round(t['p_late'] * 100)}%  start by {t['start_by']}" + ("  BEHIND" if t["behind"] else ""))
    if ahead["need_min"] > ahead["room_min"]:
        print("that doesn't fit: move or drop something, or begin with the first one today")


def _risk_cmd(args, conn, now: datetime) -> int | None:
    tasks, _, risks, crunch = forecast(conn, now)
    if not risks:
        print("nothing with a due date")
        return 0
    _record(conn, now, tasks, risks)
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
    _record(conn, now, tasks, risks)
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
