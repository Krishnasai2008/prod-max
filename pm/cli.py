import argparse
import difflib
import hashlib
import json
import os
import random
import re
import shlex
import sqlite3
import subprocess
import sys
import time
import webbrowser
from datetime import date, datetime, timedelta
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pm.bugs import episodes as bug_episodes
from pm.bugs import get_episode, record_run, set_tags, summary
from pm.calibrate import PRIOR, median_ratio, posteriors
from pm import key as keys
from pm import login as sites
from pm import agent, bank, cards, copies, drafts, generators, ics, lh, mock, practice, qr, spot, suggest, templates, service, system, tools, variants, versus
from pm.grade import number as read_number
from pm.db import SEEN, DEFAULTS, backup, connect, default_path, get_setting, put_setting, set_setting, settings
from pm.energy import by_hour, suggest as suggest_peak
from pm.excerpt import default_pick, excerpt, outline, split_spec
from pm.files import find as find_files
from pm.files import roots as watch_roots
from pm.llm import command as llm_command
from pm.inbox import BUSY, UNPUSHED, apply as apply_inbox
from pm.links import add_link, drop_link, get_link, links, open_links, short
from pm.llm import ask as llm_ask
from pm.setup import Setup, Stopped, interactive
from pm.repeat import REPEATS
from pm.risk import LEARNED, day as risk_day, forecast
from pm.snap import diff, snapshot
from pm.stats import fetch_inbox, push, summary_now
from pm.evidence import misses, short_label
from pm.study import (add_item, add_items, add_topic, calibration, calibration_sources, facets,
                      find_topic, gap, get_item, get_topic, ready_courses, track_file, untrack_file,
                      held, mastery, new_cap, next_topic, queue, rank, record_review, topic_counts,
                      topics, has_item, studyable, remove_item, rename_topic, suspend, topic_items)
from pm.tasks import (add_task, done, drop_session, drop_task, edit_task, finished_ratios,
                      get_task, last_note, log_time, next_of, open_tasks, running_task_id, start, stop,
                      closed_tasks, last_session, reopen, running_session, sessions, set_session)
from pm.today import plan_day
from pm.units import fmt_duration as d
from pm.units import parse_due, parse_duration
from pm.watch import loop, tick
from pm.web import PORT, serve
from pm.week import back_on, off_days, take_off

def _now() -> datetime:
    return datetime.fromisoformat(os.environ["PM_NOW"]) if os.environ.get("PM_NOW") else datetime.now()


def _duration(s: str) -> int:
    try:
        return parse_duration(s)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def _due(s: str):
    try:
        return parse_due(s, _now().date())
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def _positive(s: str) -> int:
    try:
        value = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a positive integer") from None
    if value < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return value


def _numbers(s: str) -> list[int]:
    if not re.fullmatch(r"\d{1,4}(\s*,\s*\d{1,4})*", s.strip()):
        raise argparse.ArgumentTypeError("give numbers from the list, like 1,3")
    return [int(n) for n in s.split(",")]


def _plural(n: int, word: str) -> str:
    return word if n == 1 else word + "s"


def _marks(n: float) -> str:
    return f"{n:g} mark" if n == 1 else f"{n:g} marks"


def _full(path: str) -> Path:
    try:
        return Path(path).expanduser().resolve()
    except (OSError, RuntimeError) as e:
        raise ValueError(str(e)) from None


def _read_lines(path: str) -> list[str]:
    try:
        return Path(path).expanduser().read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(str(e)) from None


def _mock_line(conn, m) -> str:
    status = m.status
    if status == "marked":
        r = mock.result(conn, m.id)
        status = f"marked {round(r.pct * 100)}%"
        if m.predicted is not None:
            status += f" (predicted {round(m.predicted * 100)}%)"
    n = len(mock.items(conn, m.id))
    return f"#{m.id}  {m.title}  {n} {'question' if n == 1 else 'questions'}  {status}"


def _mock_show(conn, mock_id: int) -> None:
    m = mock.get(conn, mock_id)
    r = mock.result(conn, mock_id)
    print(f"test #{m.id}  {m.title}")
    line = f"score {r.got:g} of {r.total:g} ({round(r.pct * 100)}%)"
    if r.predicted is not None:
        line += f"  predicted {round(r.predicted * 100)}%"
    print(line)
    if r.over_min:
        print(f"time: {d(r.over_min)} over")
    for topic_id, got, total in r.by_topic:
        name = get_topic(conn, topic_id).name if topic_id is not None else "-"
        print(f"  {name}  {got:g} of {total:g}")
    if r.said is not None:
        print(f"said {round(r.said * 100)}% on average, scored {round(r.pct * 100)}%")
    if r.unread:
        print(f"couldn't read your answer to: {', '.join(map(str, r.unread))}")
    if r.missed:
        print(f"missed: {', '.join(map(str, r.missed))} (pm mock retry {m.id})")


def _made(conn, mock_id: int) -> None:
    m = mock.get(conn, mock_id)
    n = len(mock.items(conn, mock_id))
    print(f"test #{m.id}: {n} {'question' if n == 1 else 'questions'}, {d(m.minutes)} (pm mock take {m.id})")


def _take(conn, mock_id: int, now) -> int:
    m = mock.get(conn, mock_id)
    if m.status in ("ready", "running"):
        mock.start(conn, mock_id, now)
        rows = mock.items(conn, mock_id)
        for item in rows:
            if (item.answer is not None and item.confidence is not None) or item.dont_know:  # no bet yet: ask again
                continue
            view = mock.view(conn, mock_id, item.pos)
            print(f"[{item.pos}/{len(rows)}] {view['topic'] or '-'}  {_marks(item.marks)}")
            print(view["prompt"])
            if view["void"]:
                continue
            if view["page"]:
                q = bank.get_question(conn, item.question_id)
                print(f"see page {q.locator[1:]} of {q.path.name}")
            for k, text in enumerate(view.get("options", [])):
                print(f"  {chr(ord('a') + k)}) {text}")
            try:
                answer = input("answer (blank = don't know, q quits): ").strip()
            except EOFError:
                answer = "q"
            if answer.lower() == "q":
                print(f"paused test #{mock_id} (pm mock take {mock_id})")
                return 0
            if not answer:
                mock.save(conn, mock_id, item.pos, dont_know=True)
                continue
            mock.save(conn, mock_id, item.pos, answer=answer)
            confidence = _ask_confidence()
            if confidence is None:
                print(f"paused test #{mock_id} (pm mock take {mock_id})")
                return 0
            mock.save(conn, mock_id, item.pos, confidence=confidence)
        mock.finish(conn, mock_id, now)
    if mock.get(conn, mock_id).status == "to mark":
        for item in mock.items(conn, mock_id):
            if item.score is not None or item.question_id is None:
                continue
            view = mock.view(conn, mock_id, item.pos)
            print(f"[{item.pos}] your answer:")
            print(item.answer or "")
            print("model answer:")
            print(view["key"] or "no model answer; check the paper's key")
            while True:
                try:
                    text = input(f"marks 0-{item.marks:g}: ").strip()
                except EOFError:
                    print(f"paused marking test #{mock_id} (pm mock take {mock_id})")
                    return 0
                try:
                    got = float(text)
                except ValueError:
                    continue
                if 0 <= got <= item.marks:
                    break
            mock.mark(conn, mock_id, item.pos, got, now)
    _mock_show(conn, mock_id)
    return 0


def _where(topic) -> str:
    return f"{topic.course or '-'}/{topic.name}"


def _practise(conn, now, topic_id: int | None) -> int:
    rng = random.Random(now.isoformat())
    done = right = 0
    while True:
        served = practice.next_problem(conn, now, rng, topic_id)
        problem = served.problem
        print(f"{_where(get_topic(conn, served.topic_id))}  {problem.title}")
        print(problem.text)
        try:
            answer = input("answer (blank = don't know, q quits): ").strip()
        except EOFError:
            print()
            answer = "q"
        if answer.lower() == "q":
            break
        confidence = None
        if answer:
            confidence = _ask_confidence()
            if confidence is None:
                break
        now = _now()
        verdict = practice.submit(conn, topic_id=served.topic_id, gen=problem.gen, seed=problem.seed,
                                  variant=problem.variant, answer=answer, confidence=confidence,
                                  dont_know=not answer, seconds=None, now=now)
        done += 1
        right += verdict.correct
        if not answer:
            print(f"the answer is {verdict.key}")
        elif verdict.correct:
            print("right")
        else:
            if not verdict.readable:
                print("couldn't read your answer" + (" as a number" if problem.kind == "number" else ""))
            print(f"wrong: the answer is {verdict.key}")
        print(verdict.steps)
        print()
    print(f"practised {done}, {right} right" if done else "practised 0")
    return 0


def _energy_arg(s: str) -> int:
    try:
        value = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError("energy must be 1-5") from None
    if not 1 <= value <= 5:
        raise argparse.ArgumentTypeError("energy must be 1-5")
    return value


def _ask_line(count: int) -> int | None:
    while True:
        try:
            answer = input("which line is wrong? (q quits): ").strip()
        except EOFError:
            print()
            return None
        if answer.lower() == "q":
            return None
        try:
            value = int(answer)
        except ValueError:
            continue
        if 1 <= value <= count:
            return value


