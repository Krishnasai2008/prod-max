"""Bugs, files and the scoreboard."""
from datetime import datetime
from pathlib import Path

from pm import stats, system, versus
from pm.api.common import _cwd
from pm.api.setup import _netrc
from pm.bugs import episodes as bug_episodes, get_episode, runs as bug_runs, set_tags, summary as bug_summary
from pm.db import get_setting
from pm.files import OPENABLE, courses as file_courses, find, recent, total as file_total


def _bug_row(ep) -> dict:
    return {
        "id": ep.id,
        "cmd": ep.cmd,
        "cwd": _cwd(ep.cwd),
        "status": ep.status,
        "opened": ep.opened.isoformat(timespec="seconds"),
        "closed": ep.closed.isoformat(timespec="seconds") if ep.closed else None,
        "fails": ep.fails,
        "lost_min": round((ep.lost_s or 0) / 60),
        "tags": ep.tags,
    }


def _bugs(conn, query: dict[str, str], now: datetime) -> dict:
    tag = query.get("tag") or None
    s = bug_summary(conn, now.date())
    return {
        "summary": {
            "fixed": s.fixed,
            "open": s.open,
            "abandoned": s.abandoned,
            "lost_min": round(s.lost_s / 60),
            "untagged": s.untagged,
            "tags": [[name, n] for name, n in s.tags],
            "bursts": [[name, n] for name, n in s.bursts],
        },
        "episodes": [_bug_row(ep) for ep in bug_episodes(conn, 50, tag)],
    }


def _bug(conn, episode_id: int) -> dict:
    ep = get_episode(conn, episode_id)
    body = _bug_row(ep)
    body["diff"] = ep.diff
    body["runs"] = [
        {"start": run.start.isoformat(timespec="seconds"), "dur_s": round(run.dur_s, 1),
         "code": run.code}
        for run in bug_runs(conn, episode_id)
    ]
    return body


def _bug_tags(conn, episode_id: int, body: dict) -> dict:
    ep = get_episode(conn, episode_id)
    tags = body.get("tags")
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        raise ValueError("tags must be a list of names")
    return {"tags": set_tags(conn, ep.id, tags)}


def _file_hit(hit) -> dict:
    path = Path(hit.path)
    return {
        "id": hit.id,
        "path": hit.path,
        "short": system.short(path),
        "name": path.name,
        "course": hit.course,
        "snippet": hit.snippet,
        "openable": path.suffix.lower() in OPENABLE,
    }


def _files(conn, query: dict[str, str]) -> dict:
    course = query.get("course") or None
    q = query.get("q") or ""
    if q.strip():
        hits = find(conn, q, course, 30, marks=("\x02", "\x03"))
    else:
        hits = recent(conn, 20, course)
    return {
        "hits": [_file_hit(hit) for hit in hits],
        "courses": file_courses(conn),
        "total": file_total(conn),
    }


def _versus(conn, now: datetime) -> dict:
    return {"on": bool(get_setting(conn, "versus_url", "")), "board": versus.cached(conn, now.date())}


def _versus_sync(conn, now: datetime) -> dict:
    url = get_setting(conn, "versus_url", "")
    if not url:
        raise ValueError("set the scoreboard address in Settings first")
    netrc = _netrc()
    versus.sync(conn, now, url, netrc)
    # the site's Versus box shows what was last pushed, which the daemon does hourly: send the fresh board now.
    # site: "" with no notes site, "updated", or why the push failed (the sync itself still worked)
    site, notes = "", get_setting(conn, "notes_url", "")
    if notes:
        try:
            stats.push(stats.summary_now(conn, now), notes, netrc)
            site = "updated"
        except ValueError as error:
            site = str(error)
    return {**_versus(conn, now), "site": site}
