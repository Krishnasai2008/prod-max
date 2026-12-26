"""Reading and checking what a request holds."""
import os
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from pm.excerpt import kind_of
from pm.units import parse_due


@dataclass
class Raw:
    content_type: str
    data: bytes
    max_age: int = 0


def _text(body: dict, name: str) -> str | None:
    value = body.get(name)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{name} must be text")
    return value


def _title(value: str | None) -> str:
    if not isinstance(value, str):
        raise ValueError("title must be 1-200 characters")
    value = value.strip()
    if not 1 <= len(value) <= 200:
        raise ValueError("title must be 1-200 characters")
    return value


def _task_id(part: str) -> int:
    if not (part.isascii() and part.isdigit() and len(part) < 19):  # 19+ digits don't fit SQLite's integer
        raise LookupError("no such route")
    return int(part)


def _path(value) -> Path:
    if not isinstance(value, str):
        raise ValueError("path must be text")
    try:
        path = Path(value).expanduser()
        if not path.is_absolute():
            raise ValueError("give a full path")
        return path.resolve()
    except (OSError, RuntimeError) as e:
        raise ValueError(str(e)) from None


def _file_kind(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        return "pdf"
    return kind_of(path, None)


def _cwd(value: str) -> str:
    path = Path(value)
    try:
        path, home = path.resolve(), Path.home().resolve()
    except (OSError, RuntimeError):
        return value
    if path == home:
        return "~"
    try:
        return f"~{os.sep}{path.relative_to(home)}"
    except ValueError:
        return value


def _int(body: dict, name: str, low: int, high: int) -> int:
    value = body.get(name)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} must be {low}-{high}")
    return value


def _number(body: dict, name: str) -> int | float:
    value = body.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    return value


def _names(body: dict, name: str) -> list[str]:
    value = body.get(name)
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{name} must be a list of names")
    return value


def _page_number(locator) -> int | None:
    if isinstance(locator, str) and locator.startswith("p") and locator[1:].isdigit():
        return int(locator[1:])
    return None


class _ModelError(ValueError):
    """The model command itself failed: stop the batch and say so, rather than blaming each item."""


def _day(body: dict, name: str, now: datetime) -> date:
    value = _text(body, name)
    if not value:
        raise ValueError(f"{name} must be a date")
    return parse_due(value, now.date())


def _topic_id(body: dict) -> int:
    topic_id = body.get("topic_id")
    if isinstance(topic_id, bool) or not isinstance(topic_id, int) or not 0 < topic_id < 2**63:
        raise ValueError("topic_id must be an integer")
    return topic_id