class _ModelError(ValueError):
    """The model command itself failed: stop making cards rather than blaming each item."""


def _port(s: str) -> int:
    try:
        value = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a port between 1024 and 65535") from None
    if not 1024 <= value <= 65535:
        raise argparse.ArgumentTypeError("expected a port between 1024 and 65535")
    return value


def _ping(url: str) -> bool:
    try:
        with urlopen(f"{url}/api/ping", timeout=2) as response:
            return json.loads(response.read()) == {"pm": True}
    except (OSError, ValueError):
        return False


def _post(url: str, route: str, body: dict) -> dict:
    """Ask the pm ui that is already running."""
    request = Request(url + route, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {keys.load(default_path())}"})
    try:
        with urlopen(request, timeout=5) as response:
            return json.loads(response.read())
    except HTTPError as e:
        with e:  # it holds the connection
            answer = e.read()
        if e.code == 400:
            raise ValueError(json.loads(answer)["error"]) from None
        if e.code == 401:
            raise ValueError(f"the pm ui on {url} uses another database or belongs to someone else: pm ui --port 8322") from None
        raise ValueError("an older pm ui is still running: pm service restart ui, or stop it where you started it") from None
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"pm ui on {url} didn't answer: {e}") from None


def _link(url: str) -> str:
    """A one-time link into it."""
    return f"{url}/?code={_post(url, '/api/link', {})['code']}"


def _ask_confidence() -> float | None:
    while True:
        try:
            answer = input("confidence 0-100 (q quits): ").strip()
        except EOFError:
            print()
            return None
        if answer.lower() == "q":
            return None
        if answer.endswith("%"):
            answer = answer[:-1].strip()
        try:
            value = int(answer)
        except ValueError:
            continue
        if 0 <= value <= 100:
            return value / 100


def _ask_grade() -> int | None:
    while True:
        try:
            answer = input("grade 1 again, 2 hard, 3 good, 4 easy: ").strip()
        except EOFError:
            print()
            return None
        if answer.lower() == "q":
            return None
        try:
            value = int(answer)
        except ValueError:
            continue
        if 1 <= value <= 4:
            return value


def _fails(n: int) -> str:
    return f"{n} fail" if n == 1 else f"{n} fails"


def _netrc_path() -> Path | None:
    return Path(os.environ["PM_NETRC"]) if os.environ.get("PM_NETRC") else None


def _version() -> str:
    try:
        return version("prod-max")
    except PackageNotFoundError:
        return "(not installed)"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pm", description="Planner that learns how long things really take.", add_help=False)
    p.add_argument("--version", action="version", version=f"pm {_version()}")
    sub = p.add_subparsers(dest="cmd", metavar="COMMAND")  # no command: today
    for commands in (_task_args, _plan_args, _study_args, _work_args, _app_args, _exam_args, _model_args):
        commands(sub)
    return p


def _task_args(sub) -> None:
    a = sub.add_parser("add", help="add a task")
    a.add_argument("title")
    a.add_argument("--est", type=_duration, help="estimate: 90m, 4h, 1h30m (left out: pm asks)")
    a.add_argument("--due", type=_due, help="2026-12-31, 31 dec, +3 days, tomorrow, or a weekday like fri")
    a.add_argument("--repeat", choices=REPEATS, help="finishing it adds the next one")
    a.add_argument("--course")
    a.add_argument("--kind", default="task", help="lab, exam, pset, ... (bias is learned per kind)")
    a.add_argument("--shallow", action="store_true", help="low-focus work (default: deep)")
    a.add_argument("--first", help="a tiny first step, shown when you start")
    e = sub.add_parser("edit", help="change a task")
    e.add_argument("id", type=int)
    e.add_argument("--title")
    e.add_argument("--est", type=_duration, help="estimate: 90m, 4h, 1h30m")
    due = e.add_mutually_exclusive_group()
    due.add_argument("--due", type=_due, help="2026-12-31, 31 dec, +3 days, tomorrow, or a weekday like fri")
    due.add_argument("--no-due", action="store_true", help="remove the due date")
    e.add_argument("--course")
    e.add_argument("--kind")
    again = e.add_mutually_exclusive_group()
    again.add_argument("--repeat", choices=REPEATS, help="finishing it adds the next one")
    again.add_argument("--no-repeat", action="store_true", help="this is the last one")
    energy = e.add_mutually_exclusive_group()
    energy.add_argument("--deep", action="store_true", help="high-focus work (default)")
    energy.add_argument("--shallow", action="store_true", help="low-focus work")
    e.add_argument("--first", help="a tiny first step, shown when you start")
    lk = sub.add_parser("link", help="files and pages to open when you start a task")
    lk.add_argument("id", type=int)
    choose = lk.add_mutually_exclusive_group()
    choose.add_argument("target", nargs="?", help="a full path or an http(s) address")
    choose.add_argument("--rm", type=_positive, metavar="N", help="remove link number N")
    sub.add_parser("drop", help="drop a task").add_argument("id", type=int)
    stt = sub.add_parser("start", help="start the timer on a task")
    stt.add_argument("id", type=int)
    stt.add_argument("--no-open", action="store_true", help="don't open the task's links")
    s = sub.add_parser("stop", help="stop the timer")
    s.add_argument("note", nargs="?", help="where you left off")
    s.add_argument("--as", dest="as_min", type=_duration, help="record this length instead")
    s.add_argument("--energy", type=_energy_arg, help="how your energy was, 1-5")
    lg = sub.add_parser("log", help="log time after the fact")
    lg.add_argument("id", type=int)
    lg.add_argument("duration", type=_duration)
    tm = sub.add_parser("time", help="the time on a task, and how to correct it")
    tm.add_argument("id", type=int)
    fix = tm.add_mutually_exclusive_group()
    fix.add_argument("--set", nargs=2, metavar=("N", "LENGTH"), help="session N was really this long, like --set 2 1h30m")
    fix.add_argument("--rm", type=_positive, metavar="N", help="remove session N")
    sub.add_parser("done", help="finish a task").add_argument("id", type=int)
    sub.add_parser("ls", help="open tasks").add_argument("--done", action="store_true",
                                                         help="the last 20 finished or dropped tasks")
    sub.add_parser("reopen", help="undo done or drop").add_argument("id", type=int)
    sub.add_parser("undo", help="put back the task you finished or dropped last")
    cal = sub.add_parser("calendar", help="tasks and days off from a calendar (.ics)")
    cal.add_argument("source", help="the .ics file, or the calendar's address")
    cal.add_argument("--tasks", type=_numbers, default=[], metavar="1,3", help="add these events as tasks")
    cal.add_argument("--est", type=_duration, help="the estimate for each of them")
    cal.add_argument("--off", type=_numbers, default=[], metavar="2,4", help="take these days off")
    bk = sub.add_parser("backup", help="copy the database to a file, or go back to a daily copy")
    what = bk.add_mutually_exclusive_group()
    what.add_argument("file", nargs="?", help="default: a dated file in the backups folder next to the database")
    what.add_argument("--list", action="store_true", help="the daily copies pm watch made")
    what.add_argument("--restore", metavar="DAY", help="go back to that day's copy (what is there now is saved first)")
    sub.add_parser("doctor", help="check the daemon, the optional programs and the settings")


def _plan_args(sub) -> None:
    sub.add_parser("risk", help="chance each task is late, and when to start")
    sub.add_parser("bias", help="how far off your estimates are")
    sub.add_parser("energy", help="your energy by hour, and a peak-hours suggestion")
    sub.add_parser("today", help="what to work on today")
    of = sub.add_parser("off", help="days off, or with fewer hours")
    of.add_argument("day", nargs="?", type=_due, help="the day, or the first one (left out: list them)")
    of.add_argument("to", nargs="?", type=_due, help="the last day")
    of.add_argument("--hours", type=float, default=0, help="hours you do have on it (default 0)")
    of.add_argument("--note", help="what for")
    of.add_argument("--rm", action="store_true", help="a normal day again")
    st = sub.add_parser("set", help="show the settings, or change one: pm set KEY VALUE")
    st.add_argument("key", nargs="?", help=", ".join(DEFAULTS))
    st.add_argument("value", nargs="?")


