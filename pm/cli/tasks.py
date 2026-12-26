"""Tasks and the timer."""
from datetime import date, datetime
from pathlib import Path

from pm.links import add_link, drop_link, get_link, links, open_links, short
from pm.risk import day as risk_day, forecast
from pm.setup import interactive
from pm.tasks import (
    add_task, closed_tasks, done, drop_session, drop_task, edit_task, get_task, last_note, last_session, log_time, next_of,
    open_tasks, reopen, running_session, running_task_id, sessions, set_session, start, stop, took,
)
from pm.today import plan_day
from pm.units import fmt_duration as d, parse_duration


def _ask_estimate() -> int:
    if not interactive():
        raise ValueError("how long do you think it takes? Add --est 2h (a guess is fine: pm learns how far off you are)")
    while True:
        try:
            return parse_duration(input("how long do you think it takes? (like 90m or 2h) "))
        except EOFError:
            print()
            raise ValueError("no estimate, so nothing was added") from None
        except ValueError as e:
            print(e)


def _add_cmd(args, conn, now: datetime) -> int | None:
    words, est = args.title, args.est
    if est is None and len(words) > 1:  # pm add read chapter 1 90m
        try:
            est, words = parse_duration(words[-1]), words[:-1]
        except ValueError:
            pass
    est = est or _ask_estimate()
    tid = add_task(conn, " ".join(words), est, now=now, course=args.course, kind=args.kind, repeat=args.repeat, due=args.due,
                   energy="shallow" if args.shallow else "deep", first_step=args.first)
    print(f"added #{tid}" + (f", due {args.due:%a %Y-%m-%d}" if args.due else ""))
    if args.due and args.due < now.date():
        print(f"note: {args.due} is already past")


def _edit_cmd(args, conn, now: datetime) -> int | None:
    clear = []
    if args.no_due:
        clear.append("due")
    if args.course == "":
        clear.append("course")
    if args.first == "":
        clear.append("first_step")
    if args.no_repeat:
        clear.append("repeat")
    energy = "shallow" if args.shallow else "deep" if args.deep else None
    t = edit_task(conn, args.id, now, title=args.title,
                  course=args.course if args.course != "" else None, kind=args.kind,
                  due=args.due, energy=energy,
                  first_step=args.first if args.first != "" else None, est_min=args.est,
                  repeat=args.repeat, clear=tuple(clear))
    print(f"edited #{t.id}")


def _link_cmd(args, conn, now: datetime) -> int | None:
    get_task(conn, args.id, now)
    if args.rm is not None:
        found = links(conn, args.id)
        if not 1 <= args.rm <= len(found):
            raise ValueError(f"#{args.id} has no link {args.rm}")
        target = drop_link(conn, args.id, found[args.rm - 1].id)
        print(f"unlinked #{args.id}: {short(target)}")
    elif args.target is None:
        found = links(conn, args.id)
        if not found:
            print(f"no links on #{args.id}")
        for n, link in enumerate(found, 1):
            print(f"{n}  {short(link.target)}")
    else:
        target = args.target.strip()
        if not target:
            raise ValueError("give a full path or an http(s) address")
        if not target.startswith(("http://", "https://")):
            try:
                path = Path(target).expanduser()
                target = str(path if path.is_absolute() else Path.cwd() / path)
            except (OSError, RuntimeError) as e:
                raise ValueError(str(e)) from None
        link_id = add_link(conn, args.id, target, now)
        print(f"linked #{args.id}: {short(get_link(conn, args.id, link_id).target)}")


def _drop_cmd(args, conn, now: datetime) -> int | None:
    t = drop_task(conn, args.id, now)
    print(f"dropped #{t.id}")


def _start_cmd(args, conn, now: datetime) -> int | None:
    before = running_session(conn)
    t = start(conn, args.id or _next_up(conn, now), now)
    if before is not None and before[0] != t.id:
        print(f"stopped #{before[0]} after {d(max(0, int((now - before[1]).total_seconds() // 60)))}")
    print(f"started #{t.id} {t.title}")
    if t.first_step:
        print(f"first step: {t.first_step}")
    if note := last_note(conn, t.id):
        print(f"where you left off: {note}")
    if args.no_open:
        found = links(conn, t.id)
        if found:
            print("links:")
            for link in found:
                print(f"  {short(link.target)}")
    else:
        opened, skipped = open_links(conn, t.id)
        if opened:
            print(f"opened {opened} link" + ("s" if opened != 1 else ""))
        for message in skipped:
            print(f"skipped: {message}")


def _stop_cmd(args, conn, now: datetime) -> int | None:
    res = stop(conn, now, note=args.note, minutes=args.as_min, energy=args.energy)
    if res is None:
        print("nothing running")
        return 1
    t, mins = res
    print(f"stopped #{t.id} after {d(mins)}")
    _check_long(conn, t.id, now)
    if args.energy is not None:
        print(f"energy {args.energy}")


def _log_cmd(args, conn, now: datetime) -> int | None:
    log_time(conn, args.id, args.duration, now)
    print(f"logged {d(args.duration)} on #{args.id}")


