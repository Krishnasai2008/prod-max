"""Practice problems, mock tests and the question bank."""
import random
from datetime import datetime, timedelta

from pm import agent, bank, generators, mock, practice, templates
from pm.api.common import Raw, _int, _path, _text
from pm.excerpt import kind_of, page_png
from pm.study import get_topic, topics


def _practice(conn, now: datetime) -> dict:
    errors = templates.sync(conn)
    gens: dict[int, list[str]] = {}
    for topic_id, gen in practice.linked(conn):
        gens.setdefault(topic_id, []).append(gen)
    tried = {t: (n, right) for t, n, right in practice.summary(conn, now)}
    return {
        "generators": [{"id": g, "title": generators.info(g).TITLE, "variants": list(generators.info(g).VARIANTS)}
                       for g in generators.ids()],
        "topics": [{"id": t.id, "name": t.name, "course": t.course, "gens": gens.get(t.id, []),
                    "attempts": tried.get(t.id, (0, 0))[0], "right": tried.get(t.id, (0, 0))[1]}
                   for t in topics(conn)],
        "errors": errors,
    }


def _practice_next(conn, query: dict, now: datetime) -> dict:
    topic = query.get("topic") or None
    if topic is not None and not topic.isdigit():
        raise ValueError("topic must be a topic id")
    served = practice.next_problem(conn, now, random.Random(now.isoformat()), int(topic) if topic else None)
    t, p = get_topic(conn, served.topic_id), served.problem
    # never the key or the steps: they go out only with the verdict
    return {"topic_id": t.id, "topic": t.name, "course": t.course, "gen": p.gen, "seed": p.seed,
            "variant": p.variant, "title": p.title, "text": p.text, "kind": p.kind}


def _practice_answer(conn, body: dict, now: datetime) -> dict:
    dont_know = body.get("dont_know") is True
    gen, variant, answer = body.get("gen"), body.get("variant"), body.get("answer", "")
    if not isinstance(gen, str) or not isinstance(variant, str):
        raise ValueError("give gen and variant")
    if not isinstance(answer, str) or len(answer) > mock.MAX_ANSWER:
        raise ValueError("answer must be text")
    confidence = None
    if not dont_know:
        if body.get("confidence") is None:
            raise ValueError("give a confidence")
        confidence = _int(body, "confidence", 0, 100) / 100
    seconds = _int(body, "seconds", 0, 86_400) if body.get("seconds") is not None else None
    verdict = practice.submit(conn, topic_id=_int(body, "topic_id", 1, 2**63 - 1), gen=gen,
                              seed=_int(body, "seed", 0, 2**31 - 1), variant=variant, answer=answer,
                              confidence=confidence, dont_know=dont_know, seconds=seconds, now=now)
    return {"correct": verdict.correct, "readable": verdict.readable, "key": verdict.key, "steps": verdict.steps}


def _practice_link(conn, body: dict, linking: bool) -> dict:
    gen = body.get("gen")
    if not isinstance(gen, str):
        raise ValueError("give gen")
    topic_id = _int(body, "topic_id", 1, 2**63 - 1)
    (practice.link if linking else practice.unlink)(conn, topic_id, gen)
    return {}


def _exam(conn) -> dict:
    counted: dict = {}
    for topic_id, trust, n in bank.counts(conn):
        counted.setdefault(topic_id, {})[trust] = n
    names = {t.id: t for t in topics(conn)}
    tests = []
    for m in mock.mocks(conn)[:20]:
        result = mock.result(conn, m.id) if m.status == "marked" else None
        tests.append({"id": m.id, "title": m.title, "course": m.course,
                      "questions": len(mock.items(conn, m.id)), "minutes": m.minutes, "status": m.status,
                      "pct": result.pct if result else None, "predicted": m.predicted})
    return {
        "courses": sorted({t.course for t in names.values() if t.course}),
        "topics": [{"id": t.id, "course": t.course, "name": t.name} for t in names.values()],
        "papers": [{"id": p.id, "course": p.course, "title": p.title,
                    "questions": len(bank.questions(conn, paper_id=p.id)), "minutes": p.minutes}
                   for p in bank.papers(conn)],
        "bank": [{"topic_id": tid, "topic": names[tid].name if tid in names else None,
                  "course": names[tid].course if tid in names else "", "n": sum(by.values()), "by_trust": by}
                 for tid, by in counted.items()],
        "mocks": tests,
        "open": mock.in_progress(conn),
        "to_check": [{"id": q.id, "flags": s.flags, "trust": q.trust, "attempts": s.attempts, "mean": s.mean,
                      "prompt": q.prompt.splitlines()[0][:200] if q.prompt else ""}
                     for q, s in bank.to_check(conn)],
    }