def _study_args(sub) -> None:
    tp = sub.add_parser("topic", help="study topics")
    tsub = tp.add_subparsers(dest="topic_cmd", required=True)
    ta = tsub.add_parser("add", help="add a topic")
    ta.add_argument("name")
    ta.add_argument("--course", default="")
    ta.add_argument("--exam", type=_due, help="YYYY-MM-DD or +N days")
    ta.add_argument("--weight", type=float, default=1.0)
    ta.add_argument("--needs", action="append", default=[], metavar="NAME")
    tsub.add_parser("ls", help="topics with mastery")
    tr = tsub.add_parser("rename", help="give a topic a new name")
    tr.add_argument("name")
    tr.add_argument("new")
    tr.add_argument("--course")
    tf = tsub.add_parser("file", help="count a file toward a topic's coverage")
    tf.add_argument("name")
    tf.add_argument("path")
    tf.add_argument("--course")
    tf.add_argument("--rm", action="store_true", help="stop counting it")
    sd = sub.add_parser("study", help="study items and excerpts")
    ssub = sd.add_subparsers(dest="study_cmd", required=True)
    sa = ssub.add_parser("add", help="add an item to study")
    sa.add_argument("spec", help="path or path#locator")
    sa.add_argument("--topic", required=True)
    sa.add_argument("--course")
    sa.add_argument("--prompt")
    sa.add_argument("--all", action="store_true", help="add every section of a file")
    sl = ssub.add_parser("ls", help="a topic's items, with their numbers")
    sl.add_argument("name")
    sl.add_argument("--course")
    ssub.add_parser("rm", help="remove an item added by mistake (one with reviews is suspended instead)"
                    ).add_argument("id", type=int)
    ssub.add_parser("suspend", help="take an item out of reviews").add_argument("id", type=int)
    ssub.add_parser("resume", help="put a suspended item back").add_argument("id", type=int)
    ssub.add_parser("next", help="what to study next")
    ssub.add_parser("calib", help="confidence calibration")
    sw = ssub.add_parser("why", help="what a topic's mastery is made of")
    sw.add_argument("name")
    sw.add_argument("--course")
    ssub.add_parser("misses", help="confident mistakes")
    ssub.add_parser("ready", help="readiness per course with an exam ahead")
    cd = sub.add_parser("card", help="type a question and its answer to review")
    cd.add_argument("topic")
    cd.add_argument("question")
    cd.add_argument("answer")
    cd.add_argument("--course")
    im = sub.add_parser("import", help="cards from an Anki deck (.apkg, .colpkg or exported text)")
    im.add_argument("file")
    im.add_argument("--topic", required=True)
    im.add_argument("--course")
    rv = sub.add_parser("review", help="review due items")
    rv.add_argument("--limit", type=_positive, default=20)
    sp = sub.add_parser("spot", help="spot-the-error cards made from your notes")
    sp.add_argument("--make", type=_positive, metavar="N", help="make up to N new cards with llm_cmd")


def _work_args(sub) -> None:
    rn = sub.add_parser("run", help="run a command and log failures (pm run -- make test)")
    rn.add_argument("argv", nargs=argparse.REMAINDER)
    sub.add_parser("bugs", help="bug counts, tags and time lost")
    bg = sub.add_parser("bug", help="show a bug, or replace its tags")
    bg.add_argument("id", type=int)
    bg.add_argument("tags", nargs="*")
    ss = sub.add_parser("stats", help="everything pm knows, as JSON")
    ss.add_argument("--push", action="store_true", help="send it to the notes site")
    sub.add_parser("inbox", help="apply what was captured on the phone")
    vs = sub.add_parser("versus", help="the study scoreboard against your friends")
    vs.add_argument("--sync", action="store_true", help="send your numbers and fetch everyone's first")
    fd = sub.add_parser("find", help="search the file index")
    fd.add_argument("words", nargs="+", metavar="WORDS")
    fd.add_argument("--course")


def _app_args(sub) -> None:
    w = sub.add_parser("watch", help="index watched folders, nudge and push in the background")
    wg = w.add_mutually_exclusive_group()
    wg.add_argument("--once", action="store_true", help="run one tick now")
    wg.add_argument("--install", action="store_true", help="start it now and at every login")
    st = sub.add_parser("setup", help="a few questions that get pm working (safe to run again)")
    st.add_argument("--yes", action="store_true", help="ask nothing: keep the answers you have, or the defaults")
    lo = sub.add_parser("login", help="save and check the login of your notes site or a scoreboard")
    lo.add_argument("url", nargs="?", help="its address (default: notes_url)")
    sv = sub.add_parser("service", help="the daemon and the app in the background, started at login")
    sv.add_argument("action", choices=("status", "install", "start", "stop", "restart", "remove"))
    sv.add_argument("which", nargs="?", choices=("watch", "ui"), help="one of them (default: both)")
    u = sub.add_parser("ui", help="open the local planner page")
    u.add_argument("--port", type=_port, default=PORT, help="port to listen on (default 8321)")
    u.add_argument("--no-open", action="store_true", help="don't open the browser")
    u.add_argument("--install", action="store_true", help="start it now and at every login")
    ph = sub.add_parser("phone", help="use pm on your phone, on the same Wi-Fi")
    ph.add_argument("state", nargs="?", choices=("on", "off"), default="on")
    ph.add_argument("--port", type=_port, default=PORT, help="the port pm ui listens on (default 8321)")
    hp = sub.add_parser("help", help="this list, or the help of one command")
    hp.add_argument("command", nargs="?")
    sub.add_parser("llm", help="ask the llm command").add_argument("words", nargs="+", metavar="WORDS")


def _exam_args(sub) -> None:
    q = sub.add_parser("q", help="the question bank")
    qsub = q.add_subparsers(dest="q_cmd", required=True)
    qa = qsub.add_parser("add", help="add a question by hand")
    qa.add_argument("prompt")
    qa.add_argument("--topic", required=True)
    qa.add_argument("--course")
    qa.add_argument("--marks", type=float, default=1.0)
    key = qa.add_mutually_exclusive_group()
    key.add_argument("--answer", help="a model answer (an open question)")
    key.add_argument("--number", help="the right number")
    key.add_argument("--choice", help='the options, ";"-separated')
    qa.add_argument("--tol", help="how far off a number may be")
    qa.add_argument("--correct", help="the right options, like 2 or 1,3")
    qi = qsub.add_parser("import", help="questions from the answer sections of a note")
    qi.add_argument("file")
    qi.add_argument("--topic", required=True)
    qi.add_argument("--course")
    qsub.add_parser("ls", help="the questions").add_argument("--course")
    qr = qsub.add_parser("retire", help="take a question out of tests")
    qr.add_argument("id", type=int)
    qr.add_argument("reason", nargs="*")
    qsub.add_parser("restore", help="put a retired question back").add_argument("id", type=int)
    qsub.add_parser("review", help="questions whose key looks wrong, or that are too easy or too hard")
    qv = qsub.add_parser("vary", help="new questions like this one, written by the model and checked")
    qv.add_argument("id", type=int)
    qv.add_argument("-n", type=_positive, default=3)
    pp = sub.add_parser("paper", help="past papers")
    psub = pp.add_subparsers(dest="paper_cmd", required=True)
    pa = psub.add_parser("add", help="register a past paper")
    pa.add_argument("title")
    pa.add_argument("--course", required=True)
    pa.add_argument("--file", help="the paper's PDF")
    pa.add_argument("--minutes", type=_positive)
    pi = psub.add_parser("import", help="its questions, one line each")
    pi.add_argument("id", type=int)
    pi.add_argument("file")
    psub.add_parser("ls", help="the papers")
    psub.add_parser("draft", help="a model's list of the paper's questions, to edit and import").add_argument(
        "id", type=int)
    mk = sub.add_parser("mock", help="timed mock tests")
    msub = mk.add_subparsers(dest="mock_cmd", required=True)
    mn = msub.add_parser("new", help="build a test")
    mn.add_argument("--course")
    mn.add_argument("-n", type=int, default=10)
    mn.add_argument("--minutes", type=int)
    mn.add_argument("--paper", type=int)
    msub.add_parser("take", help="sit (or resume) a test").add_argument("id", type=int, nargs="?")
    msub.add_parser("ls", help="the tests")
    msub.add_parser("show", help="a marked test's result").add_argument("id", type=int)
    msub.add_parser("retry", help="a new test from the missed questions").add_argument("id", type=int)
    pr = sub.add_parser("practice", help="generated problems, checked by code")
    pr.add_argument("words", nargs="*", metavar="TOPIC | link GEN | unlink GEN | gens")
    pr.add_argument("--topic")
    pr.add_argument("--course")


def _model_args(sub) -> None:
    le = sub.add_parser("learn", help="the first message for a LearnHarness session on a topic")
    le.add_argument("topic")
    le.add_argument("--course")
    le.add_argument("--practice", action="store_true", help="ask for practice problems instead of teaching")
    le.add_argument("--copy", action="store_true", help="also copy it to the clipboard")
    lp = sub.add_parser("lh", help="LearnHarness sessions (read only)")
    lsub = lp.add_subparsers(dest="lh_cmd", required=True)
    lsub.add_parser("sync", help="read new sessions and cards")
    lsub.add_parser("ls", help="the sessions read so far")
    lsub.add_parser("install", help="put the pm plugin where LearnHarness finds it")
    lm = lsub.add_parser("map", help="give a session a topic")
    lm.add_argument("chat")
    lm.add_argument("topic", nargs="?")
    lm.add_argument("--course")
    lm.add_argument("--none", action="store_true", help="take its topic away")
    sg = sub.add_parser("suggest", help="the model's suggestions, applied only when you accept one")
    sg.add_argument("action", nargs="?", choices=("accept", "reject"))
    sg.add_argument("id", nargs="?", type=int)
    ag = sub.add_parser("agent", help="background model jobs, under a daily call budget")
    asub = ag.add_subparsers(dest="agent_cmd", required=True)
    aa = asub.add_parser("add", help="queue a job")
    aa.add_argument("kind")
    aa.add_argument("arg", nargs="?", default="")
    asub.add_parser("ls", help="recent jobs and today's budget")
    asub.add_parser("run", help="run queued jobs now").add_argument("--limit", type=_positive)
    tp = sub.add_parser("template", help="formula templates")
    tsub = tp.add_subparsers(dest="template_cmd", required=True)
    tsub.add_parser("check", help="check a template file").add_argument("file")
    tsub.add_parser("dir", help="the templates folder")
    tsub.add_parser("ls", help="the loaded templates")
    tsub.add_parser("draft", help="a model's template drafted from a numeric question").add_argument(
        "question", type=int)
    tsub.add_parser("approve", help="check a draft and put it to use").add_argument("name")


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
    est = args.est or _ask_estimate()
    tid = add_task(conn, args.title, est, now=now, course=args.course, kind=args.kind, repeat=args.repeat, due=args.due,
                   energy="shallow" if args.shallow else "deep", first_step=args.first)
    print(f"added #{tid}")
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
    t = start(conn, args.id, now)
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


