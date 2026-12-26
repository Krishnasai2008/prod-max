"""The JSON API behind pm ui: one request in, one status and body out. No SQL, no clock."""
import dataclasses
import random
from datetime import date, datetime

from pm import accuracy, bank, feeds, lh, mock, spot, suggest, tutor
from pm.api.common import Raw, _day, _int, _number, _task_id, _text
from pm.api.exams import (
    _exam, _mock_json, _mock_new, _mock_save, _practice, _practice_answer, _practice_link, _practice_next, _question_import,
    _question_page, _vary,
)
from pm.api.plan import (
    _accuracy, _calendar_add, _calendar_read, _calendar_sync, _calendars, _days_off, _export, _forecast, _guide, _risk, _stats, _week,
)
from pm.api.setup import _check, _login, _settings
from pm.api.study import (
    _card_add, _deck_add, _deck_read, _excerpt, _items_add, _outline, _page, _review, _review_next, _spot_answer, _spot_make,
    _spot_next, _study, _suspend, _topic_add, _topic_edit, _topic_file,
)
from pm.api.tasks import (
    _add, _done, _edit, _finished, _link_json, _log, _start, _stop, _time, _time_set, _took, _untimed,
)
from pm.api.learn import CHAT_ID, _chat, _lh, _lh_map, _lh_opening, _lh_state, _topic_query, _tutor, _tutor_questions, _tutor_search
from pm.api.work import _bug, _bug_tags, _bugs, _files, _versus, _versus_sync
from pm.db import DEFAULTS, extras, get_setting, put_setting, set_setting
from pm.energy import suggest as suggest_peak
from pm.files import open_file, reveal
from pm.links import add_link, drop_link, links, open_link
from pm.llm import available as llm_available
from pm.risk import LEARNED, day as risk_day
from pm.study import new_cap, queue, topics
from pm.tasks import (
    closed_tasks, doubtful_tasks, drop_session, drop_task, finished_ratios, finished_tasks, last_note, rate_session, reopen,
    running_session, unrated,
)
from pm.today import plan_day
from pm.week import back_on

OPERATIONS = ("edit", "start", "log", "done", "drop", "reopen")


def state(conn, now: datetime) -> dict:
    conn.execute("BEGIN")
    try:
        tasks, post, risks, crunch = _forecast(conn, now)
        by_id = {r.task_id: r for r in risks}
        peak = get_setting(conn, "peak", DEFAULTS["peak"])
        today = risk_day(conn, now)
        plan = plan_day(tasks, by_id, post, today.left)
        session = running_session(conn)
        running = None
        if session is not None:
            task_id, began = session
            running = {"task_id": task_id, "start": began.isoformat(timespec="seconds"),
                       "elapsed_s": int((now - began).total_seconds())}
        finished = finished_tasks(conn)
        doubtful = doubtful_tasks(conn)
        return {
            "now": now.isoformat(timespec="seconds"),
            "fresh": not (tasks or closed_tasks(conn, 1) or topics(conn)),
            "running": running,
            "tasks": [
                {
                    "id": t.id, "title": t.title, "course": t.course, "kind": t.kind,
                    "est_min": t.est_min, "due": t.due.isoformat() if t.due else None,
                    "energy": t.energy, "first_step": t.first_step, "logged_min": t.logged_min,
                    "running": t.running, "note": last_note(conn, t.id),
                    "p_late": by_id[t.id].p_late if t.id in by_id else None,
                    "start_by": by_id[t.id].start_by.isoformat() if t.id in by_id else None,
                    "behind": by_id[t.id].behind if t.id in by_id else None,
                    "doubtful": t.id in doubtful,
                    "repeat": t.repeat,
                    "links": [_link_json(link) for link in links(conn, t.id)],
                }
                for t in sorted(tasks, key=lambda t: (t.due or date.max, t.id))
            ],
            "today": {
                "cap_min": today.cap,
                "worked_min": today.worked,
                "review_min": today.reviews,
                "left_min": today.left,
                "peak": peak,
                "plan": [{"task_id": t.id, "minutes": minutes} for t, minutes in plan],
                "unrated": unrated(conn, now),
                "peak_hint": hint if (hint := suggest_peak(conn)) != peak else None,
            },
            "crunch": crunch,
            "learning": {"done": len(finished_ratios(conn)), "need": LEARNED},
            "reviews_due": len(queue(conn, now, new_cap(conn))),
            "new_per_day": new_cap(conn),
            "courses": sorted({t.course for t in tasks + finished if t.course}),
            "kinds": sorted({t.kind for t in tasks + finished if t.kind}),
            "llm": llm_available(conn),
            "extras": extras(conn),
            "spots": len(spot.pending(conn)),
            "exam": {"open": mock.in_progress(conn)},
            "lh": _lh_state(conn, now),
            "tutor": _tutor(conn, now),
            "guide": _guide(conn),
            "untimed": _untimed(conn, now),
            "notices": feeds.notices(conn),
            "calendar_new": len(feeds.waiting(conn, now.date())),
            "demo": get_setting(conn, "demo", "") == "on",
        }
    finally:
        if conn.in_transaction:
            conn.rollback()


