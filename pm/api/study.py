"""Topics, reviews, cards and spot-the-error."""
import shutil
from collections import Counter
from datetime import datetime

from pm import agent, cards, spot, suggest, system
from pm.api.common import Raw, _ModelError, _file_kind, _int, _names, _number, _page_number, _path, _text, _topic_id
from pm.db import DEFAULTS, get_setting
from pm.evidence import misses, short_label
from pm.excerpt import FULL, default_pick, excerpt, kind_of, outline, page_png, split_answer
from pm.llm import ask
from pm.notes import notes_dir, url_of
from pm.study import (
    add_items, add_topic, calibration, calibration_sources, edit_topic, facets, gap, get_item, get_topic, held, locator_topics,
    new_cap, next_topic, preview, queue, rank, ready_courses, record_review, suspend, suspended_items, topic_counts, topics,
    track_file, untrack_file, utc,
)
from pm.units import parse_due


def _study(conn, now: datetime) -> dict:
    cap = new_cap(conn)
    reviews = queue(conn, now, cap)
    due = Counter(item.topic_id for item in reviews)
    counts = topic_counts(conn, now)
    pick = next_topic(conn, now)
    cal = calibration(conn)
    parts = {topic.id: facets(conn, topic.id, now) for topic in topics(conn)}
    return {
        "topics": [
            {
                "id": topic.id, "course": topic.course, "name": topic.name,
                "exam": topic.exam_date.isoformat() if topic.exam_date else None,
                "weight": topic.weight,
                "mastery": parts[topic.id].mastery,
                "items": counts[topic.id][0],
                "due": due.get(topic.id, 0),
                "prereqs": topic.prereqs,
                "facets": _facets_json(parts[topic.id]),
            }
            for topic in topics(conn)
        ],
        "readiness": [
            {"course": course, "value": value, "exam": exam.isoformat(), "topics": n}
            for course, value, exam, n in ready_courses(conn, now)
        ],
        "misses": [
            {"when": row.ts.isoformat(timespec="seconds"), "topic_id": row.topic_id,
             "confidence": row.confidence, "source": row.source, "label": short_label(row.label)}
            for row in misses(conn, limit=10)
        ],
        "next": None if pick is None else {
            "topic_id": pick[0].id,
            "unblocks_id": None if pick[1] is None else pick[1].id,
        },
        "ranking": [
            {"topic_id": p.topic.id, "mastery": p.mastery, "score": p.score}
            for p in rank(conn, now)[:5]
        ],
        "calibration": {
            "n": cal.n,
            "brier": cal.brier if cal.n else None,
            "gap": gap(cal),
            "bins": [
                {"lo": lo, "hi": hi, "n": count, "said": said, "recalled": recalled}
                for lo, hi, count, said, recalled in cal.bins
            ],
            "sources": [
                {"source": name, "n": c.n, "brier": c.brier, "gap": gap(c)}
                for name, c in calibration_sources(conn)
            ],
        },
        "queue": {"due": len(reviews), "held": held(conn, now, cap)},
        "suspended": [{"id": item.id, "title": _item_title(item), "topic_id": item.topic_id}
                      for item in suspended_items(conn)],
        "suggestions": [{"id": s.id, "kind": s.kind, "text": s.text} for s in suggest.open_suggestions(conn)],
        "agent": {"budget": agent.budget(conn), "spent": agent.spent(conn, now), "queued": agent.queued(conn)},
    }


def _facets_json(f) -> dict:
    def rate(r):
        return None if r is None else {"value": r.value, "strength": r.strength, "n": r.n}
    return {"memory": rate(f.memory), "understanding": rate(f.understanding),
            "application": rate(f.application), "covered": f.covered, "total": f.total}


def _topic_file(conn, topic_id: int, body: dict, drop: bool) -> dict:
    get_topic(conn, topic_id)
    path = _path(body.get("path"))
    if drop:
        untrack_file(conn, topic_id, path)
        return {}
    if not path.is_file():
        raise ValueError(f"no such file: {path}")
    return {"sections": track_file(conn, topic_id, path)}


def _item_title(item) -> str:
    if item.prompt:
        return item.prompt
    if item.locator:
        return f"{item.path.name} › {item.locator}"
    return item.path.name