def _done_cmd(args, conn, now: datetime) -> int | None:
    t = done(conn, args.id, now)
    print(f"done #{t.id}: {d(t.logged_min)} logged, estimated {d(t.est_min)}")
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


def _backup_cmd(args, conn, now: datetime) -> int | None:
    if args.list:
        found = copies.copies(conn)
        for path in found:
            print(path.name)
        print(f"in {copies.folder(conn)}" if found else "no daily copies yet: pm watch makes one a day (pm watch --install)")
        return 0
    if args.restore:
        kept = copies.restore(conn, args.restore, now)
        print(f"back to {args.restore}. What was there before is in {kept}")
        return 0
    dest = (_full(args.file) if args.file
            else Path(default_path()).parent / "backups" / f"pm-{now:%Y%m%d-%H%M%S}.db")
    backup(conn, dest)
    print(f"saved {dest}")


def _span(first: date, last: date) -> str:
    return f"{first:%a} {first}" + (f" to {last:%a} {last}" if last != first else "")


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


def _card_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.topic, args.course)
    added, _ = cards.add_cards(conn, topic.id, [(args.question, args.answer)], now)
    print(f"added a card to {topic.name}" if added else f"{topic.name} has that card already")


def _import_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.topic, args.course)
    added, skipped = cards.add_cards(conn, topic.id, cards.read_deck(_full(args.file)), now)
    print(f"added {added} {_plural(added, 'card')} to {topic.name}" + (f" ({skipped} already there)" if skipped else ""))


def _phone_cmd(args, conn, now: datetime) -> int | None:
    url = f"http://127.0.0.1:{args.port}"
    if not _ping(url):
        if args.state == "off":
            set_setting(conn, "phone", "off")
            print("phone access is off")
            return 0
        raise ValueError("start the app first: pm ui (or pm ui --install to have it always)")
    if args.state == "off":
        _post(url, "/api/phone", {"on": False})
        print("phone access is off, and phones that were connected have to scan again")
        return 0
    link = _post(url, "/api/phone", {"on": True})["url"]
    print(qr.text(link))
    print(f"\nScan it with your phone's camera, or open {link}\nThe link works once, for ten minutes; the phone stays connected.")
    print("Both have to be on the same Wi-Fi. If the page doesn't open, allow pm (Python) in this computer's firewall.\n"
          "The connection isn't encrypted: use it on a network you trust, not in a café. Turn it off with pm phone off.")


def _doctor_cmd(args, conn, now: datetime) -> int | None:
    _doctor(conn, now)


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


def _show_settings(args, conn, now: datetime) -> int | None:
    current = settings(conn)
    if args.key is not None and args.key not in current:
        raise ValueError(f"unknown setting '{args.key}' (known: {', '.join(current)})")
    for key, value in current.items():
        if args.key in (None, key):
            print(f"{key} = {value}")


def _change_setting(args, conn, now: datetime) -> int | None:
    put_setting(conn, args.key, args.value)
    print(f"{args.key} = {args.value}")
    if args.key == "watch":
        for root in watch_roots(conn):
            if not root.is_dir():
                print(f"note: {root} isn't a folder (yet), so nothing is indexed from it")


def _set_cmd(args, conn, now: datetime) -> int | None:
    return _show_settings(args, conn, now) if args.value is None else _change_setting(args, conn, now)


def _topic_add_cmd(args, conn, now: datetime) -> int | None:
    tid = add_topic(conn, args.name, course=args.course, exam_date=args.exam,
                    weight=args.weight, needs=args.needs)
    print(f"topic #{tid} {args.name}")


def _topic_rename_cmd(args, conn, now: datetime) -> int | None:
    topic = rename_topic(conn, find_topic(conn, args.name, args.course).id, args.new)
    print(f"topic #{topic.id} is now {topic.name}")


def _topic_ls_cmd(args, conn, now: datetime) -> int | None:
    all_topics = topics(conn)
    if not all_topics:
        print("no topics")
    counts = topic_counts(conn, now)
    for topic in all_topics:
        count = counts[topic.id][0]
        line = (f"#{topic.id}  {topic.course or '-'}/{topic.name}"
                f"  exam {topic.exam_date or '-'}  weight {topic.weight:g}"
                f"  mastery {round(mastery(conn, topic.id, now) * 100)}%  items {count}")
        if topic.prereqs:
            names = ", ".join(get_topic(conn, pid).name for pid in topic.prereqs)
            line += f"  needs {names}"
        print(line)


def _topic_file_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.name, args.course)
    try:
        path = Path(args.path).expanduser().resolve()
    except (OSError, RuntimeError) as e:
        raise ValueError(str(e)) from None
    shown = short(str(path))
    if args.rm:
        untrack_file(conn, topic.id, path)
        print(f"stopped tracking {shown} for {topic.name}")
    else:
        if not path.is_file():
            raise ValueError(f"no such file: {shown}")
        n = track_file(conn, topic.id, path)
        print(f"tracking {shown} for {topic.name} "
              + ("(sections unknown)" if n is None else f"({n} {_plural(n, 'section')})"))


def _topic_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "add": _topic_add_cmd,
        "rename": _topic_rename_cmd,
        "ls": _topic_ls_cmd,
        "file": _topic_file_cmd,
    }
    return commands[args.topic_cmd](args, conn, now)


def _study_add_cmd(args, conn, now: datetime) -> int | None:
    path, locator = split_spec(args.spec)
    if args.all:
        if locator is not None:
            raise ValueError("--all takes a file, not file#part")
        if args.prompt is not None:
            raise ValueError("--prompt needs a single item")
        try:
            sections = default_pick(outline(path))
        except (OSError, ValueError) as e:
            raise ValueError(str(e)) from None
        topic = find_topic(conn, args.topic, args.course)
        added, skipped = add_items(
            conn, topic.id, path, [s.locator for s in sections], now=now)
        if not added:
            print("nothing to add")
        else:
            tail = f" ({skipped} already there)" if skipped else ""
            noun = "item" if added == 1 else "items"
            print(f"added {added} {noun} to {topic.name}{tail}")
    else:
        try:
            excerpt(path, locator)
        except (OSError, ValueError) as e:
            raise ValueError(str(e)) from None
        topic = find_topic(conn, args.topic, args.course)
        if has_item(conn, topic.id, path, locator, args.prompt):
            raise ValueError(f"that item is already in {topic.name}")
        item_id = add_item(conn, topic.id, path, locator, now=now, prompt=args.prompt)
        print(f"item #{item_id} added to {topic.name}, due now")


def _study_ls_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.name, args.course)
    found = topic_items(conn, topic.id)
    if not found:
        print(f"no items in {topic.name}")
    for item in found:
        where = item.path.name + (f"#{item.locator}" if item.locator else "")
        print(f"#{item.id}  {item.prompt or where}" + ("  (suspended)" if item.suspended else ""))


def _study_rm_cmd(args, conn, now: datetime) -> int | None:
    if remove_item(conn, args.id):
        print(f"removed item #{args.id}")
    else:
        print(f"item #{args.id} has answers on record, so it is suspended instead"
              f" (pm study resume {args.id})")


def _study_suspend_cmd(args, conn, now: datetime) -> int | None:
    suspend(conn, args.id, args.study_cmd == "suspend")
    print(f"item #{args.id} {'suspended' if args.study_cmd == 'suspend' else 'is back in reviews'}")


def _study_next_cmd(args, conn, now: datetime) -> int | None:
    result = next_topic(conn, now)
    if result is None:
        print("no topics with an upcoming exam")
        return 0
    study_topic, unblocks = result
    line = (f"study next: {study_topic.course or '-'}/{study_topic.name}"
            f"  mastery {round(mastery(conn, study_topic.id, now) * 100)}%")
    if unblocks is not None:
        line += f"  (prerequisite of {unblocks.name})"
    print(line)
    if not studyable(conn, study_topic.id):
        print(f"  nothing in it yet: pm study add FILE --topic {system.quote(study_topic.name)}")
    print("ranking:")
    for pick in rank(conn, now)[:5]:
        print(f"  {pick.topic.course or '-'}/{pick.topic.name}  exam {pick.topic.exam_date}"
              f"  mastery {round(pick.mastery * 100)}%  score {pick.score:.2f}")


