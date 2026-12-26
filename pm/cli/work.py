"""Failing commands, files, stats, the inbox and the scoreboard."""
import json
import shlex
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from pm import system, versus
from pm.bugs import episodes as bug_episodes, get_episode, record_run, set_tags, summary
from pm.cli.common import _netrc_path
from pm.db import DEFAULTS, get_setting, set_setting
from pm.files import find as find_files
from pm.inbox import BUSY, UNPUSHED, apply as apply_inbox
from pm.links import short
from pm.snap import diff, snapshot
from pm.stats import fetch_inbox, push, summary_now
from pm.tasks import running_task_id
from pm.units import fmt_duration as d


def _fails(n: int) -> str:
    return f"{n} fail" if n == 1 else f"{n} fails"


def _run_cmd(args, conn, now: datetime) -> int | None:
    argv = list(args.argv)
    if argv and argv[0] == "--":
        argv.pop(0)
    if not argv:
        raise ValueError("give a command, like pm run -- make test")
    cwd = Path.cwd()
    snap = snapshot(cwd)
    t0 = time.monotonic()
    try:
        code = subprocess.run(system.program(argv)).returncode
    except (FileNotFoundError, PermissionError):
        if system.windows() and argv[0].lower() in ("dir", "echo", "type", "copy", "del", "set", "call"):
            raise ValueError(f"{argv[0]} is part of the shell: pm run -- cmd /c {argv[0]} …") from None
        raise ValueError(f"command not found: {argv[0]}") from None
    except KeyboardInterrupt:
        return 130
    try:
        episode = record_run(conn, shlex.join(argv), str(cwd), now, time.monotonic() - t0,
                             system.crash_code(code), snap, running_task_id(conn),
                             differ=lambda a, b: diff(cwd, a, b))
    except (sqlite3.Error, ValueError, MemoryError) as e:  # the command's own exit code must survive
        print(f"pm: run not logged: {e}", file=sys.stderr)
        return code
    if episode is not None:
        lost = d(round((episode.lost_s or 0) / 60))
        if episode.tags:
            tail = f"[{', '.join(episode.tags)}]"
        else:
            tail = f"(tag it: pm bug {episode.id} <tag>)"
        print(f"pm: fixed bug #{episode.id} after {_fails(episode.fails)},"
              f" {lost} lost {tail}", file=sys.stderr)
    if system.windows():
        return code - 2**32 if code >= 2**31 else code  # the same bits, in the range exit() takes
    return code if code >= 0 else 128 - code


def _bugs_cmd(args, conn, now: datetime) -> int | None:
    s = summary(conn, now.date())
    if s.fixed == s.open == s.abandoned == 0:
        print("no bugs yet")
        return 0
    print(f"episodes {s.fixed + s.open + s.abandoned}: {s.fixed} fixed, {s.open} open,"
          f" {s.abandoned} abandoned  lost {d(round(s.lost_s / 60))}")
    tag_parts = [f"{tag} {n}" for tag, n in s.tags]
    if s.untagged:
        tag_parts.append(f"untagged {s.untagged}")
    if tag_parts:
        print(f"tags: {', '.join(tag_parts)}")
    if s.bursts:
        print(f"burst: {', '.join(f'{tag} {n}' for tag, n in s.bursts)} in 7 days")
    print("recent:")
    for ep in bug_episodes(conn):
        line = f"  #{ep.id}  {ep.status:<5}  {ep.cmd}  {_fails(ep.fails)}"
        if ep.lost_s is not None:
            line += f"  lost {d(round(ep.lost_s / 60))}"
        if ep.tags:
            line += f"  [{', '.join(ep.tags)}]"
        print(line + f"  {short(ep.cwd)}")


def _bug_cmd(args, conn, now: datetime) -> int | None:
    ep = get_episode(conn, args.id)
    if args.tags:
        tags = set_tags(conn, ep.id, [] if args.tags == ["none"] else args.tags)
        print(f"#{ep.id} tags: {', '.join(tags) if tags else 'none'}")
    else:
        print(f"#{ep.id} {ep.status}  {ep.cmd}  {short(ep.cwd)}")
        line = f"opened {ep.opened:%Y-%m-%d %H:%M}"
        if ep.closed:
            line += f"  closed {ep.closed:%Y-%m-%d %H:%M}"
        line += f"  {_fails(ep.fails)}"
        if ep.lost_s is not None:
            line += f"  lost {d(round(ep.lost_s / 60))}"
        print(line)
        print(f"tags: {', '.join(ep.tags) if ep.tags else 'none'}")
        print()
        print(ep.diff if ep.diff else "no diff (not a git repo, or not fixed)")


def _stats_cmd(args, conn, now: datetime) -> int | None:
    data = summary_now(conn, now)
    if not args.push:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    url = get_setting(conn, "notes_url", DEFAULTS["notes_url"])
    netrc_path = _netrc_path()
    sent = push(data, url, netrc_path)
    host = urlsplit(url).hostname or url
    print(f"pushed {max(1, round(sent / 1024))} KB to {host}")


def _versus_cmd(args, conn, now: datetime) -> int | None:
    url = get_setting(conn, "versus_url", DEFAULTS["versus_url"])
    if not url:
        print("versus is off: pm set versus_url https://the-scoreboard-site")
        return 0
    if args.sync:
        versus.sync(conn, now, url, _netrc_path())
    b = versus.cached(conn, now.date())
    if b is None:
        print("no scoreboard yet: pm versus --sync")
        return 0
    for line in versus.text(b):
        print(line)


def _inbox_cmd(args, conn, now: datetime) -> int | None:
    url = get_setting(conn, "notes_url", DEFAULTS["notes_url"])
    netrc_path = _netrc_path()
    lines = apply_inbox(conn, fetch_inbox(url, netrc_path), now)
    for line in lines:
        print(line)
    if BUSY in lines:  # what was applied is marked unpushed; the next run pushes it
        return 0
    if get_setting(conn, UNPUSHED, "") != "1":
        print("inbox empty")
        return 0
    sent = push(summary_now(conn, now), url, netrc_path)
    set_setting(conn, UNPUSHED, "")
    print(f"pushed {max(1, round(sent / 1024))} KB")


def _find_cmd(args, conn, now: datetime) -> int | None:
    hits = find_files(conn, " ".join(args.words), args.course)
    if not hits:
        print("no matches")
    for hit in hits:
        print(f"{short(hit.path)}  [{hit.course or '-'}]")
        print(f"    {' '.join(hit.snippet.split())}")  # PDFs keep their line breaks; one line reads better
