"""Talking to a pm ui that is already running on this computer."""
import json
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pm import key as keys
from pm.db import default_path

PORT = 8321


def ping(url: str) -> bool:
    try:
        with urlopen(f"{url}/api/ping", timeout=2) as response:
            return json.loads(response.read()) == {"pm": True}
    except (OSError, ValueError):
        return False


def post(url: str, route: str, body: dict, db_path: str | Path | None = None) -> dict:
    """Ask the pm ui that is already running."""
    request = Request(url + route, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {keys.load(db_path or default_path())}"})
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


def link(url: str, db_path: str | Path | None = None) -> str:
    """A one-time link into it."""
    return f"{url}/?code={post(url, '/api/link', {}, db_path)['code']}"


def wait(url: str, seconds: float = 15) -> bool:
    """Whether the app answers there within that time."""
    until = time.monotonic() + seconds
    while not ping(url):
        if time.monotonic() > until:
            return False
        time.sleep(0.2)
    return True


def gone(url: str, seconds: float = 10) -> bool:
    """Whether the app there stops answering within that time."""
    until = time.monotonic() + seconds
    while ping(url):
        if time.monotonic() > until:
            return False
        time.sleep(0.2)
    return True