def _vary(conn, mock_id: int, now: datetime) -> dict:
    if mock.get(conn, mock_id).status != "marked":
        raise ValueError("that test isn't marked yet")
    queued = 0
    for qid in agent.vary_candidates(conn, now, mock_id):
        if not agent.is_queued(conn, "variants", str(qid)):
            agent.enqueue(conn, "variants", str(qid), now)
            queued += 1
    return {"queued": queued}


def _mock_json(conn, mock_id: int, now: datetime) -> dict:
    m = mock.get(conn, mock_id)
    left = None
    if m.started is not None:
        until = m.started + timedelta(minutes=m.minutes)
        left = int((until - (m.finished or now)).total_seconds())
    result = None
    if m.status == "marked":
        r = mock.result(conn, mock_id)
        names = {t.id: t.name for t in topics(conn)}
        result = {"got": r.got, "total": r.total, "pct": r.pct, "predicted": r.predicted,
                  "over_min": r.over_min, "said": r.said, "unread": r.unread, "missed": r.missed,
                  "by_topic": [{"topic_id": tid, "topic": names.get(tid), "got": got, "total": total}
                               for tid, got, total in r.by_topic]}
    return {"id": m.id, "title": m.title, "course": m.course, "minutes": m.minutes, "status": m.status,
            "left_s": left, "items": [mock.view(conn, mock_id, i.pos) for i in mock.items(conn, mock_id)],
            "result": result}


def _mock_new(conn, body: dict, now: datetime) -> dict:
    course = _text(body, "course")
    n = _int(body, "n", 1, 100) if body.get("n") is not None else 10
    minutes = _int(body, "minutes", 1, 600) if body.get("minutes") is not None else None
    paper_id = _int(body, "paper_id", 1, 2**62) if body.get("paper_id") is not None else None
    return {"id": mock.build(conn, course, now, random.Random(now.isoformat()), n=n, minutes=minutes,
                             paper_id=paper_id)}


def _mock_save(conn, mock_id: int, pos: int, body: dict) -> dict:
    kw: dict = {}
    if body.get("answer") is not None:
        kw["answer"] = _text(body, "answer")
    if body.get("confidence") is not None:
        kw["confidence"] = _int(body, "confidence", 0, 100) / 100
    if body.get("dont_know") is not None:
        if not isinstance(body["dont_know"], bool):
            raise ValueError("dont_know must be true or false")
        kw["dont_know"] = body["dont_know"]
    if body.get("seconds") is not None:
        kw["seconds"] = _int(body, "seconds", 0, 86_400)
    mock.save(conn, mock_id, pos, **kw)
    return {}


def _question_page(conn, question_id: int) -> tuple[int, Raw]:
    q = bank.get_question(conn, question_id)
    if q.path is None or q.locator is None or kind_of(q.path, q.locator) != "pdf":
        raise LookupError("no such route")
    if not q.path.is_file():
        raise LookupError("that file is gone")
    try:
        data = page_png(q.path, int(q.locator[1:]))
    except (OSError, ValueError) as e:
        raise LookupError(str(e)) from None
    if data is None:
        raise LookupError("pdftoppm is not installed")
    return 200, Raw("image/png", data, 3600)


def _question_import(conn, body: dict, now: datetime) -> dict:
    path = _path(body.get("path"))
    topic_id = _int(body, "topic_id", 1, 2**62)
    added, skipped = bank.import_note(conn, path, topic_id, now)
    return {"added": added, "skipped": skipped}