def _allowed(parts: list[str]) -> str | None:
    match parts:
        case (["api", "ping"] | ["api", "state"] | ["api", "finished"] | ["api", "risk"]
              | ["api", "stats"] | ["api", "bugs"] | ["api", "accuracy"] | ["api", "week"] | ["api", "calendars"]
              | ["api", "deadlines.ics"]):
            return "GET"
        case ["api", "notices", "clear"] | ["api", "guide", "close"] | ["api", "calendars", "sync"]:
            return "POST"
        case ["api", "calendars", feed_id, "drop"]:
            return "POST" if feed_id.isdigit() else None
        case ["api", "study"] | ["api", "review", "next"] | ["api", "outline"]:
            return "GET"
        case ["api", "items", item_id, "excerpt"] | ["api", "items", item_id, "page.png"]:
            return "GET" if item_id.isdigit() else None
        case ["api", "items", item_id, "review"] | ["api", "items", item_id, "suspend"]:
            return "POST" if item_id.isdigit() else None
        case ["api", "bugs", bug_id]:
            return "GET" if bug_id.isascii() and bug_id.isdigit() else None
        case ["api", "bugs", bug_id, "tags"]:
            return "POST" if bug_id.isascii() and bug_id.isdigit() else None
        case ["api", "files"]:
            return "GET"
        case ["api", "files", file_id, action] if action in ("open", "reveal"):
            return "POST" if file_id.isascii() and file_id.isdigit() else None
        case (["api", "tasks"] | ["api", "stop"] | ["api", "items"] | ["api", "topics"]
              | ["api", "energy"] | ["api", "spot", "make"]):
            return "POST"
        case (["api", "cards"] | ["api", "decks"] | ["api", "decks", "read"] | ["api", "calendar"]
              | ["api", "calendar", "read"] | ["api", "days-off"] | ["api", "days-off", "drop"]):
            return "POST"
        case ["api", "spot", "next"]:
            return "GET"
        case ["api", "settings", action] if action in ("check", "login"):
            return "POST"
        case ["api", "spots", spot_id, "answer"]:
            return "POST" if spot_id.isdigit() else None
        case ["api", "tasks", task_id, "time"]:
            return "GET" if task_id.isdigit() else None
        case ["api", "sessions", session_id] | ["api", "sessions", session_id, "drop"]:
            return "POST" if session_id.isdigit() else None
        case ["api", "tasks", task_id, "links"]:
            return "POST" if task_id.isdigit() else None
        case ["api", "tasks", task_id, "links", link_id, action] if action in ("drop", "open"):
            return "POST" if task_id.isdigit() and link_id.isdigit() else None
        case ["api", "tasks", task_id, action] if action in OPERATIONS:
            return "POST" if task_id.isdigit() else None
        case ["api", "topics", topic_id, "edit"] | ["api", "topics", topic_id, "files"]:
            return "POST" if topic_id.isdigit() else None
        case ["api", "topics", topic_id, "files", "drop"]:
            return "POST" if topic_id.isdigit() else None
        case ["api", "exam"] | ["api", "practice"] | ["api", "practice", "next"]:
            return "GET"
        case ["api", "practice", action] if action in ("answer", "link", "unlink"):
            return "POST"
        case ["api", "mocks"] | ["api", "questions", "import"]:
            return "POST"
        case ["api", "mocks", mock_id]:
            return "GET" if mock_id.isdigit() else None
        case ["api", "suggestions", suggestion_id, action] if action in ("accept", "reject"):
            return "POST" if suggestion_id.isdigit() else None
        case ["api", "mocks", mock_id, action] if action in ("start", "finish", "retry", "vary"):
            return "POST" if mock_id.isdigit() else None
        case ["api", "mocks", mock_id, "items", pos] | ["api", "mocks", mock_id, "items", pos, "mark"]:
            return "POST" if mock_id.isdigit() and pos.isdigit() else None
        case ["api", "questions", question_id, "page.png"]:
            return "GET" if question_id.isdigit() else None
        case ["api", "questions", question_id, "retire"]:
            return "POST" if question_id.isdigit() else None
        case (["api", "lh"] | ["api", "lh", "opening"] | ["api", "lh", "context"] | ["api", "lh", "search"]
              | ["api", "lh", "exam-questions"] | ["api", "lh", "problem"]):
            return "GET"
        case ["api", "lh", "sync"]:
            return "POST"
        case ["api", "lh", "sessions", chat_id, "map"]:
            return "POST" if CHAT_ID.fullmatch(chat_id) else None
        case ["api", "settings"]:
            return "GET or POST"
        case ["api", "versus"]:
            return "GET"
        case ["api", "versus", "sync"]:
            return "POST"
    return None


