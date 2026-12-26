"""The app, the background service, settings, setup and backups."""
import json
import platform
import re
import signal
import subprocess
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path

from urllib.request import urlopen

from pm import accuracy, copies, demo, feeds, launcher, lh, login as sites, qr, service, system, tools
from pm.client import link as _link, ping as _ping, post as _post
from pm.cli.common import _full, _netrc_path, _now, _version
from pm.db import SEEN, backup, default_path, extras, get_setting, put_setting, set_setting, settings, unknown_setting
from pm.files import roots as watch_roots
from pm.llm import command as llm_command
from pm.setup import Setup, Stopped, interactive
from pm.watch import loop, tick
from pm.web import PORT, serve


def _backup_cmd(args, conn, now: datetime) -> int | None:
    if args.list:
        found = copies.copies(conn)
        for path in found:
            print(path.name)
        print(f"in {copies.folder(conn)}" if found else "no daily copies yet: pm watch makes one a day (pm watch --install)")
        return 0
    if args.restore:
        kept = copies.restore(conn, args.restore, now)
        print(f"back to {args.restore}. What was there before is in {kept}")
        return 0
    dest = (_full(args.file) if args.file
            else Path(default_path()).parent / "backups" / f"pm-{now:%Y%m%d-%H%M%S}.db")
    backup(conn, dest)
    print(f"saved {dest}")


def _phone_cmd(args, conn, now: datetime) -> int | None:
    url = f"http://127.0.0.1:{args.port}"
    if not _ping(url):
        if args.state == "off":
            set_setting(conn, "phone", "off")
            print("phone access is off")
            return 0
        raise ValueError("start the app first: pm ui (or pm ui --install to have it always)")
    if args.state == "off":
        _post(url, "/api/phone", {"on": False})
        print("phone access is off, and phones that were connected have to scan again")
        return 0
    link = _post(url, "/api/phone", {"on": True})["url"]
    print(qr.text(link))
    print(f"\nScan it with your phone's camera, or open {link}\nThe link works once, for ten minutes; the phone stays connected.")
    print("Both have to be on the same Wi-Fi. If the page doesn't open, allow pm (Python) in this computer's firewall.\n"
          "The connection isn't encrypted: use it on a network you trust, not in a café. Turn it off with pm phone off.")


def _show(link: str, no_open: bool = False) -> None:
    if not no_open and webbrowser.open(link):
        return
    if interactive():  # never into a service's log
        print(f"open {link}\n(that link works once; the browser that opened it stays connected)", flush=True)


def _app_cmd(args, conn, now: datetime) -> int | None:
    if args.add:
        print(f"pm is in your applications now ({launcher.add()})")
    elif args.stop:
        print("the app is stopped" if launcher.stop(args.port) else "the app isn't running")
    elif args.remove:
        print("the icon is gone" if launcher.remove() else "there was no icon")
    else:
        _show(_link(launcher.start(args.port)))


def _demo_cmd(args, conn, now: datetime) -> int | None:
    port = args.port or demo.free_port()
    url = f"http://127.0.0.1:{port}"

    def ready(link: str) -> None:
        print(f"an example term, on {url}. Nothing in it touches your own data; it is gone when you press Ctrl-C.", flush=True)
        _show(link, args.no_open)
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # closed from outside: still take the folder away
    with demo.folder(args.folder, now) as path:
        return serve(path, port, _now, ready, idle=demo.IDLE)


def _doctor_cmd(args, conn, now: datetime) -> int | None:
    _doctor(conn, now)


def _show_settings(args, conn, now: datetime) -> int | None:
    current = settings(conn)
    if args.key is not None and args.key not in current:
        raise ValueError(unknown_setting(args.key))
    for key, value in current.items():
        if args.key in (None, key):
            print(f"{key} = {value}")


def _change_setting(args, conn, now: datetime) -> int | None:
    put_setting(conn, args.key, args.value)
    print(f"{args.key} = {args.value}")
    if args.key == "watch":
        for root in watch_roots(conn):
            if not root.is_dir():
                print(f"note: {root} isn't a folder (yet), so nothing is indexed from it")


def _set_cmd(args, conn, now: datetime) -> int | None:
    return _show_settings(args, conn, now) if args.value is None else _change_setting(args, conn, now)


def _watch_cmd(args, conn, now: datetime) -> int | None:
    if args.install:
        for line in service.install("pm-watch"):
            print(line)
    elif args.once:
        lines, _ = tick(conn, now, None, _netrc_path())
        for line in lines:
            print(line)
        if not lines:
            print("nothing new")
    else:
        return loop(default_path(), _netrc_path())