def _study_calib_cmd(args, conn, now: datetime) -> int | None:
    cal = calibration(conn)
    if cal.n == 0:
        print("no reviews yet")
        return 0
    sources = calibration_sources(conn)
    what = "answers" if len(sources) > 1 else "reviews"
    print(f"{what} {cal.n}  Brier {cal.brier:.3f}  (0 is perfect, 0.25 is always guessing 50%)")
    for lo, hi, count, mean, recall in cal.bins:
        print(f"  said {lo}-{hi}%: recalled {round(recall * 100)}% of {count}")
    difference = gap(cal)
    if difference > 0.1:
        print(f"you overrate yourself by {round(difference * 100)} points")
    elif difference < -0.1:
        print(f"you underrate yourself by {round(-difference * 100)} points")
    else:
        print("well calibrated")
    if len(sources) > 1:
        print("by source:")
        for name, c in sources:
            print(f"  {name}  {c.n}  Brier {c.brier:.3f}")


def _study_why_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.name, args.course)
    f = facets(conn, topic.id, now)
    print(f"{topic.course or '-'}/{topic.name}  mastery {round(f.mastery * 100)}%")
    if f.total:
        print(f"  coverage {round(f.coverage * 100)}% ({f.covered} of {f.total} sections)")
    else:
        print("  coverage - (no files tracked)")
    for name, part, unit, missing in (
            ("memory", f.memory, "item", "no items yet"),
            ("understanding", f.understanding, "answer", "no checks yet"),
            ("application", f.application, "answer", "no practice yet")):
        if part is None:
            print(f"  {name} - ({missing})")
        else:
            print(f"  {name} {round(part.value * 100)}% ({part.n} {_plural(part.n, unit)})")


def _study_misses_cmd(args, conn, now: datetime) -> int | None:
    found = misses(conn)
    if not found:
        print("no confident mistakes")
        return 0
    for row in found:
        topic = get_topic(conn, row.topic_id) if row.topic_id is not None else None
        where = f"{topic.course or '-'}/{topic.name}" if topic else "-"
        print(f"{row.ts:%Y-%m-%d}  {where}  said {round(row.confidence * 100)}%"
              f"  {row.source}  {short_label(row.label)}")


def _study_ready_cmd(args, conn, now: datetime) -> int | None:
    courses = ready_courses(conn, now)
    if not courses:
        print("no topics with an upcoming exam")
        return 0
    for course, value, exam, n in courses:
        print(f"{course or '-'}  {round(value * 100)}%  next exam {exam}  ({n} {_plural(n, 'topic')})")


def _study_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "add": _study_add_cmd,
        "ls": _study_ls_cmd,
        "rm": _study_rm_cmd,
        "suspend": _study_suspend_cmd,
        "resume": _study_suspend_cmd,
        "next": _study_next_cmd,
        "calib": _study_calib_cmd,
        "why": _study_why_cmd,
        "misses": _study_misses_cmd,
        "ready": _study_ready_cmd,
    }
    return commands[args.study_cmd](args, conn, now)


def _q_add_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.topic, args.course)
    if args.tol is not None and args.number is None:
        raise ValueError("--tol goes with --number")
    if args.correct is not None and args.choice is None:
        raise ValueError("--correct goes with --choice")
    kind, expected = "open", None
    if args.number is not None:
        kind = "number"
        try:
            expected = {"value": float(read_number(args.number)),
                        "tol": float(read_number(args.tol)) if args.tol else 0}
        except OverflowError:
            raise ValueError("that number is too large") from None
    elif args.choice is not None:
        try:
            correct = [int(x) for x in (args.correct or "").replace(" ", "").split(",") if x]
        except ValueError:
            raise ValueError("--correct takes option numbers, like 2 or 1,3") from None
        kind = "choice"
        expected = {"options": [o.strip() for o in args.choice.split(";")], "correct": correct}
    ref = hashlib.sha1(args.prompt.encode()).hexdigest()[:12]
    qid = bank.add_question(conn, origin="manual", ref=ref, prompt=args.prompt, now=now,
                            trust="source", topic_id=topic.id, answer=args.answer, kind=kind,
                            expected=expected, marks=args.marks)
    print(f"question #{qid} added to {topic.name}")


def _q_import_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.topic, args.course)
    path = _full(args.file)
    added, skipped = bank.import_note(conn, path, topic.id, now)
    if not added and not skipped:
        print("no sections with an answer in that file")
    else:
        tail = f" ({skipped} already there)" if skipped else ""
        print(f"added {added} {'question' if added == 1 else 'questions'} to {topic.name}{tail}")


def _q_ls_cmd(args, conn, now: datetime) -> int | None:
    found = bank.questions(conn, course=args.course)
    if not found:
        print("no questions")
    for q in found:
        topic = get_topic(conn, q.topic_id) if q.topic_id is not None else None
        where = f"{topic.course or '-'}/{topic.name}" if topic else "-"
        first = q.prompt.strip().splitlines()[0][:60]
        print(f"#{q.id}  {where}  {q.trust}  {q.kind}  {_marks(q.marks)}  {first}")


def _q_retire_cmd(args, conn, now: datetime) -> int | None:
    bank.retire(conn, args.id, " ".join(args.reason))
    print(f"retired #{args.id}")


def _q_restore_cmd(args, conn, now: datetime) -> int | None:
    bank.restore(conn, args.id)
    print(f"restored #{args.id}")


def _q_review_cmd(args, conn, now: datetime) -> int | None:
    found = bank.to_check(conn)
    if not found:
        print("no questions need a look")
        return 0
    for q, s in found:
        tries = "1 try" if s.attempts == 1 else f"{s.attempts} tries"
        print(f"#{q.id}  {', '.join(s.flags)}  {q.trust}  {tries}, mean {round(s.mean * 100)}%"
              f"  {q.prompt.splitlines()[0][:80]}")
    print("retire one with: pm q retire ID reason")


def _q_vary_cmd(args, conn, now: datetime) -> int | None:
    added, dropped = variants.make(conn, args.id, now, lambda prompt: llm_ask(conn, prompt),
                                   min(args.n, 10))
    print(f"{added} {_plural(added, 'variant')} of #{args.id} added, {dropped} dropped")


def _q_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "add": _q_add_cmd,
        "import": _q_import_cmd,
        "ls": _q_ls_cmd,
        "retire": _q_retire_cmd,
        "restore": _q_restore_cmd,
        "review": _q_review_cmd,
        "vary": _q_vary_cmd,
    }
    return commands[args.q_cmd](args, conn, now)


def _paper_add_cmd(args, conn, now: datetime) -> int | None:
    path = _full(args.file) if args.file else None
    pid = bank.add_paper(conn, args.course, args.title, now, path=path, minutes=args.minutes)
    print(f"paper #{pid} {args.title.strip()}")


def _paper_draft_cmd(args, conn, now: datetime) -> int | None:
    sys.stdout.write(drafts.paper_outline(conn, args.id, lambda prompt: llm_ask(conn, prompt)))
    print("review this list before importing it: marks and topics are the model's guesses",
          file=sys.stderr)


def _paper_import_cmd(args, conn, now: datetime) -> int | None:
    added, skipped, errors = bank.import_paper(conn, args.id, _read_lines(args.file), now)
    tail = f" ({skipped} already there)" if skipped else ""
    print(f"added {added} {'question' if added == 1 else 'questions'}{tail}")
    for line in errors:
        print(line)
    return 1 if errors else 0


def _paper_ls_cmd(args, conn, now: datetime) -> int | None:
    found = bank.papers(conn)
    if not found:
        print("no papers")
    for paper in found:
        n = len(bank.questions(conn, paper_id=paper.id))
        print(f"#{paper.id}  {paper.course}  {paper.title}  {n} {'question' if n == 1 else 'questions'}"
              f"  {d(paper.minutes) if paper.minutes else '-'}")


def _paper_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "add": _paper_add_cmd,
        "draft": _paper_draft_cmd,
        "import": _paper_import_cmd,
        "ls": _paper_ls_cmd,
    }
    return commands[args.paper_cmd](args, conn, now)


def _mock_new_cmd(args, conn, now: datetime) -> int | None:
    if args.paper is None and not args.course:
        raise ValueError("give --course or --paper")
    mid = mock.build(conn, args.course, now, random.Random(now.isoformat()), n=args.n,
                     minutes=args.minutes, paper_id=args.paper)
    _made(conn, mid)


def _mock_take_cmd(args, conn, now: datetime) -> int | None:
    mid = args.id if args.id is not None else mock.in_progress(conn)
    if mid is None:
        raise ValueError("no test in progress (pm mock ls)")
    return _take(conn, mid, now)


def _mock_ls_cmd(args, conn, now: datetime) -> int | None:
    found = mock.mocks(conn)
    if not found:
        print("no tests")
    for m in found:
        print(_mock_line(conn, m))


def _mock_show_cmd(args, conn, now: datetime) -> int | None:
    _mock_show(conn, args.id)


def _mock_retry_cmd(args, conn, now: datetime) -> int | None:
    _made(conn, mock.retry(conn, args.id, now, random.Random(now.isoformat())))


