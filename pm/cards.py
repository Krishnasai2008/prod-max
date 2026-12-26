"""Cards typed in or brought from Anki. Each topic's cards are sections of one Markdown file that pm keeps, so a card is
reviewed, searched and edited like any other note."""
import html
import re
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from pm.db import default_path
from pm.excerpt import split_answer
from pm.study import add_items, get_topic

PER_FILE = 300
MAX_SIDE = 20_000
MAX_CARDS = 20_000
MAX_DECK = 500_000_000  # unpacked
_CARD = re.compile(r"^## Card (\d+)$", re.MULTILINE)


def folder() -> Path:
    return Path(default_path()).parent / "cards"


def _side(text: str, name: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ValueError(f"the {name} is empty")
    if len(text) > MAX_SIDE:
        raise ValueError(f"the {name} is too long")
    lines = [("\\" + line if re.match(r"#{1,6}\s", line) else line) for line in text.split("\n")]  # a heading would start a new section
    for mark in ("```", "~~~"):
        if sum(line.lstrip().startswith(mark) for line in lines) % 2:
            lines.append(mark)  # an open code block would swallow the next cards
    return "\n".join(lines)


def _section(number: int, question: str, answer: str) -> str:
    question = _side(question, "question")
    text = f"## Card {number}\n\n{question}\n\n**Answer**\n\n{_side(answer, 'answer')}\n"
    if (split := split_answer(text)) is None or split[0] != question:
        raise ValueError("the question can't have a line that starts with **Answer**")
    return text


def _slug(name: str) -> str:
    return re.sub(r"[^\w-]+", "-", name.lower()).strip("-")[:60] or "topic"


def _file(topic, part: int) -> Path:
    return folder() / f"{_slug(topic.name)}-{topic.id}{f'-{part}' if part > 1 else ''}.md"


def _parts(topic) -> list[Path]:
    """The topic's files so far. Its id finds them again after a rename."""
    found = {}
    for path in folder().glob(f"*-{topic.id}*.md"):
        if match := re.search(rf"-{topic.id}(?:-(\d+))?\.md$", path.name):
            found[int(match[1] or 1)] = path
    return [found[n] for n in sorted(found)]


def add_cards(conn, topic_id: int, cards: list[tuple[str, str]], now: datetime) -> tuple[int, int]:
    """Write (question, answer) pairs into the topic's file and queue them. Returns how many were added, and how many it had."""
    topic = get_topic(conn, topic_id)
    parts = _parts(topic)
    texts = {path: path.read_text(encoding="utf-8") for path in parts}
    known = {}  # card -> where it is
    for path, text in texts.items():
        for section in re.split(r"(?=^## Card \d+$)", text, flags=re.MULTILINE):
            if (split := split_answer(section)) and (name := _CARD.match(section)):
                known[split] = (path, f"Card {name[1]}")
    number = max((int(n) for text in texts.values() for n in _CARD.findall(text)), default=0)
    room = PER_FILE - len(_CARD.findall(texts[parts[-1]])) if parts else 0
    fresh: dict[Path, list[str]] = {}
    written: dict[Path, list[str]] = {}
    skipped = 0
    for question, answer in cards:
        section = _section(number + 1, question, answer)
        if (split := split_answer(section)) in known:
            path, locator = known[split]
            if path in texts and locator not in fresh.setdefault(path, []):
                fresh[path].append(locator)  # in the file but maybe not in the reviews, as after going back to a backup
            else:
                skipped += 1
            continue
        number += 1
        if room <= 0:
            parts.append(_file(topic, len(parts) + 1))
            room = PER_FILE
        room -= 1
        written.setdefault(parts[-1], []).append(section)
        fresh.setdefault(parts[-1], []).append(f"Card {number}")
        known[split] = (parts[-1], f"Card {number}")
    try:
        folder().mkdir(parents=True, exist_ok=True)
        for path, sections in written.items():
            before = texts.get(path, f"# {topic.name}\n").rstrip("\n")
            copy = path.with_suffix(".tmp")
            copy.write_text(before + "\n\n" + "\n".join(sections), encoding="utf-8")
            copy.replace(path)
    except OSError as e:
        raise ValueError(f"can't write the card: {e.strerror or e}") from None
    done = [add_items(conn, topic_id, path, locators, now=now) for path, locators in fresh.items() if locators]
    return sum(added for added, _ in done), skipped + sum(there for _, there in done)


# --- Anki ---

_CLOZE = re.compile(r"\{\{c\d+::(.*?)(?:::(.*?))?\}\}", re.DOTALL)


def _plain(field: str) -> str:
    """An Anki field, which is HTML, as Markdown."""
    text = re.sub(r"<(script|style)\b.*?</\1>", "", field, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"\[sound:[^\]]*\]", "", text)
    text = re.sub(r"\[/?(?:latex|\$|\$\$)\]", lambda m: {"$": "$", "$$": "$$"}.get(m[0].strip("[]/"), ""), text)
    text = re.sub(r"<img\b[^>]*>", "[picture]", text, flags=re.IGNORECASE)
    text = re.sub(r"<(b|strong)>(.*?)</\1>", r"**\2**", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<li\b[^>]*>", "\n- ", text, flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>|</(?:div|p|li|ul|ol|tr|h\d)>|<(?:div|p)\b[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]*>", "", text)).replace("\xa0", " ")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(line.rstrip() for line in text.split("\n"))).strip()


