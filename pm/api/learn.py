"""LearnHarness sessions, and what its tutor may ask pm."""
import re
from datetime import datetime

from pm import lh, tutor
from pm.api.common import _int
from pm.study import next_topic

CHAT_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")


def _chat(part: str) -> str:
    if not CHAT_ID.fullmatch(part):
        raise LookupError("no such route")
    return part


def _tutor(conn, now: datetime) -> dict | None:
    picked = next_topic(conn, now)
    if picked is None:
        return None
    t = picked[0]
    return {"topic_id": t.id, "topic": t.name, "course": t.course}


def _lh_state(conn, now: datetime) -> dict:
    return {"found": lh.data_dir(conn) is not None, "cards_ready": lh.cards_ready(conn, now), "unsorted": lh.unsorted(conn),
            "plugin": lh.plugin_status(conn)}


def _lh(conn) -> dict:
    found = lh.sessions(conn)
    return {
        "found": lh.data_dir(conn) is not None,
        "sessions": [{"chat_id": s.chat_id, "title": s.title, "kind": s.kind, "topic_id": s.topic_id,
                      "tagged": s.tagged, "updated": s.updated.isoformat(timespec="seconds") if s.updated else None,
                      "minutes": s.minutes, "error": s.error} for s in found[:50]],
        "skipped": [f"{s.chat_id}: {s.error}" for s in found if s.error],
    }


def _lh_map(conn, chat_id: str, body: dict) -> dict:
    if "topic_id" not in body:
        raise ValueError("give topic_id (a topic id or null)")
    topic_id = None if body["topic_id"] is None else _int(body, "topic_id", 1, 2**63 - 1)
    lh.map_session(conn, chat_id, topic_id)
    return {}


def _topic_query(query: dict) -> int:
    topic = query.get("topic") or ""
    if not (topic.isascii() and topic.isdigit() and len(topic) < 19):
        raise ValueError("topic must be a topic id")
    return int(topic)


def _lh_opening(conn, query: dict, now: datetime) -> dict:
    return {"text": lh.opening(conn, _topic_query(query), now, practice=query.get("practice") == "1")}


# The tutor's routes return answer keys: for the LearnHarness plugin only, never for pm/ui.
def _tutor_search(conn, query: dict) -> dict:
    q = query.get("q") or ""
    if not 1 <= len(q) <= 200:
        raise ValueError("q must be 1-200 characters")
    course = query.get("course") or None
    if course is not None and len(course) > 40:
        raise ValueError("course must be up to 40 characters")
    return {"hits": tutor.search(conn, q, course)}


def _tutor_questions(conn, query: dict) -> dict:
    n = query.get("n") or "5"
    if not (n.isascii() and n.isdigit() and 1 <= int(n) <= 8):
        raise ValueError("n must be 1-8")
    return {"questions": tutor.exam_questions(conn, _topic_query(query), int(n))}
