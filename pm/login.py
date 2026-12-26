"""Saving a site's login in ~/.netrc, and checking that the site accepts it."""
import netrc
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

_PLAIN = re.compile(r"[A-Za-z0-9._@+/=:,-]+")


def _word(value: str) -> str:
    if _PLAIN.fullmatch(value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _tokens(text: str) -> list[tuple[int, int, str]]:
    """(start, end, word) of a netrc file's words, read the way Python's netrc module reads them."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text[i].isspace():
            i += 1
            continue
        start, word, quoted = i, "", text[i] == '"'
        i += quoted
        while i < n and (text[i] != '"' if quoted else not text[i].isspace()):
            if text[i] == "\\" and i + 1 < n:
                i += 1
            word += text[i]
            i += 1
        i += quoted and i < n
        out.append((start, i, word))
    return out


def _without(text: str, host: str) -> str:
    """The file without host's entry. Comments, macros and every other machine stay as they are."""
    tokens, i, cut = _tokens(text), 0, []
    while i < len(tokens):
        start, _, word = tokens[i]
        if word.startswith("#"):
            line_end = text.find("\n", start)
            while i < len(tokens) and (line_end < 0 or tokens[i][0] < line_end):
                i += 1
            continue
        if word == "macdef":  # runs to the next blank line
            end = re.compile(r"\n[ \t]*\n").search(text, start)
            while i < len(tokens) and (end is None or tokens[i][0] < end.end()):
                i += 1
            continue
        if word != "machine" or i + 1 >= len(tokens):
            i += 1
            continue
        mine = tokens[i + 1][2] == host
        i += 2
        while i + 1 < len(tokens) and tokens[i][2] in ("login", "user", "account", "password"):
            i += 2
        if mine:
            cut.append((start, tokens[i - 1][1]))
    for start, end in reversed(cut):
        if text[end:end + 1] == "\n":
            end += 1
        text = text[:start] + text[end:]
    return text


def host_of(url: str) -> str:
    host = urlsplit(url).hostname
    if not url.startswith("https://") or not host:
        raise ValueError("give the site's address, like https://your-site.pages.dev")
    return host


def netrc_file(path: Path | None = None) -> Path:
    return path or Path.home() / ".netrc"


def saved_user(url: str, path: Path | None = None) -> str | None:
    try:
        found = netrc.netrc(netrc_file(path)).hosts.get(host_of(url))
    except (OSError, netrc.NetrcParseError):
        return None
    return found[0] if found and found[0] and found[2] else None


def save(url: str, user: str, password: str, path: Path | None = None) -> Path:
    """Add or replace the site's line; the file is readable by you alone afterwards."""
    host = host_of(url)
    if not user or not password:
        raise ValueError("a login needs a user name and a password")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in user + password):
        raise ValueError("a login can't hold line breaks or control characters")
    if ":" in user:
        raise ValueError("a user name can't hold a colon")
    target = netrc_file(path)
    try:
        target = target.resolve()  # a dotfiles symlink stays a symlink
        old = target.read_text(encoding="utf-8") if target.exists() else ""
        kept = _without(old, host)
        if kept and not kept.endswith("\n"):
            kept += "\n"
        line = f"machine {host} login {_word(user)} password {_word(password)}\n"
        # before a `default` entry: whatever follows that one is never reached
        at = next((start for start, _, word in _tokens(kept) if word == "default"), None)
        text = kept + line if at is None else kept[:at] + line + kept[at:]
        tmp = target.with_name(f"{target.name}.pm-tmp")
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            f.write(text)
        try:
            entry = netrc.netrc(tmp).hosts.get(host)
            if entry is None or (entry[0], entry[2]) != (user, password):
                raise ValueError(f"couldn't read the login back; add it to {target} by hand")
        except netrc.NetrcParseError as e:
            raise ValueError(f"{target} has a line pm can't read: {e.msg} (line {e.lineno})") from None
        else:
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"couldn't write {target}: {e}") from None
    return target


def check(url: str, path: Path | None = None, scoreboard: bool = False) -> None:
    """Raise ValueError with what is wrong when the site doesn't take the saved login."""
    from pm.stats import request  # stats pulls in most of pm; a login needs only this
    request(url, "/api/versus" if scoreboard else "/api/pm", path, what="login")