def _card(fields: list[str]) -> tuple[str, str] | None:
    """A note as one card: a cloze with its gaps opened, or the first field against the others."""
    front = fields[0] if fields else ""
    rest = [part for part in map(_plain, fields[1:]) if part]
    if _CLOZE.search(front):
        question = _plain(_CLOZE.sub(lambda m: f"[{m[2] or '…'}]", front))
        rest.insert(0, _plain(_CLOZE.sub(lambda m: m[1], front)))
    else:
        question = _plain(front)
    question = re.sub(r"^(\s*)\*\*\s*((?:answer|solution|model answer)\b)", r"\1\2", question, flags=re.IGNORECASE | re.MULTILINE)
    return (question[:MAX_SIDE], "\n\n".join(rest)[:MAX_SIDE]) if question and rest else None


def _apkg(path: Path) -> list[list[str]]:
    with zipfile.ZipFile(path) as deck, TemporaryDirectory() as tmp:
        names = set(deck.namelist())
        if "collection.anki21b" in names:
            try:
                from compression import zstd  # Python 3.14
            except ImportError:
                raise ValueError("this deck is in Anki's newest format: export it again with"
                                 ' "Support older Anki versions" ticked, or as "Notes in Plain Text"') from None
            data = zstd.decompress(deck.read("collection.anki21b"))
        else:
            name = next((n for n in ("collection.anki21", "collection.anki2") if n in names), None)
            if name is None:
                raise ValueError("this isn't an Anki deck")
            if deck.getinfo(name).file_size > MAX_DECK:
                raise ValueError("this deck is too large")
            data = deck.read(name)
        file = Path(tmp) / "deck.db"
        file.write_bytes(data)
        conn = sqlite3.connect(file)
        try:
            rows = conn.execute("SELECT flds FROM notes ORDER BY id LIMIT ?", (MAX_CARDS + 1,)).fetchall()
        finally:
            conn.close()
    return [flds.split("\x1f") for (flds,) in rows]


def _text(path: Path) -> list[list[str]]:
    """Anki's "Notes in Plain Text", or any file with a question, a tab or semicolon, and an answer on each line."""
    import csv
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    separator, as_html, skip = "", False, set()
    lines = text.split("\n")
    while lines and (match := re.match(r"#([\w ]+):(.*)", lines[0])):
        key, value = match[1].strip().lower(), match[2].strip()
        if key == "separator":
            separator = {"tab": "\t", "comma": ",", "semicolon": ";", "pipe": "|", "space": " ", "colon": ":"}.get(value.lower(), value[:1])
        elif key == "html":
            as_html = value.lower() == "true"
        elif key.endswith(" column") and value.isdigit():  # the tags, deck, notetype and guid columns aren't content
            skip.add(int(value) - 1)
        lines.pop(0)
    body = "\n".join(lines)
    separator = separator or ("\t" if "\t" in body else ";" if ";" in body else ",")
    csv.field_size_limit(10_000_000)
    rows = [[cell for n, cell in enumerate(row) if n not in skip] for row in csv.reader(body.splitlines(True), delimiter=separator) if row]
    return rows if as_html else [[html.escape(cell).replace("\n", "<br>") for cell in row] for row in rows]


def read_deck(path: Path) -> list[tuple[str, str]]:
    """The cards of an .apkg or .colpkg deck, or of a text file."""
    try:
        notes = _apkg(path) if path.suffix.lower() in (".apkg", ".colpkg") else _text(path)
    except FileNotFoundError:
        raise ValueError(f"no such file: {path}") from None
    except (OSError, zipfile.BadZipFile, sqlite3.Error, RuntimeError) as e:
        raise ValueError(f"can't read {path.name}: {e}") from None
    except Exception as e:  # csv.Error, zstd errors
        if isinstance(e, ValueError):
            raise
        raise ValueError(f"can't read {path.name}: {e}") from None
    if len(notes) > MAX_CARDS:
        raise ValueError(f"more than {MAX_CARDS} notes: import one deck at a time")
    cards = [card for card in map(_card, notes) if card]
    if not cards:
        raise ValueError(f"no question and answer pairs in {path.name}")
    return cards
