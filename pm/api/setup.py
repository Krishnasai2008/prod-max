"""Settings and logins."""
import os
from datetime import datetime
from pathlib import Path

from pm import copies, login, system
from pm.db import get_setting, settings
from pm.llm import ask
from pm.week import off_days

SITES = ("notes_url", "versus_url")  # settings that are a site with a login


def _settings(conn, now: datetime) -> dict:
    row = next((r for r in conn.execute("PRAGMA database_list") if r["name"] == "main"), None)
    file = row["file"] if row is not None else ""
    return {
        "values": settings(conn),
        "separator": ";" if system.windows() else ":",
        "logins": {key: login.saved_user(url, _netrc()) if (url := get_setting(conn, key, "")).startswith("https://") else None
                   for key in SITES},
        "days_off": [{**d, "from": d["from"].isoformat(), "to": d["to"].isoformat()} for d in off_days(conn, now.date())],
        "backups": {"folder": system.short(copies.folder(conn)), "days": [p.name for p in copies.copies(conn)]},
        "db": system.short(Path(file)) if file else ":memory:",
        "files": conn.execute("SELECT COUNT(*) FROM files").fetchone()[0],
    }


def _netrc() -> Path | None:
    path = os.environ.get("PM_NETRC")
    return Path(path) if path else None


def _site(conn, body: dict) -> tuple[str, bool]:
    """The address of the site a request names, and whether it is only a scoreboard."""
    key = body.get("site")
    if key not in SITES:
        raise ValueError("site must be notes_url or versus_url")
    url = get_setting(conn, key, "")
    if not url:
        raise ValueError("save the site's address first")
    return url, key == "versus_url"


def _login(conn, body: dict) -> dict:
    url, scoreboard = _site(conn, body)
    user, password = body.get("user"), body.get("password")
    if not isinstance(user, str) or not isinstance(password, str):
        raise ValueError("give a user name and a password")
    login.save(url, user.strip(), password, _netrc())
    login.check(url, _netrc(), scoreboard)
    return {"ok": True}


def _check(conn, body: dict) -> dict:
    """Try a setting for real: the model answers, or the site takes the saved login."""
    if body.get("site") == "llm_cmd":
        return {"reply": ask(conn, "Reply with just the word: ok", timeout=90)[:200]}
    url, scoreboard = _site(conn, body)
    login.check(url, _netrc(), scoreboard)
    return {"ok": True}
