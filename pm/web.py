"""The local HTTP server behind pm ui: same-origin guard, static page, JSON API."""
import ipaddress
import json
import os
import re
import secrets
import socket
import sqlite3
import threading
import time
import traceback
from collections.abc import Callable, Mapping
from datetime import datetime
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, urlsplit

from pm import key as keys
from pm import demo, qr, uploads
from pm.api import Raw, handle
from pm.client import PORT  # noqa: F401  (known here to the rest)
from pm.db import connect, get_setting, set_setting

PHONE_EVERY = 15  # seconds between looks at the phone setting and the network
UI = Path(__file__).parent / "ui"

CSP = ("default-src 'self'; script-src 'self' https://cdn.jsdelivr.net/npm/mathjax@3.2.2/; "
       "style-src 'self' 'unsafe-inline'; "
       "font-src 'self' https://cdn.jsdelivr.net/npm/mathjax@3.2.2/; "
       "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
MAX_BODY = 65536
COOKIE_DAYS = 400  # the longest browsers keep one
LOCKED = "this browser isn't connected to pm yet: open pm from your applications, or run pm app in a terminal"
LOCKED_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>pm</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="light dark">
<link rel="stylesheet" href="/ui/app.css"></head><body><main id="screen"><div class="card"><h1>Connect this browser</h1>
<p>In a terminal, run</p><p><code>pm app</code></p><p>or open <b>pm</b> from your applications, if you put its icon there.</p>
<p class="muted">It opens this page again, signed in, and this browser stays connected. Other accounts on this computer can't
get in.</p></div></main></body></html>""".encode()
LOCKED_PHONE = re.sub(rb"<p>In a terminal.*</div>", b"<p>Scan a new code: on the computer, open Settings in pm, or run</p>"
                      b"<p><code>pm phone</code></p></div>", LOCKED_PAGE, flags=re.DOTALL)
_NAME = re.compile(r"[a-z0-9_-]+\.(html|css|js|svg|png|webmanifest)")
_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css",
          ".js": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png",
          ".webmanifest": "application/manifest+json"}


def _header(headers: Mapping[str, str], name: str) -> str | None:
    value = headers.get(name)
    if value is not None:
        return value
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            return value
    return None


def check(method: str, headers: Mapping[str, str], port: int, address: str = "127.0.0.1", kind: str = "application/json") -> str | None:
    """address is where the server listens; kind, what a POST has to carry (never what a plain form on another site can send)."""
    if method not in ("GET", "POST"):
        return "use GET or POST"
    hosts = [f"{address}:{port}"] + ([f"localhost:{port}"] if address == "127.0.0.1" else [])
    host = _header(headers, "Host")
    if host not in hosts:
        return "bad host"
    origin = _header(headers, "Origin")
    if origin is not None and origin not in [f"http://{name}" for name in hosts]:
        return "bad origin"
    if method == "POST":
        content_type = _header(headers, "Content-Type")
        if content_type is None or not content_type.startswith(kind):
            return f"send {kind}" if kind != "application/json" else "send json"
    return None


# What a phone may do: work with tasks and study. Never settings, files, folders or programs of the computer.
_ID = r"/\d+"
_PHONE = {
    "GET": re.compile(r"/api/(?:ping|state|finished|risk|accuracy|week|stats|study|lh|exam|versus|(?:review|spot)/next|practice(?:/next)?"
                      rf"|bugs(?:{_ID})?|tasks{_ID}/time|items{_ID}/(?:excerpt|page\.png)|questions{_ID}/page\.png|mocks{_ID})"),
    "POST": re.compile(rf"/api/(?:tasks(?:{_ID}/(?:edit|start|log|done|took|drop|reopen))?|sessions{_ID}(?:/drop)?|stop|energy|cards|notices/clear|guide/close"
                       rf"|items{_ID}/(?:review|suspend)|spots{_ID}/answer|practice/answer|topics(?:{_ID}/edit)?"
                       rf"|mocks(?:{_ID}/(?:start|finish|retry|items{_ID}(?:/mark)?))?)"),
}
NOT_ON_PHONE = "that works only on the computer pm runs on"


def lan_address() -> str | None:
    """This computer's address on the home or campus network. Nothing is sent: it only asks which way out there is."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.254.254.254", 9))
            address = s.getsockname()[0]
    except OSError:
        return None
    where = ipaddress.ip_address(address)
    return address if where.is_private and not where.is_loopback else None  # a public address would be the whole internet


class Server(ThreadingHTTPServer):
    # on Unix this only skips the wait after a restart; on Windows it would let two servers share the port, unnoticed
    allow_reuse_address = os.name != "nt"

    def __init__(self, *args):
        self.links = keys.Links()
        self.phones: Phones | None = None
        self.used = time.monotonic()  # when it was last asked for something
        super().__init__(*args)

    def server_bind(self) -> None:
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        TCPServer.server_bind(self)  # not HTTPServer's: it asks DNS for our name, which can take seconds offline
        self.server_name, self.server_port = self.server_address[:2]


def make_server(db_path: str | Path, port: int, now: Callable[[], datetime], key: str | None = None,
                phone_on: str | None = None, salt: str = "") -> Server:
    """key None lets every program on this computer in; serve never does that. phone_on: listen there, for phones."""
    address = phone_on or "127.0.0.1"
    if phone_on:
        key = keys.for_phones(key, salt)

    class Handler(BaseHTTPRequestHandler):
        timeout = 60  # a connection that says nothing doesn't hold its thread for ever

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._dispatch("PUT")

        def do_DELETE(self):
            self._dispatch("DELETE")

        def do_PATCH(self):
            self._dispatch("PATCH")

        def do_OPTIONS(self):
            self._dispatch("OPTIONS")

        def do_HEAD(self):
            self._dispatch("HEAD")

        def _dispatch(self, method: str) -> None:
            self.server.used = time.monotonic()
            target = urlsplit(self.path)
            path = target.path
            try:
                upload = path == "/api/upload"
                reason = check(method, self.headers, self.server.server_port, address,
                               "application/octet-stream" if upload else "application/json")
                if reason is not None:
                    status = 405 if reason == "use GET or POST" else 403
                    self._send(status, {"error": reason}, path)
                elif method == "GET" and path == "/" and (code := parse_qs(target.query).get("code")):
                    self._enter(code[-1])
                elif not self._known(path):
                    if path == "/":
                        self._send(401, LOCKED_PHONE if phone_on else LOCKED_PAGE, path, _TYPES[".html"])
                    else:
                        self._send(401, {"error": LOCKED}, path)
                elif phone_on and path.startswith("/api/") and not _PHONE[method].fullmatch(path):
                    self._send(403, {"error": NOT_ON_PHONE}, path)
                elif (method, path) == ("POST", "/api/link"):
                    self._send(200, {"code": server.links.new()}, path)
                elif (method, path) == ("POST", "/api/phone"):
                    self._phone(path)
                elif (method, path) == ("POST", "/api/quit"):
                    self._send(200, {}, path)
                    threading.Thread(target=self.server.shutdown, daemon=True).start()  # it waits for the loop this runs under
                elif (method, path) == ("POST", "/api/demo"):
                    self._demo(path)
                elif upload:
                    self._upload(method, path, target.query)
                elif path.startswith("/api/"):
                    self._api(method, path, target.query)
                elif method == "GET":
                    self._file(path)
                else:
                    self._send(404, {"error": "no such route"}, path)
            except Exception:
                traceback.print_exc()
                try:
                    self._send(500, {"error": "internal error"}, path)
                except Exception:
                    pass

        def _known(self, path: str) -> bool:
            """Whether this request may see path: it carries the key, or there is nothing private there."""
            if key is None or path == "/api/ping" or path.startswith("/ui/"):
                return True
            scheme, _, token = (self.headers.get("Authorization") or "").partition(" ")
            if scheme.lower() == "bearer" and keys.same(token, key):
                return True
            try:
                cookie = SimpleCookie(self.headers.get("Cookie") or "").get(self._cookie())
            except CookieError:
                return False
            return cookie is not None and keys.same(cookie.value, key)

        def _cookie(self) -> str:
            return f"pm_{self.server.server_port}"  # cookies ignore the port, and two pm uis have two keys

        def _enter(self, code: str) -> None:
            """The one-time link: trade its code for a cookie."""
            self.send_response(303)
            if key is not None and server.links.use(code):
                self.send_header("Set-Cookie", f"{self._cookie()}={key}; Path=/; Max-Age={COOKIE_DAYS * 86400}; HttpOnly; SameSite=Lax")
            self.send_header("Location", "/")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _body(self, path: str) -> dict | None:
            """The JSON object that was sent; None when it was refused (the answer is out already)."""
            try:
                length = max(0, int(self.headers.get("Content-Length") or 0))
            except ValueError:
                length = 0
            if length > MAX_BODY:
                self._send(413, {"error": "too large"}, path)
                return None
            if not length:
                return {}
            try:
                body = json.loads(self.rfile.read(length))
            except ValueError:
                body = None
            if not isinstance(body, dict):
                self._send(400, {"error": "send a json object"}, path)
                return None
            return body

        def _api(self, method: str, path: str, query_string: str) -> None:
            body = self._body(path) if method == "POST" else {}
            if body is None:
                return
            query = {key: values[-1] for key, values in parse_qs(query_string).items()}
            try:
                conn = connect(db_path)
            except (ValueError, OSError, sqlite3.Error) as e:
                self._send(503, {"error": f"can't open the database: {e}"}, path)
                return
            if phone_on:
                body.pop("open", None)  # Start opens a task's files on the computer; not from the sofa
            try:
                status, data = handle(conn, method, path, query, body, now())
            finally:
                conn.close()
            if phone_on and path == "/api/state" and status == 200:
                data["phone"] = True
            self._send(status, data, path)

        def _phone(self, path: str) -> None:
            """Turn phone access on, and give the link and the code to scan; or, with {"on": false}, off."""
            body = self._body(path)
            if body is None:
                return
            on = body.get("on") is not False
            conn = connect(db_path)
            try:
                if on and get_setting(conn, "phone", "off") != "on":
                    set_setting(conn, "phone_salt", secrets.token_hex(8))
                set_setting(conn, "phone", "on" if on else "off")
            finally:
                conn.close()
            phones = server.phones.sync() if server.phones else None
            if not on:
                self._send(200, {"on": False}, path)
                return
            if phones is None:
                self._send(400, {"error": "this computer isn't on a private network (Wi-Fi) right now, or the port is taken there"}, path)
                return
            host, at = phones.server_address[:2]
            url = f"http://{host}:{at}/?code={phones.links.new()}"
            self._send(200, {"on": True, "url": url, "svg": qr.svg(url)}, path)

        def _demo(self, path: str) -> None:
            try:
                self._send(200, {"url": demo.launch()}, path)
            except (ValueError, OSError) as e:
                self._send(400, {"error": str(e)}, path)

        def _upload(self, method: str, path: str, query_string: str) -> None:
            query = {name: values[-1] for name, values in parse_qs(query_string).items()}
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if method != "POST":
                    raise ValueError("use POST")
                saved = uploads.save(Path(db_path).parent, query.get("name", ""), self.rfile, length, query.get("same"), query.get("for") == "import")
            except FileExistsError as e:
                self.close_connection = True
                self._send(409, {"error": str(e)}, path)
            except (ValueError, OSError) as e:
                self.close_connection = True  # the rest of the file is still in the pipe
                self._send(400, {"error": str(e)}, path)
            else:
                self._send(200, {"path": str(saved)}, path)

        def _file(self, path: str) -> None:
            if path == "/":
                file = UI / "index.html"
            elif path.startswith("/ui/"):
                name = path[len("/ui/"):]
                if not _NAME.fullmatch(name) or not (UI / name).is_file():
                    self._send(404, {"error": "no such route"}, path)
                    return
                file = UI / name
            else:
                self._send(404, {"error": "no such route"}, path)
                return
            self._send(200, file.read_bytes(), path, _TYPES[file.suffix])

        def _send(self, status: int, payload, path: str, content_type=None) -> None:
            max_age = 0
            if isinstance(payload, Raw):
                data = payload.data
                content_type = payload.content_type
                max_age = payload.max_age
            elif isinstance(payload, dict):
                data = json.dumps(payload).encode("utf-8")
                content_type = "application/json; charset=utf-8"
            else:
                data = payload
            self.send_response(status)
            self.send_header("Content-Type", content_type or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            cache = "no-store" if path.startswith("/api/") else "no-cache"
            if max_age > 0:
                cache = f"private, max-age={max_age}"
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Security-Policy", CSP)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format, *args):
            pass

    server = Server((address, port), Handler)
    server.daemon_threads = True
    return server


class Phones:
    """The second server, on the network's address, there only while the phone setting is on. It follows the computer from
    one Wi-Fi to the next."""

    def __init__(self, db_path: str | Path, port: int, now: Callable[[], datetime], key: str):
        self._args = (db_path, port, now, key)
        self._lock = threading.Lock()
        self._server: Server | None = None
        self._salt = ""

    def sync(self) -> Server | None:
        """Start, move or stop it, as the setting and the network say."""
        with self._lock:
            try:
                conn = connect(self._args[0])
                try:
                    on = get_setting(conn, "phone", "off") == "on"
                    salt = get_setting(conn, "phone_salt", "")
                finally:
                    conn.close()
            except (ValueError, OSError, sqlite3.Error):
                return self._server
            address = lan_address() if on else None
            if self._server and (self._server.server_address[0], self._salt) != (address, salt):
                self._stop()
            if address and self._server is None:
                try:
                    self._server = make_server(*self._args, phone_on=address, salt=salt)
                except OSError:
                    return None
                self._salt = salt
                threading.Thread(target=self._server.serve_forever, daemon=True).start()
            return self._server

    def _stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._server = None

    def close(self) -> None:
        with self._lock:
            if self._server:
                self._stop()

    def watch(self, done: threading.Event) -> None:
        while not done.is_set():
            try:
                self.sync()
            except Exception:
                traceback.print_exc()
            done.wait(PHONE_EVERY)


def _stop_unused(server: Server, idle: float, done: threading.Event) -> None:
    while not done.wait(min(idle, 5)):
        if time.monotonic() - server.used > idle:
            server.shutdown()
            return


def serve(db_path: str | Path, port: int, now: Callable[[], datetime], ready: Callable[[str], None] | None = None,
          idle: float | None = None) -> int:
    """ready gets a link that signs a browser in, once the port is ours. idle: stop after so many seconds without a request."""
    key = keys.load(db_path)
    server = make_server(db_path, port, now, key)
    server.phones = Phones(db_path, port, now, key)
    done = threading.Event()
    threading.Thread(target=server.phones.watch, args=(done,), daemon=True).start()
    if idle is not None:
        threading.Thread(target=_stop_unused, args=(server, idle, done), daemon=True).start()
    try:
        if ready is not None:
            ready(f"http://127.0.0.1:{port}/?code={server.links.new()}")
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        done.set()
        server.phones.close()
        server.server_close()
    return 0