def _mock_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "new": _mock_new_cmd,
        "take": _mock_take_cmd,
        "ls": _mock_ls_cmd,
        "show": _mock_show_cmd,
        "retry": _mock_retry_cmd,
    }
    return commands[args.mock_cmd](args, conn, now)


def _practice_cmd(args, conn, now: datetime) -> int | None:
    words = args.words
    if words and words[0] in ("link", "unlink"):
        if len(words) != 2 or not args.topic:
            raise ValueError(f"usage: pm practice {words[0]} GEN --topic TOPIC [--course C]")
        topic = find_topic(conn, args.topic, args.course)
        if words[0] == "link":
            practice.link(conn, topic.id, words[1])
            print(f"linked {words[1]} to {_where(topic)}")
        else:
            practice.unlink(conn, topic.id, words[1])
            print(f"unlinked {words[1]} from {_where(topic)}")
    elif words == ["gens"]:
        errors = templates.sync(conn)
        pairs = practice.linked(conn)
        for gen_id in generators.ids():
            g = generators.info(gen_id)
            to = [_where(get_topic(conn, t)) for t, g2 in pairs if g2 == gen_id]
            print(f"{gen_id}  {g.TITLE}  {', '.join(g.VARIANTS)}" + (f"  → {', '.join(to)}" if to else ""))
        for line in errors:
            print(line)
    elif len(words) > 1 or args.topic:
        raise ValueError("usage: pm practice [TOPIC] [--course C]")
    else:
        topic_id = find_topic(conn, words[0], args.course).id if words else None
        return _practise(conn, now, topic_id)


def _suggest_cmd(args, conn, now: datetime) -> int | None:
    if (args.action is None) != (args.id is None):
        raise ValueError("usage: pm suggest [accept|reject ID]")
    if args.action == "accept":
        print(f"done: {suggest.accept(conn, args.id)}")
    elif args.action == "reject":
        suggest.reject(conn, args.id)
        print(f"rejected #{args.id}")
    else:
        found = suggest.open_suggestions(conn)
        if not found:
            print("no suggestions")
        for s in found:
            print(f"#{s.id}  {s.text}")


def _agent_add_cmd(args, conn, now: datetime) -> int | None:
    print(f"queued {args.kind} #{agent.enqueue(conn, args.kind, args.arg, now)}")


def _agent_ls_cmd(args, conn, now: datetime) -> int | None:
    found = agent.jobs(conn)
    if not found:
        print("no jobs")
    for j in found:
        line = f"#{j.id}  {j.kind}{'  ' + j.arg if j.arg else ''}  {j.status}  {j.calls} {_plural(j.calls, 'call')}"
        print(line + (f"  {j.result}" if j.result and j.status != "queued" else ""))
    print(f"budget: {agent.spent(conn, now)} of {agent.budget(conn)} calls used today")


def _agent_run_cmd(args, conn, now: datetime) -> int | None:
    if not agent.queued(conn):
        print("nothing queued")
    elif agent.budget_left(conn, now) <= 0:
        print("no budget left today (pm set agent_daily_calls N)")
    else:
        for line in agent.run(conn, now, lambda prompt: llm_ask(conn, prompt), args.limit):
            print(line)


def _agent_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "add": _agent_add_cmd,
        "ls": _agent_ls_cmd,
        "run": _agent_run_cmd,
    }
    return commands[args.agent_cmd](args, conn, now)


def _learn_cmd(args, conn, now: datetime) -> int | None:
    text = lh.opening(conn, find_topic(conn, args.topic, args.course).id, now, args.practice)
    print(text)
    if args.copy:
        print("copied" if system.copy(text) else "no clipboard tool found (wl-copy or xclip)")


def _lh_sync_cmd(args, conn, now: datetime) -> int | None:
    out = lh.sync(conn, now)
    if out.changed or not out.skipped:
        print(lh.summary_line(out))
    for line in out.skipped:
        print(line)


def _lh_ls_cmd(args, conn, now: datetime) -> int | None:
    found = lh.sessions(conn)
    if not found:
        print("no LearnHarness sessions (pm lh sync)")
        return 0
    for s in found:
        where = _where(get_topic(conn, s.topic_id)) if s.topic_id is not None else "-"
        when = f"{s.updated:%Y-%m-%d}" if s.updated else "-"
        print(f"{s.chat_id}  {s.kind}  {where}  {s.minutes}m  {when}  {s.error or s.title}")


def _lh_install_cmd(args, conn, now: datetime) -> int | None:
    folder, replaced = lh.install_plugin(conn)
    print(f"{'updated' if replaced else 'installed'} the pm plugin in {system.short(folder)}")
    print("enable it in LearnHarness: Settings → Community plugins → pm planner bridge,"
          " then restart LearnHarness")
    print("it needs pm ui running: pm ui --install")


def _lh_map_cmd(args, conn, now: datetime) -> int | None:
    if args.none == bool(args.topic):
        raise ValueError("usage: pm lh map CHAT TOPIC [--course C] | pm lh map CHAT --none")
    if args.none:
        lh.map_session(conn, args.chat, None)
        print(f"unmapped {args.chat}")
    else:
        topic = find_topic(conn, args.topic, args.course)
        lh.map_session(conn, args.chat, topic.id)
        print(f"mapped {args.chat} to {_where(topic)}")


def _lh_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "sync": _lh_sync_cmd,
        "ls": _lh_ls_cmd,
        "install": _lh_install_cmd,
        "map": _lh_map_cmd,
    }
    return commands[args.lh_cmd](args, conn, now)


def _template_cmd(args, conn, now: datetime) -> int | None:
    match args.template_cmd:
        case "check":
            print(templates.check_file(_full(args.file)))
        case "dir":
            folder = templates.folder_of(conn)
            if folder is None:
                raise ValueError("the database is in memory, so there is no templates folder")
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                raise ValueError(str(e)) from None
            print(folder)
        case "draft":
            templates.sync(conn)
            text = drafts.template(conn, args.question, lambda prompt: llm_ask(conn, prompt))
            path = drafts.save_template(conn, text)
            print(f"drafted t:{path.stem} in {system.short(path)}")
            print(f"read it, then: pm template approve {path.stem}")
        case "approve":
            path = drafts.approve_template(conn, args.name)
            print(f"approved t:{templates.parse(path.read_text(encoding='utf-8')).id}")
        case "ls":
            errors = templates.sync(conn)
            loaded = [g for g in generators.ids() if g.startswith("t:")]
            if not loaded and not errors:
                print(f"no templates in {templates.folder_of(conn)}")
            for gen_id in loaded:
                g = generators.info(gen_id)
                print(f"{gen_id}  {g.TITLE}  v{g.VERSION}")
            for line in errors:
                print(line)


def _review_cmd(args, conn, now: datetime) -> int | None:
    cap = new_cap(conn)
    due = queue(conn, now, cap)[:args.limit]
    if not due:
        print("nothing due")
        return 0
    reviewed = 0
    for k, item in enumerate(due, 1):
        topic = get_topic(conn, item.topic_id)
        if item.prompt:
            description = item.prompt
        else:
            description = f"recall: {item.path.name}"
            if item.locator:
                description += f"#{item.locator}"
        print(f"[{k}/{len(due)}] {topic.course or '-'}/{topic.name}: {description}")
        confidence = _ask_confidence()
        if confidence is None:
            break
        try:
            print(excerpt(item.path, item.locator))
        except (OSError, ValueError) as e:
            print(f"can't show excerpt: {e}")
        grade = _ask_grade()
        if grade is None:
            break
        next_due = record_review(conn, item.id, grade, confidence, _now())
        print(f"next review {next_due:%Y-%m-%d %H:%M}")
        reviewed += 1
    print(f"reviewed {reviewed}")
    if not queue(conn, now, cap):
        waiting = held(conn, now, cap)
        if waiting:
            print(f"{waiting} new {'item waits' if waiting == 1 else 'items wait'}"
                  " for another day (pm set new_per_day)")


def _spot_cmd(args, conn, now: datetime) -> int | None:
    if args.make is not None:
        ids = spot.candidates(conn, args.make)
        if not ids:
            print("nothing to make cards from (review some text items first)")
            return 0

        def model(prompt: str) -> str:
            try:
                return llm_ask(conn, prompt)
            except ValueError as e:
                raise _ModelError(str(e)) from None

        made, skipped = 0, []
        for item_id in ids:
            try:
                spot.make(conn, item_id, now, model)
                made += 1
            except _ModelError as e:
                if not made and not skipped:
                    raise ValueError(str(e)) from None
                skipped.append(f"stopped: {e}")
                break
            except (LookupError, ValueError) as e:
                skipped.append(f"skipped #{item_id}: {e}")
        print(f"made {made} {'card' if made == 1 else 'cards'}")
        for line in skipped:
            print(line)
        return 0
    cards = spot.pending(conn)
    if not cards:
        print("no spot cards (pm spot --make 3)")
        return 0
    answered = 0
    for k, card in enumerate(cards, 1):
        item = get_item(conn, card.item_id)
        topic = get_topic(conn, item.topic_id)
        label = item.prompt or (f"{item.path.name}#{item.locator}" if item.locator
                                else item.path.name)
        print(f"[{k}/{len(cards)}] {topic.course or '-'}/{topic.name}: {label}")
        lines = card.mutated.split("\n")
        width = len(str(len(lines)))
        for n, text in enumerate(lines, 1):
            print(f"  {n:>{width}}  {text}")
        confidence = _ask_confidence()
        if confidence is None:
            break
        picked = _ask_line(len(lines))
        if picked is None:
            break
        right = spot.answer(conn, card.id, picked, confidence, now)
        print(f"right: line {card.line}" if right else f"wrong: it was line {card.line}")
        print(f"was:   {card.original.split(chr(10))[card.line - 1]}")
        print(f"shown: {lines[card.line - 1]}")
        answered += 1
    print(f"answered {answered}")