def handle(conn, method: str, path: str, query: dict[str, str], body: dict,
           now: datetime) -> tuple[int, dict | Raw]:
    body = body or {}
    parts = [part for part in path.split("/") if part]
    try:
        match (method, parts):
            case ("GET", ["api", "ping"]):
                return 200, {"pm": True}
            case ("GET", ["api", "state"]):
                found = state(conn, now)
                accuracy.record(conn, now, [(t["id"], date.fromisoformat(t["due"]), t["p_late"]) for t in found["tasks"] if t["due"]])
                return 200, found
            case ("GET", ["api", "accuracy"]):
                return 200, _accuracy(conn, now)
            case ("GET", ["api", "week"]):
                return 200, _week(conn, query, now)
            case ("POST", ["api", "notices", "clear"]):
                feeds.clear_notices(conn, _int(body, "up_to", 0, 2**53))
                return 200, {}
            case ("POST", ["api", "guide", "close"]):
                set_setting(conn, "guide", "off")
                return 200, {}
            case ("GET", ["api", "finished"]):
                return 200, _finished(conn)
            case ("GET", ["api", "risk"]):
                return 200, _risk(conn, query, now)
            case ("GET", ["api", "stats"]):
                return 200, _stats(conn, now)
            case ("GET", ["api", "bugs"]):
                return 200, _bugs(conn, query, now)
            case ("GET", ["api", "bugs", bug_id]):
                return 200, _bug(conn, _task_id(bug_id))
            case ("POST", ["api", "bugs", bug_id, "tags"]):
                return 200, _bug_tags(conn, _task_id(bug_id), body)
            case ("GET", ["api", "versus"]):
                return 200, _versus(conn, now)
            case ("POST", ["api", "versus", "sync"]):
                return 200, _versus_sync(conn, now)
            case ("GET", ["api", "settings"]):
                return 200, _settings(conn, now)
            case ("POST", ["api", "settings"]):
                put_setting(conn, body.get("key"), body.get("value"))
                return 200, {}
            case ("POST", ["api", "settings", "check"]):
                return 200, _check(conn, body)
            case ("POST", ["api", "settings", "login"]):
                return 200, _login(conn, body)
            case ("GET", ["api", "files"]):
                return 200, _files(conn, query)
            case ("POST", ["api", "files", file_id, "open"]):
                open_file(conn, _task_id(file_id))
                return 200, {}
            case ("POST", ["api", "files", file_id, "reveal"]):
                reveal(conn, _task_id(file_id))
                return 200, {}
            case ("GET", ["api", "study"]):
                return 200, _study(conn, now)
            case ("GET", ["api", "review", "next"]):
                return 200, _review_next(conn, now)
            case ("GET", ["api", "items", item_id, "excerpt"]):
                return 200, _excerpt(conn, _task_id(item_id), now)
            case ("GET", ["api", "items", item_id, "page.png"]):
                return _page(conn, _task_id(item_id))
            case ("POST", ["api", "items", item_id, "review"]):
                return 200, _review(conn, _task_id(item_id), body, now)
            case ("POST", ["api", "items", item_id, "suspend"]):
                return 200, _suspend(conn, _task_id(item_id), body)
            case ("POST", ["api", "topics"]):
                return 200, {"id": _topic_add(conn, body, now)}
            case ("POST", ["api", "topics", topic_id, "edit"]):
                _topic_edit(conn, _task_id(topic_id), body, now)
                return 200, {}
            case ("POST", ["api", "topics", topic_id, "files"]):
                return 200, _topic_file(conn, _task_id(topic_id), body, drop=False)
            case ("POST", ["api", "topics", topic_id, "files", "drop"]):
                return 200, _topic_file(conn, _task_id(topic_id), body, drop=True)
            case ("GET", ["api", "exam"]):
                return 200, _exam(conn)
            case ("GET", ["api", "lh"]):
                return 200, _lh(conn)
            case ("POST", ["api", "lh", "sync"]):
                return 200, dataclasses.asdict(lh.sync(conn, now))
            case ("POST", ["api", "lh", "sessions", chat_id, "map"]):
                return 200, _lh_map(conn, _chat(chat_id), body)
            case ("GET", ["api", "lh", "opening"]):
                return 200, _lh_opening(conn, query, now)
            case ("GET", ["api", "lh", "context"]):
                return 200, tutor.context(conn, _topic_query(query), now)
            case ("GET", ["api", "lh", "search"]):
                return 200, _tutor_search(conn, query)
            case ("GET", ["api", "lh", "exam-questions"]):
                return 200, _tutor_questions(conn, query)
            case ("GET", ["api", "lh", "problem"]):
                return 200, tutor.problem(conn, _topic_query(query), now, random.Random(now.isoformat()))
            case ("GET", ["api", "practice"]):
                return 200, _practice(conn, now)
            case ("GET", ["api", "practice", "next"]):
                return 200, _practice_next(conn, query, now)
            case ("POST", ["api", "practice", "answer"]):
                return 200, _practice_answer(conn, body, now)
            case ("POST", ["api", "practice", "link"]):
                return 200, _practice_link(conn, body, True)
            case ("POST", ["api", "practice", "unlink"]):
                return 200, _practice_link(conn, body, False)
            case ("POST", ["api", "mocks"]):
                return 200, _mock_new(conn, body, now)
            case ("GET", ["api", "mocks", mock_id]):
                return 200, _mock_json(conn, _task_id(mock_id), now)
            case ("POST", ["api", "mocks", mock_id, "start"]):
                mock.start(conn, _task_id(mock_id), now)
                return 200, {}
            case ("POST", ["api", "mocks", mock_id, "finish"]):
                return 200, {"to_mark": mock.finish(conn, _task_id(mock_id), now)}
            case ("POST", ["api", "mocks", mock_id, "vary"]):
                return 200, _vary(conn, _task_id(mock_id), now)
            case ("POST", ["api", "suggestions", suggestion_id, "accept"]):
                return 200, {"text": suggest.accept(conn, _task_id(suggestion_id))}
            case ("POST", ["api", "suggestions", suggestion_id, "reject"]):
                suggest.reject(conn, _task_id(suggestion_id))
                return 200, {}
            case ("POST", ["api", "mocks", mock_id, "retry"]):
                return 200, {"id": mock.retry(conn, _task_id(mock_id), now, random.Random(now.isoformat()))}
            case ("POST", ["api", "mocks", mock_id, "items", pos]):
                return 200, _mock_save(conn, _task_id(mock_id), _task_id(pos), body)
            case ("POST", ["api", "mocks", mock_id, "items", pos, "mark"]):
                got = _number(body, "got")
                return 200, {"to_mark": mock.mark(conn, _task_id(mock_id), _task_id(pos), got, now)}
            case ("GET", ["api", "questions", question_id, "page.png"]):
                return _question_page(conn, _task_id(question_id))
            case ("POST", ["api", "questions", question_id, "retire"]):
                reason = _text(body, "reason") or ""
                bank.retire(conn, _task_id(question_id), reason)
                return 200, {}
            case ("POST", ["api", "questions", "import"]):
                return 200, _question_import(conn, body, now)
            case ("GET", ["api", "outline"]):
                return 200, _outline(conn, query)
            case ("POST", ["api", "items"]):
                return 200, _items_add(conn, body, now)
            case ("POST", ["api", "cards"]):
                return 200, _card_add(conn, body, now)
            case ("POST", ["api", "decks", "read"]):
                return 200, _deck_read(body)
            case ("POST", ["api", "decks"]):
                return 200, _deck_add(conn, body, now)
            case ("GET", ["api", "calendars"]):
                return 200, _calendars(conn, now)
            case ("POST", ["api", "calendars", "sync"]):
                return 200, _calendar_sync(conn, now)
            case ("POST", ["api", "calendars", feed_id, "drop"]):
                feeds.unfollow(conn, _task_id(feed_id))
                return 200, {}
            case ("GET", ["api", "deadlines.ics"]):
                return 200, _export(conn, now)
            case ("POST", ["api", "calendar", "read"]):
                return 200, _calendar_read(conn, body, now)
            case ("POST", ["api", "calendar"]):
                return 200, _calendar_add(conn, body, now)
            case ("POST", ["api", "days-off"]):
                return 200, _days_off(conn, body, now)
            case ("POST", ["api", "days-off", "drop"]):
                return 200, {"days": back_on(conn, _day(body, "from", now), _day(body, "to", now) if body.get("to") else None)}
            case ("POST", ["api", "tasks"]):
                return 200, {"id": _add(conn, body, now)}
            case ("POST", ["api", "tasks", task_id, "edit"]):
                _edit(conn, _task_id(task_id), body, now)
                return 200, {}
            case ("POST", ["api", "tasks", task_id, "start"]):
                return 200, _start(conn, _task_id(task_id), body, now)
            case ("POST", ["api", "tasks", task_id, "links"]):
                target = body.get("target")
                if not isinstance(target, str):
                    raise ValueError("give a full path or an http(s) address")
                return 200, {"id": add_link(conn, _task_id(task_id), target, now)}
            case ("POST", ["api", "tasks", task_id, "links", link_id, "drop"]):
                drop_link(conn, _task_id(task_id), _task_id(link_id))
                return 200, {}
            case ("POST", ["api", "tasks", task_id, "links", link_id, "open"]):
                opened, skipped = open_link(conn, _task_id(task_id), _task_id(link_id))
                return 200, {"opened": opened, "skipped": skipped}
            case ("POST", ["api", "energy"]):
                rate_session(conn, _int(body, "energy", 1, 5), now)
                return 200, {}
            case ("GET", ["api", "spot", "next"]):
                return 200, _spot_next(conn)
            case ("POST", ["api", "spots", spot_id, "answer"]):
                return 200, _spot_answer(conn, _task_id(spot_id), body, now)
            case ("POST", ["api", "spot", "make"]):
                return 200, _spot_make(conn, body, now)
            case ("POST", ["api", "tasks", task_id, "log"]):
                _log(conn, _task_id(task_id), body, now)
                return 200, {}
            case ("POST", ["api", "tasks", task_id, "done"]):
                return 200, _done(conn, _task_id(task_id), now)
            case ("POST", ["api", "tasks", task_id, "took"]):
                return 200, _took(conn, _task_id(task_id), body, now)
            case ("GET", ["api", "tasks", task_id, "time"]):
                return 200, _time(conn, _task_id(task_id), now)
            case ("POST", ["api", "sessions", session_id]):
                return 200, _time_set(conn, _task_id(session_id), body)
            case ("POST", ["api", "sessions", session_id, "drop"]):
                return 200, {"task_id": drop_session(conn, _task_id(session_id))}
            case ("POST", ["api", "tasks", task_id, "drop"]):
                drop_task(conn, _task_id(task_id), now)
                return 200, {}
            case ("POST", ["api", "tasks", task_id, "reopen"]):
                reopen(conn, _task_id(task_id), now)
                return 200, {}
            case ("POST", ["api", "stop"]):
                return 200, _stop(conn, body, now)
            case _:
                allowed = _allowed(parts)
                if allowed is None:
                    raise LookupError("no such route")
                return 405, {"error": f"use {allowed}"}
    except LookupError as e:
        return 404, {"error": str(e)}
    except ValueError as e:
        return 400, {"error": str(e)}