def _next_up(conn, now: datetime) -> int:
    """The task Today would begin with."""
    tasks, post, risks, _ = forecast(conn, now)
    if running := running_task_id(conn):
        raise ValueError(f"the timer runs on #{running} already; pm start N changes to another")
    if not tasks:
        raise ValueError("there is no open task: pm add makes one")
    plan = plan_day(tasks, {r.task_id: r for r in risks}, post, risk_day(conn, now).left)
    return plan[0][0].id if plan else min(tasks, key=lambda t: (t.due or date.max, t.id)).id


def _ask_took(est_min: int) -> int | None:
    print(f"no time was logged on it. Roughly how long did it take? (like {d(est_min)}; Enter if you don't know)")
    while True:
        try:
            answer = input("  ").strip()
            return parse_duration(answer) if answer else None
        except EOFError:
            print()
            return None
        except ValueError as e:
            print(f"  {e}")


def _done_cmd(args, conn, now: datetime) -> int | None:
    task_id = args.id or running_task_id(conn)
    if task_id is None:
        raise ValueError("which one? The timer isn't running: pm done N (pm ls shows the numbers)")
    task = get_task(conn, task_id, now)
    if not (args.took and task.done_at and not task.dropped):  # --took on a finished one only says how long it was
        task = done(conn, task_id, now)
    if not task.logged_min and (minutes := args.took or (_ask_took(task.est_min) if interactive() else None)):
        task = took(conn, task_id, minutes, now)
    elif args.took:
        raise ValueError(f"#{task_id} has {d(task.logged_min)} on it already: pm time {task_id} corrects it")
    t = task
    print(f"done #{t.id}: {d(t.logged_min)} logged, estimated {d(t.est_min)}")
    if not t.logged_min:
        print(f"pm learns from how long things take: pm done {t.id} --took 2h still tells it")
    if after := next_of(conn, t.id, now):
        print(f"next: #{after.id}, due {after.due}")
    _check_long(conn, t.id, now)


def _time_cmd(args, conn, now: datetime) -> int | None:
    found = sessions(conn, args.id, now)
    n = args.rm or (int(args.set[0]) if args.set and args.set[0].isdecimal() else 0)
    if args.rm or args.set:
        if not 1 <= n <= len(found):
            raise ValueError(f"#{args.id} has no session {args.set[0] if args.set else n} (pm time {args.id} lists them)")
        if args.rm:
            drop_session(conn, found[n - 1].id)
        else:
            set_session(conn, found[n - 1].id, parse_duration(args.set[1]))
        found = sessions(conn, args.id, now)
    t = get_task(conn, args.id, now)
    print(f"#{t.id} {t.title}: {d(t.logged_min)} logged, estimated {d(t.est_min)}")
    for n, s in enumerate(found, 1):
        print(f"  {n}  {s.start:%Y-%m-%d}  " + ("logged" if s.logged else f"{s.start:%H:%M}") + f"  {d(s.minutes)}"
              + ("  ▶" if s.running else "  is that right?" if s.doubtful else ""))


def _ls_done(args, conn, now: datetime) -> int | None:
    closed = closed_tasks(conn)
    if not closed:
        print("nothing finished yet")
    for t in closed:
        print(f"#{t.id}  {t.title}  {'dropped' if t.dropped else 'done'} {t.done_at:%Y-%m-%d}"
              f"  est {d(t.est_min)}  logged {d(t.logged_min)}")


def _ls_open(args, conn, now: datetime) -> int | None:
    tasks = open_tasks(conn, now)
    if not tasks:
        print("no open tasks")
    for t in tasks:
        print(f"#{t.id}  {t.title}  [{t.kind}/{t.course or '-'}]  due {t.due or '-'}"
              f"  est {d(t.est_min)}  logged {d(t.logged_min)}" + (f"  {t.repeat}" if t.repeat else "") + ("  ▶" if t.running else ""))


def _ls_cmd(args, conn, now: datetime) -> int | None:
    return _ls_done(args, conn, now) if args.done else _ls_open(args, conn, now)


def _reopen_cmd(args, conn, now: datetime) -> int | None:
    t = reopen(conn, args.id, now)
    print(f"reopened #{t.id} {t.title}")


def _undo_cmd(args, conn, now: datetime) -> int | None:
    last = closed_tasks(conn, 1)
    if not last:
        raise ValueError("no finished or dropped task to put back")
    args.id = last[0].id
    return _reopen_cmd(args, conn, now)


def _check_long(conn, task_id: int, now: datetime) -> None:
    """A timer that ran for many hours was probably forgotten: ask, or say how to correct it."""
    last = last_session(conn, task_id, now)
    if last is None or not last.doubtful:
        return
    n = len(sessions(conn, task_id, now))
    print(f"that timer ran {d(last.minutes)}. pm won't learn from it until you say how long it really was:")
    while interactive():
        try:
            answer = input(f"  how long? (Enter: later, y: {d(last.minutes)} is right) ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not answer:
            break
        try:
            minutes = last.minutes if answer.lower() in ("y", "yes") else parse_duration(answer)
            set_session(conn, last.id, minutes)
        except ValueError as e:
            print(f"  {e}")
            continue
        print(f"  {d(minutes)} it is")
        return
    print(f"  pm time {task_id} --set {n} 2h")