def _run_cmd(args, conn, now: datetime) -> int | None:
    argv = list(args.argv)
    if argv and argv[0] == "--":
        argv.pop(0)
    if not argv:
        raise ValueError("give a command, like pm run -- make test")
    cwd = Path.cwd()
    snap = snapshot(cwd)
    t0 = time.monotonic()
    try:
        code = subprocess.run(system.program(argv)).returncode
    except (FileNotFoundError, PermissionError):
        if system.windows() and argv[0].lower() in ("dir", "echo", "type", "copy", "del", "set", "call"):
            raise ValueError(f"{argv[0]} is part of the shell: pm run -- cmd /c {argv[0]} …") from None
        raise ValueError(f"command not found: {argv[0]}") from None
    except KeyboardInterrupt:
        return 130
    try:
        episode = record_run(conn, shlex.join(argv), str(cwd), now, time.monotonic() - t0,
                             system.crash_code(code), snap, running_task_id(conn),
                             differ=lambda a, b: diff(cwd, a, b))
    except (sqlite3.Error, ValueError, MemoryError) as e:  # the command's own exit code must survive
        print(f"pm: run not logged: {e}", file=sys.stderr)
        return code
    if episode is not None:
        lost = d(round((episode.lost_s or 0) / 60))
        if episode.tags:
            tail = f"[{', '.join(episode.tags)}]"
        else:
            tail = f"(tag it: pm bug {episode.id} <tag>)"
        print(f"pm: fixed bug #{episode.id} after {_fails(episode.fails)},"
              f" {lost} lost {tail}", file=sys.stderr)
    if system.windows():
        return code - 2**32 if code >= 2**31 else code  # the same bits, in the range exit() takes
    return code if code >= 0 else 128 - code


def _bugs_cmd(args, conn, now: datetime) -> int | None:
    s = summary(conn, now.date())
    if s.fixed == s.open == s.abandoned == 0:
        print("no bugs yet")
        return 0
    print(f"episodes {s.fixed + s.open + s.abandoned}: {s.fixed} fixed, {s.open} open,"
          f" {s.abandoned} abandoned  lost {d(round(s.lost_s / 60))}")
    tag_parts = [f"{tag} {n}" for tag, n in s.tags]
    if s.untagged:
        tag_parts.append(f"untagged {s.untagged}")
    if tag_parts:
        print(f"tags: {', '.join(tag_parts)}")
    if s.bursts:
        print(f"burst: {', '.join(f'{tag} {n}' for tag, n in s.bursts)} in 7 days")
    print("recent:")
    for ep in bug_episodes(conn):
        line = f"  #{ep.id}  {ep.status:<5}  {ep.cmd}  {_fails(ep.fails)}"
        if ep.lost_s is not None:
            line += f"  lost {d(round(ep.lost_s / 60))}"
        if ep.tags:
            line += f"  [{', '.join(ep.tags)}]"
        print(line + f"  {short(ep.cwd)}")


def _bug_cmd(args, conn, now: datetime) -> int | None:
    ep = get_episode(conn, args.id)
    if args.tags:
        tags = set_tags(conn, ep.id, [] if args.tags == ["none"] else args.tags)
        print(f"#{ep.id} tags: {', '.join(tags) if tags else 'none'}")
    else:
        print(f"#{ep.id} {ep.status}  {ep.cmd}  {short(ep.cwd)}")
        line = f"opened {ep.opened:%Y-%m-%d %H:%M}"
        if ep.closed:
            line += f"  closed {ep.closed:%Y-%m-%d %H:%M}"
        line += f"  {_fails(ep.fails)}"
        if ep.lost_s is not None:
            line += f"  lost {d(round(ep.lost_s / 60))}"
        print(line)
        print(f"tags: {', '.join(ep.tags) if ep.tags else 'none'}")
        print()
        print(ep.diff if ep.diff else "no diff (not a git repo, or not fixed)")


def _stats_cmd(args, conn, now: datetime) -> int | None:
    data = summary_now(conn, now)
    if not args.push:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    url = get_setting(conn, "notes_url", DEFAULTS["notes_url"])
    netrc_path = _netrc_path()
    sent = push(data, url, netrc_path)
    host = urlsplit(url).hostname or url
    print(f"pushed {max(1, round(sent / 1024))} KB to {host}")


def _versus_cmd(args, conn, now: datetime) -> int | None:
    url = get_setting(conn, "versus_url", DEFAULTS["versus_url"])
    if not url:
        print("versus is off: pm set versus_url https://the-scoreboard-site")
        return 0
    if args.sync:
        versus.sync(conn, now, url, _netrc_path())
    b = versus.cached(conn, now.date())
    if b is None:
        print("no scoreboard yet: pm versus --sync")
        return 0
    for line in versus.text(b):
        print(line)


def _inbox_cmd(args, conn, now: datetime) -> int | None:
    url = get_setting(conn, "notes_url", DEFAULTS["notes_url"])
    netrc_path = _netrc_path()
    lines = apply_inbox(conn, fetch_inbox(url, netrc_path), now)
    for line in lines:
        print(line)
    if BUSY in lines:  # what was applied is marked unpushed; the next run pushes it
        return 0
    if get_setting(conn, UNPUSHED, "") != "1":
        print("inbox empty")
        return 0
    sent = push(summary_now(conn, now), url, netrc_path)
    set_setting(conn, UNPUSHED, "")
    print(f"pushed {max(1, round(sent / 1024))} KB")


def _find_cmd(args, conn, now: datetime) -> int | None:
    hits = find_files(conn, " ".join(args.words), args.course)
    if not hits:
        print("no matches")
    for hit in hits:
        print(f"{short(hit.path)}  [{hit.course or '-'}]")
        print(f"    {' '.join(hit.snippet.split())}")  # PDFs keep their line breaks; one line reads better


def _watch_cmd(args, conn, now: datetime) -> int | None:
    if args.install:
        for line in service.install("pm-watch"):
            print(line)
    elif args.once:
        lines, _ = tick(conn, now, None, _netrc_path())
        for line in lines:
            print(line)
        if not lines:
            print("nothing new")
    else:
        return loop(default_path(), _netrc_path())


def _ui_cmd(args, conn, now: datetime) -> int | None:
    if args.install:
        for line in service.install("pm-ui"):
            print(line)
        return 0
    url = f"http://127.0.0.1:{args.port}"

    def show(link: str) -> None:
        if not args.no_open and webbrowser.open(link):
            return
        if interactive():  # never into a service's log
            print(f"open {link}\n(that link works once; the browser that opened it stays connected)", flush=True)

    def ready(link: str) -> None:
        print(f"pm ui on {url}", flush=True)
        show(link)

    try:
        return serve(default_path(), args.port, _now, ready)
    except OSError:
        if _ping(url):
            print(f"pm ui is already running: {url}")
            show(_link(url))
            return 0
        raise ValueError(f"port {args.port} is in use; try pm ui --port {args.port + 1}") from None


def _setup_cmd(args, conn, now: datetime) -> int | None:
    if not args.yes and not interactive():
        raise ValueError("pm setup asks questions, so run it in a terminal, or use pm setup --yes")
    Setup(conn, yes=args.yes, netrc_path=_netrc_path()).run()


def _login_cmd(args, conn, now: datetime) -> int | None:
    url = args.url or get_setting(conn, "notes_url", "")
    if not url:
        raise ValueError("give the site's address: pm login https://your-site.pages.dev")
    sites.host_of(url)
    hub = get_setting(conn, "versus_url", "").rstrip("/") == url.rstrip("/") != get_setting(conn, "notes_url", "").rstrip("/")
    try:
        Setup(conn, netrc_path=_netrc_path()).login(url, scoreboard=hub)
    except Stopped:
        print()
        return 1


def _service_cmd(args, conn, now: datetime) -> int | None:
    for name in [f"pm-{args.which}"] if args.which else list(service.UNITS):
        _service(conn, now, args.action, name)


def _llm_cmd(args, conn, now: datetime) -> int | None:
    print(llm_ask(conn, " ".join(args.words)))


