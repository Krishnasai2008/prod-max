"""What several commands share: reading arguments, asking questions, small words."""
import argparse
import os
import re
from datetime import date, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from pm.units import parse_due, parse_duration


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


def _where(topic) -> str:
    return f"{topic.course or '-'}/{topic.name}"


def _energy_arg(s: str) -> int:
    try:
        value = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError("energy must be 1-5") from None
    if not 1 <= value <= 5:
        raise argparse.ArgumentTypeError("energy must be 1-5")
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


def _netrc_path() -> Path | None:
    return Path(os.environ["PM_NETRC"]) if os.environ.get("PM_NETRC") else None


def _version() -> str:
    try:
        return version("prod-max")
    except PackageNotFoundError:
        return "(not installed)"


def _span(first: date, last: date) -> str:
    return f"{first:%a} {first}" + (f" to {last:%a} {last}" if last != first else "")