def _spot_make(conn, body: dict, now: datetime) -> dict:
    n = _int(body, "n", 1, 10)

    def model(prompt: str) -> str:
        try:
            return ask(conn, prompt)
        except ValueError as e:
            raise _ModelError(str(e)) from None

    made, errors = 0, []
    for item_id in spot.candidates(conn, n):
        try:
            spot.make(conn, item_id, now, model)
            made += 1
        except _ModelError as e:
            if not made and not errors:
                raise ValueError(str(e)) from None
            errors.append(str(e))
            break
        except (LookupError, ValueError) as e:
            errors.append(f"#{item_id}: {e}")
    return {"made": made, "errors": errors}


def _spot_next(conn) -> dict:
    cards = spot.pending(conn)
    if not cards:
        return {"left": 0, "spot": None}
    card = cards[0]
    item = get_item(conn, card.item_id)
    topic = get_topic(conn, item.topic_id)
    # the changed text only: never the line number or the original before the pick
    return {"left": len(cards),
            "spot": {"id": card.id, "topic": topic.name, "course": topic.course,
                     "title": _item_title(item), "lines": card.mutated.rstrip("\n").split("\n")}}


def _spot_answer(conn, spot_id: int, body: dict, now: datetime) -> dict:
    if body.get("picked") is None or body.get("confidence") is None:
        raise ValueError("give picked and confidence")
    picked = _int(body, "picked", 1, 10_000)
    confidence = _int(body, "confidence", 0, 100)
    correct = spot.answer(conn, spot_id, picked, confidence / 100, now)
    card = spot.get(conn, spot_id)
    return {"correct": correct, "line": card.line,
            "was": card.original.split("\n")[card.line - 1],
            "shown": card.mutated.split("\n")[card.line - 1]}


def _review_next(conn, now: datetime) -> dict:
    cap = new_cap(conn)
    reviews = queue(conn, now, cap)
    if not reviews:
        return {"left": 0, "held": held(conn, now, cap), "item": None}
    item = reviews[0]
    kind = kind_of(item.path, item.locator)
    question = None
    if kind in ("markdown", "text"):
        try:
            split = split_answer(excerpt(item.path, item.locator, FULL))
        except (OSError, ValueError):
            split = None
        if split is not None:
            question = split[0]
    title = _item_title(item)
    topic = get_topic(conn, item.topic_id)
    return {
        "left": len(reviews),
        "held": held(conn, now, cap),
        "item": {"id": item.id, "topic": topic.name, "course": topic.course,
                 "title": "" if question and item.path.parent == cards.folder() else title,  # a typed card is its question
                 "question": question, "kind": kind},
    }


def _excerpt(conn, item_id: int, now: datetime) -> dict:
    item = get_item(conn, item_id)
    kind = kind_of(item.path, item.locator)
    notes_url = get_setting(conn, "notes_url", DEFAULTS["notes_url"]).rstrip("/")
    address = url_of(item.path, item.locator, notes_dir(conn))
    body = {
        "kind": kind, "text": None, "question": None, "image": None,
        "path": system.short(item.path), "locator": item.locator, "error": None,
        "site": f"{notes_url}{address}" if notes_url and address else None,
        "intervals": {
            str(grade): due.isoformat(timespec="seconds")
            for grade, due in preview(conn, item_id, now).items()
        },
    }
    try:
        if kind == "pdf":
            if shutil.which("pdftoppm"):
                if not item.path.is_file():
                    raise FileNotFoundError(f"no such file: {item.path}")
                pages = len(outline(item.path))
                page = _page_number(item.locator)
                if page is None or not 1 <= page <= pages:
                    raise ValueError(
                        f"no page {item.locator if page is None else page} in {item.path.name}")
                body["image"] = (f"/api/items/{item_id}/page.png"
                                 f"?v={item.path.stat().st_mtime_ns}")
            else:
                body["text"] = excerpt(item.path, item.locator, FULL)
        else:
            text = excerpt(item.path, item.locator, FULL)
            split = split_answer(text)
            if split is None:
                body["text"] = text
            else:
                body["question"], body["text"] = split
    except (OSError, ValueError) as e:
        body.update(kind="missing", text=None, question=None, image=None, error=str(e))
    return body


def _page(conn, item_id: int) -> tuple[int, Raw]:
    item = get_item(conn, item_id)
    if kind_of(item.path, item.locator) != "pdf":
        raise LookupError("no such route")
    page = int(item.locator[1:])
    try:
        data = page_png(item.path, page)
    except (OSError, ValueError) as e:
        raise LookupError(str(e)) from None
    if data is None:
        raise LookupError("pdftoppm is not installed")
    return 200, Raw("image/png", data, 3600)