def _ui_cmd(args, conn, now: datetime) -> int | None:
    if args.install:
        for line in service.install("pm-ui"):
            print(line)
        return 0
    url = f"http://127.0.0.1:{args.port}"

    def ready(link: str) -> None:
        print(f"pm ui on {url}", flush=True)
        _show(link, args.no_open)

    try:
        return serve(default_path(), args.port, _now, ready)
    except OSError:
        if _ping(url):
            print(f"pm ui is already running: {url}")
            _show(_link(url), args.no_open)
            return 0
        raise ValueError(f"port {args.port} is in use; try pm ui --port {args.port + 1}") from None


def _setup_cmd(args, conn, now: datetime) -> int | None:
    if not args.yes and not interactive():
        raise ValueError("pm setup asks questions, so run it in a terminal, or use pm setup --yes")
    Setup(conn, yes=args.yes, netrc_path=_netrc_path()).run()


def _login_cmd(args, conn, now: datetime) -> int | None:
    url = args.url or get_setting(conn, "notes_url", "")
    if not url:
        raise ValueError("give the site's address: pm login https://your-site.pages.dev")
    sites.host_of(url)
    hub = get_setting(conn, "versus_url", "").rstrip("/") == url.rstrip("/") != get_setting(conn, "notes_url", "").rstrip("/")
    try:
        Setup(conn, netrc_path=_netrc_path()).login(url, scoreboard=hub)
    except Stopped:
        print()
        return 1


def _service_cmd(args, conn, now: datetime) -> int | None:
    for name in [f"pm-{args.which}"] if args.which else list(service.UNITS):
        _service(conn, now, args.action, name)


def _report_cmd(args, conn, now: datetime) -> int | None:
    """Counts only: no titles, courses, paths or addresses, so it can be shown to anybody."""
    def count(sql: str, *values) -> int:
        return conn.execute(sql, values).fetchone()[0]
    since = (now - timedelta(days=13)).date().isoformat()
    first = conn.execute("SELECT min(created) FROM tasks").fetchone()[0]
    active = count("SELECT count(DISTINCT day) FROM (SELECT substr(created, 1, 10) AS day FROM tasks UNION ALL SELECT substr(done_at, 1, 10)"
                   " FROM tasks WHERE done_at IS NOT NULL UNION ALL SELECT substr(start, 1, 10) FROM sessions"
                   " UNION ALL SELECT substr(ts, 1, 10) FROM reviews) WHERE day >= ?", since)
    print(f"pm {_version()}, {platform.system()} {platform.release()}, Python {platform.python_version()}")
    print(f"first task {(now - datetime.fromisoformat(first)).days} days ago, used on {active} of the last 14 days" if first else "no tasks yet")
    print(f"tasks: {count('SELECT count(*) FROM tasks')} added, {count('SELECT count(*) FROM tasks WHERE done_at IS NOT NULL AND dropped=0')} finished,"
          f" {count('SELECT count(*) FROM tasks WHERE dropped=1')} dropped, {count('SELECT count(*) FROM tasks WHERE due IS NOT NULL')} with a due date")
    print(f"time: {count('SELECT count(*) FROM sessions WHERE logged=0')} timers, {count('SELECT count(*) FROM sessions WHERE logged=1')} logged by hand")
    print(f"study: {count('SELECT count(*) FROM topics')} topics, {count('SELECT count(*) FROM items')} items, {count('SELECT count(*) FROM reviews')} reviews")
    used = [("repeating tasks", count("SELECT count(*) FROM tasks WHERE repeat IS NOT NULL")), ("days off", count("SELECT count(*) FROM days_off")),
            ("a calendar", count("SELECT count(*) FROM calendar_seen")), ("a followed calendar", count("SELECT count(*) FROM calendars")),
            ("file search", count("SELECT count(*) FROM files")), ("the phone", get_setting(conn, "phone", "off") == "on"),
            ("a model", bool(get_setting(conn, "llm_cmd", ""))), ("a notes site", bool(get_setting(conn, "notes_url", ""))),
            ("the background service", _daemon_state(conn, now)[0] == "running"), *((name, True) for name in extras(conn))]
    print("uses: " + (", ".join(name for name, n in used if n) or "nothing else yet"))
    a = accuracy.measure(conn, now.date())
    print(f"forecasts: {a.slipped} of {a.n} deadlines slipped, {a.expected:.1f} expected"
          + (f"; guesses {round(a.yours * 100)}% off, corrected {round(a.pms * 100)}% off" if a.guesses else ""))
    print("(only counts, and nothing was sent: paste it where you want to)")


