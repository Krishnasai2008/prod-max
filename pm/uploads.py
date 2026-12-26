"""Files dropped into the app. A browser never says where a file came from, so pm keeps its own copy to review from."""
import re
import secrets
import time
from pathlib import Path

MAX_BYTES = 200_000_000
OLD = 86_400  # a calendar or deck is only read once: its copy goes after a day


def clean_name(name: str) -> str:
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*#]', " ", name.replace("\\", "/").rsplit("/", 1)[-1])  # '#' separates a section in pm study add
    name = " ".join(name.split()).strip(". ")
    stem, dot, suffix = name.rpartition(".")
    if not dot or not stem or not re.fullmatch(r"\w{1,10}", suffix):
        raise ValueError("the file needs a name with an ending, like notes.md")
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem):
        stem += "_"
    return f"{stem[:120].rstrip()}.{suffix}"


def _same(a: Path, b: Path) -> bool:
    """By what is in them. filecmp.cmp remembers its answers by size and time, and Windows' clock is too coarse for that."""
    if a.stat().st_size != b.stat().st_size:
        return False
    with open(a, "rb") as f, open(b, "rb") as g:
        while chunk := f.read(1 << 20):
            if chunk != g.read(1 << 20):
                return False
    return True


def save(data_dir: Path, name: str, stream, length: int, same: str | None = None, once: bool = False) -> Path:
    """Keep the file under its name. When another file has that name: same='replace' overwrites it (a new version of the
    notes), same='both' picks a free name, and None raises FileExistsError so the person can say. once: only to be read now."""
    if not 0 < length <= MAX_BYTES:
        raise ValueError("the file is empty" if length <= 0 else f"the file is over {MAX_BYTES // 1_000_000} MB")
    folder = data_dir / ("imports" if once else "files")
    folder.mkdir(parents=True, exist_ok=True)
    if once:
        for old in folder.iterdir():
            if old.is_file() and time.time() - old.stat().st_mtime > OLD:
                old.unlink(missing_ok=True)
        same = "replace"
    dest = folder / clean_name(name)
    part = folder / f".{secrets.token_hex(8)}.part"
    try:
        with open(part, "xb") as f:
            left = length
            while left:
                chunk = stream.read(min(left, 1 << 20))
                if not chunk:
                    raise ValueError("the upload was cut short")
                f.write(chunk)
                left -= len(chunk)
        if dest.exists() and not _same(part, dest):
            if same == "both":
                dest = next(p for n in range(2, 10_000) if not (p := folder / f"{dest.stem} ({n}){dest.suffix}").exists())
            elif same != "replace":
                raise FileExistsError(f"pm already has a different {dest.name}")
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)
    return dest
