"""Automatic backups: a copy of the database and the typed cards every day, the last week kept."""
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from pm.db import VERSION, backup, default_path, get_setting

KEEP = 7
_DAY = re.compile(r"\d{4}-\d\d-\d\d")


def folder(conn) -> Path:
    chosen = get_setting(conn, "backup_dir", "")
    return Path(chosen).expanduser() / "pm-backups" if chosen else Path(default_path()).parent / "backups"


def copies(conn) -> list[Path]:
    """The daily copies, the newest first."""
    try:
        return sorted((p for p in folder(conn).iterdir() if _DAY.fullmatch(p.name) and (p / "pm.db").is_file()), reverse=True)
    except OSError:
        return []


def _save(conn, dest: Path) -> None:
    part = dest.with_name(f"{dest.name}.part")
    try:
        shutil.rmtree(part, ignore_errors=True)
        backup(conn, part / "pm.db")
        cards = Path(default_path()).parent / "cards"
        if cards.is_dir():
            shutil.copytree(cards, part / "cards")
        shutil.rmtree(dest, ignore_errors=True)
        part.replace(dest)
    except OSError as e:
        raise ValueError(f"backup failed: {e}") from None


def daily(conn, now: datetime) -> Path | None:
    """Today's copy, unless it is there already."""
    base = folder(conn)
    dest = base / now.date().isoformat()
    if (dest / "pm.db").exists():
        return None
    _save(conn, dest)
    for old in copies(conn)[KEEP:]:
        shutil.rmtree(old, ignore_errors=True)
    return dest


def restore(conn, name: str, now: datetime) -> Path:
    """Put a daily copy back. What is there now is saved first; returns where."""
    source = folder(conn) / name
    if not _DAY.fullmatch(name) or not (source / "pm.db").is_file():
        raise ValueError(f"no backup from {name} (pm backup --list shows them)")
    copy = sqlite3.connect(source / "pm.db")
    try:
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError(f"the backup from {name} is damaged")
        if copy.execute("PRAGMA user_version").fetchone()[0] > VERSION:
            raise ValueError(f"the backup from {name} was made by a newer pm")
        kept = folder(conn) / f"before-restore-{now:%Y%m%d-%H%M%S}"
        _save(conn, kept)
        conn.commit()
        copy.backup(conn)  # through SQLite, so the daemon and the app may be running
    except sqlite3.Error as e:
        raise ValueError(f"can't restore {name}: {e}") from None
    finally:
        copy.close()
    cards = Path(default_path()).parent / "cards"
    if (source / "cards").is_dir():
        shutil.copytree(source / "cards", cards, dirs_exist_ok=True)
    return kept