def _daemon_state(conn, now: datetime) -> tuple[str, str]:
    """("running" | "stopped" | "never", when it was last seen)."""
    seen = get_setting(conn, SEEN, "")
    try:
        ago = now - datetime.fromisoformat(seen) if seen else None
    except ValueError:
        ago = None
    if ago is None:
        return "never", ""
    return ("running" if timedelta(0) <= ago < timedelta(minutes=3) else "stopped"), seen.replace("T", " ")


def _forget_daemon(conn, now: datetime, name: str) -> None:
    """Stopped on purpose just now: its last tick shouldn't still read as running for minutes."""
    if name == "pm-watch" and get_setting(conn, SEEN, ""):
        set_setting(conn, SEEN, (now - timedelta(minutes=3)).isoformat(timespec="seconds"))


def _service(conn, now: datetime, action: str, name: str) -> None:
    there = service.installed(name)
    if action == "install":
        for line in service.install(name):
            print(line)
    elif action == "status":
        running = _ping(f"http://127.0.0.1:{PORT}") if name == "pm-ui" else _daemon_state(conn, now)[0] == "running"
        print(f"{name:<9} {'running' if running else 'not running'}, "
              + ("starts at login" if there else "doesn't start at login"))
    elif not there and name == "pm-ui" and action in ("stop", "restart") and _ping(f"http://127.0.0.1:{PORT}"):
        launcher.stop(PORT)  # started by pm app or in a terminal
        if action == "restart":
            launcher.start(PORT)
        print(f"{'restarted' if action == 'restart' else 'stopped'} the app")
    elif not there:
        print(f"{name} isn't installed: pm service install {name.removeprefix('pm-')}")
    elif action == "remove":
        service.uninstall(name)
        _forget_daemon(conn, now, name)
        print(f"removed {name}")
    else:
        done_it = service.stop(name) if action == "stop" else service.start(name)  # start also restarts
        verb = {"start": "started", "restart": "restarted", "stop": "stopped"}[action]
        if not done_it:
            raise ValueError(f"couldn't {action} {name}")
        if action == "stop":
            _forget_daemon(conn, now, name)
        print(f"{verb} {name}")


def _public_notes(conn) -> str | None:
    """The public GitHub repo that notes_dir is in, if it is in one. Asks GitHub, which has the repo already."""
    folder = get_setting(conn, "notes_dir", "")
    if not folder:
        return None
    try:
        origin = subprocess.run(["git", "-C", str(Path(folder).expanduser()), "remote", "get-url", "origin"], capture_output=True,
                                text=True, timeout=5, **system.QUIET).stdout.strip()
        found = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", origin)
        if found is None:
            return None
        with urlopen(f"https://api.github.com/repos/{found[1]}", timeout=5) as response:  # a private one is a 404
            return found[1] if json.loads(response.read()).get("private") is False else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _doctor(conn, now: datetime) -> None:
    path = default_path()
    size = f"{path.stat().st_size / 1e6:.1f} MB" if path.is_file() else "new"
    print(f"database    {path}  ({size})")
    state, seen = _daemon_state(conn, now)
    if state == "never":
        print("daemon      never ran: pm service install watch")
    elif state == "running":
        print("daemon      running")
    else:
        print(f"daemon      not running, last seen {seen}: pm service install watch")
    for root in watch_roots(conn):
        print(f"watching    {root}" + ("" if root.is_dir() else "  (not a folder)"))
    try:
        argv = llm_command(conn)
    except ValueError as e:
        print(f"model       llm_cmd can't be read: {e}")
    else:
        if argv is None:
            print("model       not set (optional): pm set llm_cmd 'COMMAND'")
        else:
            print(f"model       {argv[0]}" + ("" if system.which(argv[0]) else "  (not found on PATH)"))
    budget = get_setting(conn, "agent_daily_calls", "0")
    print(f"model jobs  {'off' if budget == '0' else budget + ' calls a day'}")
    print(f"notes site  {get_setting(conn, 'notes_url', '') or 'not set (optional): pm set notes_url URL'}")
    if repo := _public_notes(conn):
        print(f"            careful: your notes are in {repo}, which everyone can read on GitHub (notes-site/README.md says how to make it private)")
    print(f"learnharness  {lh.data_dir(conn) or 'not found (optional): pm set lh_dir FOLDER'}")
    for feed in feeds.feeds(conn):
        print(f"calendar    {feed['name']}: " + (f"{feed['error']}  (pm calendar)" if feed["error"] else f"last read {feed['checked'][:16].replace('T', ' ')}"))
    for tool in tools.tools():
        there = system.which(tool.name) is not None
        print(f"{'ok     ' if there else 'missing'}     {tool.name}: {tool.use}")
        if not there and (command := tools.install_command(tool)):
            print(f"            install it: {command}")
    print("still stuck?  https://github.com/Krishnasai2008/prod-max/issues/new/choose")