GROUPS = (
    ("Every day", "today add start stop done ls"),
    ("Tasks", "edit log time drop undo reopen link calendar"),
    ("The plan", "risk bias energy off set"),
    ("Studying", "topic study card import review spot"),
    ("The app and the background", "ui phone watch service"),
    ("Setting up and your data", "setup doctor login backup help"),
    ("Exams and practice", "q paper mock practice template"),
    ("Code", "run bugs bug find"),
    ("Notes site and friends", "stats inbox versus"),
    ("Models and LearnHarness", "llm suggest agent learn lh"),
)
ALIASES = {"delete": "drop", "rm": "drop", "remove": "drop", "list": "ls", "tasks": "ls", "finish": "done", "finished": "done",
           "new": "add", "plan": "today", "next": "today", "settings": "set", "config": "set", "cal": "calendar", "anki": "import",
           "cards": "card", "app": "ui", "web": "ui", "open": "ui", "holiday": "off", "vacation": "off"}


def _overview() -> str:
    sub = next(a for a in _parser()._actions if isinstance(a, argparse._SubParsersAction))
    what = {a.dest: a.help for a in sub._choices_actions}
    lines = ["pm: a planner that learns how long things really take", ""]
    for title, names in GROUPS:
        lines.append(title)
        lines += [f"  {name:<10} {what[name]}" for name in names.split()]
        lines.append("")
    lines += ["Start here:  pm add \"physics lab\" --est 3h --due fri      then  pm start 1  and  pm done 1",
              "One command: pm help add          Everything in the browser: pm ui"]
    return "\n".join(lines)


def _help_cmd(args, conn, now: datetime) -> int | None:
    if not args.command:
        print(_overview())
        return 0
    name = ALIASES.get(args.command, args.command)
    if name not in COMMANDS:
        raise ValueError(_unknown(args.command))
    _parser().parse_args([name, "--help"])


def _unknown(word: str) -> str:
    near = difflib.get_close_matches(word, [*COMMANDS, *ALIASES], 3, 0.6)
    near.sort(key=lambda name: sorted(name) != sorted(word))  # swapped letters are the likeliest slip: strat is start, not stats
    return f"there is no pm {word}" + (f": did you mean pm {ALIASES.get(near[0], near[0])}?" if near else "") + " (pm help lists them all)"


COMMANDS = {
    "undo": _undo_cmd,
    "off": _off_cmd,
    "calendar": _calendar_cmd,
    "card": _card_cmd,
    "import": _import_cmd,
    "phone": _phone_cmd,
    "help": _help_cmd,
    "add": _add_cmd,
    "edit": _edit_cmd,
    "link": _link_cmd,
    "drop": _drop_cmd,
    "start": _start_cmd,
    "stop": _stop_cmd,
    "log": _log_cmd,
    "done": _done_cmd,
    "time": _time_cmd,
    "ls": _ls_cmd,
    "reopen": _reopen_cmd,
    "backup": _backup_cmd,
    "doctor": _doctor_cmd,
    "risk": _risk_cmd,
    "bias": _bias_cmd,
    "energy": _energy_cmd,
    "today": _today_cmd,
    "set": _set_cmd,
    "topic": _topic_cmd,
    "study": _study_cmd,
    "q": _q_cmd,
    "paper": _paper_cmd,
    "mock": _mock_cmd,
    "practice": _practice_cmd,
    "suggest": _suggest_cmd,
    "agent": _agent_cmd,
    "learn": _learn_cmd,
    "lh": _lh_cmd,
    "template": _template_cmd,
    "review": _review_cmd,
    "spot": _spot_cmd,
    "run": _run_cmd,
    "bugs": _bugs_cmd,
    "bug": _bug_cmd,
    "stats": _stats_cmd,
    "versus": _versus_cmd,
    "inbox": _inbox_cmd,
    "find": _find_cmd,
    "watch": _watch_cmd,
    "ui": _ui_cmd,
    "setup": _setup_cmd,
    "login": _login_cmd,
    "service": _service_cmd,
    "llm": _llm_cmd,
}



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


def _daemon_state(conn, now: datetime) -> tuple[str, str]:
    """("running" | "stopped" | "never", when it was last seen)."""
    seen = get_setting(conn, SEEN, "")
    try:
        ago = now - datetime.fromisoformat(seen) if seen else None
    except ValueError:
        ago = None
    if ago is None:
        return "never", ""
    return ("running" if timedelta(0) <= ago < timedelta(minutes=3) else "stopped"), seen.replace("T", " ")


def _forget_daemon(conn, now: datetime, name: str) -> None:
    """Stopped on purpose just now: its last tick shouldn't still read as running for minutes."""
    if name == "pm-watch" and get_setting(conn, SEEN, ""):
        set_setting(conn, SEEN, (now - timedelta(minutes=3)).isoformat(timespec="seconds"))


def _service(conn, now: datetime, action: str, name: str) -> None:
    there = service.installed(name)
    if action == "install":
        for line in service.install(name):
            print(line)
    elif action == "status":
        running = _ping(f"http://127.0.0.1:{PORT}") if name == "pm-ui" else _daemon_state(conn, now)[0] == "running"
        print(f"{name:<9} {'running' if running else 'not running'}, "
              + ("starts at login" if there else "doesn't start at login"))
    elif not there:
        print(f"{name} isn't installed: pm service install {name.removeprefix('pm-')}")
    elif action == "remove":
        service.uninstall(name)
        _forget_daemon(conn, now, name)
        print(f"removed {name}")
    else:
        done_it = service.stop(name) if action == "stop" else service.start(name)  # start also restarts
        verb = {"start": "started", "restart": "restarted", "stop": "stopped"}[action]
        if not done_it:
            raise ValueError(f"couldn't {action} {name}")
        if action == "stop":
            _forget_daemon(conn, now, name)
        print(f"{verb} {name}")


def _public_notes(conn) -> str | None:
    """The public GitHub repo that notes_dir is in, if it is in one. Asks GitHub, which has the repo already."""
    folder = get_setting(conn, "notes_dir", "")
    if not folder:
        return None
    try:
        origin = subprocess.run(["git", "-C", str(Path(folder).expanduser()), "remote", "get-url", "origin"], capture_output=True,
                                text=True, timeout=5, **system.QUIET).stdout.strip()
        found = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", origin)
        if found is None:
            return None
        with urlopen(f"https://api.github.com/repos/{found[1]}", timeout=5) as response:  # a private one is a 404
            return found[1] if json.loads(response.read()).get("private") is False else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _doctor(conn, now: datetime) -> None:
    path = default_path()
    size = f"{path.stat().st_size / 1e6:.1f} MB" if path.is_file() else "new"
    print(f"database    {path}  ({size})")
    state, seen = _daemon_state(conn, now)
    if state == "never":
        print("daemon      never ran: pm service install watch")
    elif state == "running":
        print("daemon      running")
    else:
        print(f"daemon      not running, last seen {seen}: pm service install watch")
    for root in watch_roots(conn):
        print(f"watching    {root}" + ("" if root.is_dir() else "  (not a folder)"))
    try:
        argv = llm_command(conn)
    except ValueError as e:
        print(f"model       llm_cmd can't be read: {e}")
    else:
        if argv is None:
            print("model       not set (optional): pm set llm_cmd 'COMMAND'")
        else:
            print(f"model       {argv[0]}" + ("" if system.which(argv[0]) else "  (not found on PATH)"))
    budget = get_setting(conn, "agent_daily_calls", "0")
    print(f"model jobs  {'off' if budget == '0' else budget + ' calls a day'}")
    print(f"notes site  {get_setting(conn, 'notes_url', '') or 'not set (optional): pm set notes_url URL'}")
    if repo := _public_notes(conn):
        print(f"            careful: your notes are in {repo}, which everyone can read on GitHub (notes-site/README.md says how to make it private)")
    print(f"learnharness  {lh.data_dir(conn) or 'not found (optional): pm set lh_dir FOLDER'}")
    for tool in tools.tools():
        there = system.which(tool.name) is not None
        print(f"{'ok     ' if there else 'missing'}     {tool.name}: {tool.use}")
        if not there and (command := tools.install_command(tool)):
            print(f"            install it: {command}")
    print("still stuck?  https://github.com/Krishnasai2008/prod-max/issues/new/choose")


def main(argv: list[str] | None = None) -> int:
    words = sys.argv[1:] if argv is None else argv
    system.log_output("pm-" + (words[0] if words and words[0].isalpha() else "cli"))
    system.utf8_output()
    words = list(words)
    if words and words[0] in ("-h", "--help"):
        words[0] = "help"
    if words and not words[0].startswith("-"):
        words[0] = ALIASES.get(words[0], words[0])
        if words[0] not in COMMANDS:
            print(f"error: {_unknown(words[0])}", file=sys.stderr)
            return 2
    args = _parser().parse_args(words)
    if args.cmd is None:
        args.cmd = "today"
    try:
        conn = connect(default_path())
    except (ValueError, OSError, sqlite3.Error) as e:
        print(f"error: can't open the database {default_path()}: {e}" if not isinstance(e, ValueError) else f"error: {e}", file=sys.stderr)
        return 1
    try:
        return COMMANDS[args.cmd](args, conn, _now()) or 0
    except (LookupError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except sqlite3.OperationalError as e:
        if "locked" not in str(e) and "busy" not in str(e):
            raise
        print("error: the database is busy (another pm is writing), try again", file=sys.stderr)
        return 1
    finally:
        conn.close()