def _review(conn, item_id: int, body: dict, now: datetime) -> dict:
    grade = _int(body, "grade", 1, 4)
    confidence = _int(body, "confidence", 0, 100)
    if get_item(conn, item_id).card.due > utc(now):  # graded a moment ago in another tab: a second grade would bend the schedule
        raise ValueError("that item isn't due any more")
    due = record_review(conn, item_id, grade, confidence / 100, now)
    return {"next_due": due.isoformat(timespec="seconds")}


def _suspend(conn, item_id: int, body: dict) -> dict:
    on = body.get("on", True)
    if not isinstance(on, bool):
        raise ValueError("on must be true or false")
    suspend(conn, item_id, on)
    return {}


def _topic_add(conn, body: dict, now: datetime) -> int:
    name = _text(body, "name")
    if name is None:
        raise ValueError("name must be text")
    course = _text(body, "course")
    exam = _text(body, "exam")
    weight = _number(body, "weight") if body.get("weight") is not None else None
    needs = _names(body, "needs")
    return add_topic(
        conn, name,
        course=course if course is not None else "",
        exam_date=parse_due(exam, now.date()) if exam else None,
        weight=weight if weight is not None else 1.0,
        needs=needs,
    )


def _topic_edit(conn, topic_id: int, body: dict, now: datetime) -> None:
    exam = _text(body, "exam")
    weight = _number(body, "weight") if body.get("weight") is not None else None
    values: dict[str, object] = {}
    clear = False
    if exam is not None:
        if exam == "":
            clear = True
        else:
            values["exam_date"] = parse_due(exam, now.date())
    if weight is not None:
        values["weight"] = weight
    edit_topic(conn, topic_id, clear_exam=clear, **values)


def _outline(conn, query: dict[str, str]) -> dict:
    path = _path(query.get("path"))
    try:
        sections = outline(path)
    except OSError as e:
        raise ValueError(str(e)) from None
    existing = locator_topics(conn, path)  # the dialog greys a section only for the topic that has it
    picked = {section.locator for section in default_pick(sections)}
    return {
        "path": str(path),
        "kind": _file_kind(path),
        "whole_file_exists": None in existing, "whole_file_topics": existing.get(None, []),
        "sections": [
            {
                "locator": s.locator, "title": s.title, "level": s.level,
                "lines": s.lines, "leaf": s.leaf, "pdf": s.pdf,
                "picked": s.locator in picked, "exists": s.locator in existing,
                "topics": existing.get(s.locator, []),
            }
            for s in sections
        ],
    }


def _items_add(conn, body: dict, now: datetime) -> dict:
    topic_id = body.get("topic_id")
    if isinstance(topic_id, bool) or not isinstance(topic_id, int) or not 0 < topic_id < 2**63:
        raise ValueError("topic_id must be an integer")
    path = _path(body.get("path"))
    locators = body.get("locators")
    if (not isinstance(locators, list) or not 1 <= len(locators) <= 500
            or any(v is not None and not isinstance(v, str) for v in locators)):
        raise ValueError("locators must be a list of 1-500 sections")
    if _file_kind(path) == "pdf":
        try:
            pages = len(outline(path))
        except OSError as e:
            raise ValueError(str(e)) from None
        for locator in locators:
            page = _page_number(locator)
            if page is None or not 1 <= page <= pages:
                raise ValueError(f"no page {locator if page is None else page} in {path.name}")
    else:
        # shortcut: re-reads the file per locator, fine for notes under MAX_BYTES; parse once if bulk adds get slow
        for locator in locators:
            try:
                excerpt(path, locator, FULL)
            except (OSError, ValueError) as e:
                raise ValueError(str(e)) from None
    added, skipped = add_items(conn, topic_id, path, locators, now=now)
    return {"added": added, "skipped": skipped}


def _card_add(conn, body: dict, now: datetime) -> dict:
    added, _ = cards.add_cards(conn, _topic_id(body), [(_text(body, "question") or "", _text(body, "answer") or "")], now)
    if not added:
        raise ValueError("this topic has that card already")
    return {"added": added}


def _deck_read(body: dict) -> dict:
    found = cards.read_deck(_path(body.get("path")))
    return {"count": len(found), "sample": [{"question": q[:300], "answer": a[:300]} for q, a in found[:3]]}


def _deck_add(conn, body: dict, now: datetime) -> dict:
    added, skipped = cards.add_cards(conn, _topic_id(body), cards.read_deck(_path(body.get("path"))), now)
    return {"added": added, "skipped": skipped}
