"""The app's key. 127.0.0.1 is shared by every account on a computer, so the page and its API ask for a secret that only
the owner's account can read: a file next to the database. The browser gets it once, as a cookie, through a one-time link."""
import hashlib
import hmac
import os
import secrets
import time
from pathlib import Path

LINK_SECONDS = 600


def path_of(db_path: str | Path) -> Path:
    return Path(f"{db_path}.key")


def load(db_path: str | Path) -> str:
    """The key, made on first use."""
    path = path_of(db_path)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(secrets.token_urlsafe(32))
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)), encoding="ascii", errors="replace") as f:
            info = os.fstat(f.fileno())
            if hasattr(os, "getuid"):
                if info.st_uid != os.getuid():
                    raise ValueError(f"{path} belongs to someone else: delete it and start pm ui again")
                if info.st_mode & 0o077 and hasattr(os, "fchmod"):
                    os.fchmod(f.fileno(), 0o600)
            key = f.read().strip()
    except OSError as e:
        raise ValueError(f"can't read the app's key {path}: {e.strerror or e}") from None
    if len(key) < 32:
        raise ValueError(f"the app's key {path} is damaged: delete it and start pm ui again")
    return key


def for_phones(key: str, salt: str) -> str:
    """What a phone gets instead of the key itself: it travels over the Wi-Fi unencrypted, and opens less. A new salt, made
    each time phone access is turned on, locks out the phones that were connected before."""
    return hmac.new(key.encode(), f"phone {salt}".encode(), hashlib.sha256).hexdigest()


def same(a: str | None, b: str) -> bool:
    return a is not None and hmac.compare_digest(a.encode("utf-8", "replace"), b.encode())


class Links:
    """One-time codes that let a browser in. A code travels in an address, so it works once and not for long."""

    def __init__(self, clock=time.monotonic):
        self._until: dict[str, float] = {}
        self._clock = clock

    def new(self) -> str:
        now = self._clock()
        self._until = {code: until for code, until in self._until.items() if until > now}
        code = secrets.token_urlsafe(16)
        self._until[code] = now + LINK_SECONDS
        return code

    def use(self, code: str) -> bool:
        return self._until.pop(code, 0) > self._clock()
