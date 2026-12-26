"""The pm command: which function runs each word, and what happens when one goes wrong."""
import argparse
import difflib
import sqlite3
import sys
from datetime import datetime

from pm import system
from pm.cli.app import (
    _app_cmd, _backup_cmd, _demo_cmd, _doctor_cmd, _login_cmd, _phone_cmd, _report_cmd, _service_cmd, _set_cmd, _setup_cmd, _ui_cmd,
    _watch_cmd,
)
from pm.cli.common import _now
from pm.cli.exams import _mock_cmd, _paper_cmd, _practice_cmd, _q_cmd, _template_cmd
from pm.cli.model import _agent_cmd, _learn_cmd, _lh_cmd, _llm_cmd, _suggest_cmd
from pm.cli.parser import _parser
from pm.cli.plan import _accuracy_cmd, _bias_cmd, _calendar_cmd, _energy_cmd, _off_cmd, _risk_cmd, _today_cmd, _week_cmd
from pm.cli.study import _card_cmd, _import_cmd, _review_cmd, _spot_cmd, _study_cmd, _topic_cmd
from pm.cli.tasks import (
    _add_cmd, _done_cmd, _drop_cmd, _edit_cmd, _link_cmd, _log_cmd, _ls_cmd, _reopen_cmd, _start_cmd, _stop_cmd, _time_cmd,
    _undo_cmd,
)
from pm.cli.work import _bug_cmd, _bugs_cmd, _find_cmd, _inbox_cmd, _run_cmd, _stats_cmd, _versus_cmd
from pm.db import connect, default_path

GROUPS = (
    ("Every day", "today add start stop done ls"),
    ("Tasks", "edit log time drop undo reopen link calendar"),
    ("The plan", "risk week accuracy bias energy off set"),
    ("Studying", "topic study card import review spot"),
    ("The app and the background", "app ui phone demo watch service"),
    ("Setting up and your data", "setup doctor login backup report help"),
    ("Exams and practice", "q paper mock practice template"),
    ("Code", "run bugs bug find"),
    ("Notes site and friends", "stats inbox versus"),
    ("Models and LearnHarness", "llm suggest agent learn lh"),
)
ALIASES = {"delete": "drop", "rm": "drop", "remove": "drop", "list": "ls", "tasks": "ls", "finish": "done", "finished": "done",
           "new": "add", "plan": "today", "next": "today", "settings": "set", "config": "set", "cal": "calendar", "anki": "import",
           "cards": "card", "web": "app", "open": "app", "example": "demo", "examples": "demo", "holiday": "off", "vacation": "off"}


def _overview() -> str:
    sub = next(a for a in _parser()._actions if isinstance(a, argparse._SubParsersAction))
    what = {a.dest: a.help for a in sub._choices_actions}
    lines = ["pm: a planner that learns how long things really take", ""]
    for title, names in GROUPS:
        lines.append(title)
        lines += [f"  {name:<10} {what[name]}" for name in names.split()]
        lines.append("")
    lines += ["Start here:  pm add \"physics lab\" --est 3h --due fri      then  pm start 1  and  pm done 1",
              "One command: pm help add          Everything in the browser: pm app"]
    return "\n".join(lines)


def _help_cmd(args, conn, now: datetime) -> int | None:
    if not args.command:
        print(_overview())
        return 0
    name = ALIASES.get(args.command, args.command)
    if name not in COMMANDS:
        raise ValueError(_unknown(args.command))
    _parser().parse_args([name, "--help"])


def _unknown(word: str) -> str:
    near = difflib.get_close_matches(word, [*COMMANDS, *ALIASES], 3, 0.6)
    near.sort(key=lambda name: sorted(name) != sorted(word))  # swapped letters are the likeliest slip: strat is start, not stats
    return f"there is no pm {word}" + (f": did you mean pm {ALIASES.get(near[0], near[0])}?" if near else "") + " (pm help lists them all)"


COMMANDS = {
    "undo": _undo_cmd,
    "accuracy": _accuracy_cmd,
    "week": _week_cmd,
    "app": _app_cmd,
    "demo": _demo_cmd,
    "report": _report_cmd,
    "off": _off_cmd,
    "calendar": _calendar_cmd,
    "card": _card_cmd,
    "import": _import_cmd,
    "phone": _phone_cmd,
    "help": _help_cmd,
    "add": _add_cmd,
    "edit": _edit_cmd,
    "link": _link_cmd,
    "drop": _drop_cmd,
    "start": _start_cmd,
    "stop": _stop_cmd,
    "log": _log_cmd,
    "done": _done_cmd,
    "time": _time_cmd,
    "ls": _ls_cmd,
    "reopen": _reopen_cmd,
    "backup": _backup_cmd,
    "doctor": _doctor_cmd,
    "risk": _risk_cmd,
    "bias": _bias_cmd,
    "energy": _energy_cmd,
    "today": _today_cmd,
    "set": _set_cmd,
    "topic": _topic_cmd,
    "study": _study_cmd,
    "q": _q_cmd,
    "paper": _paper_cmd,
    "mock": _mock_cmd,
    "practice": _practice_cmd,
    "suggest": _suggest_cmd,
    "agent": _agent_cmd,
    "learn": _learn_cmd,
    "lh": _lh_cmd,
    "template": _template_cmd,
    "review": _review_cmd,
    "spot": _spot_cmd,
    "run": _run_cmd,
    "bugs": _bugs_cmd,
    "bug": _bug_cmd,
    "stats": _stats_cmd,
    "versus": _versus_cmd,
    "inbox": _inbox_cmd,
    "find": _find_cmd,
    "watch": _watch_cmd,
    "ui": _ui_cmd,
    "setup": _setup_cmd,
    "login": _login_cmd,
    "service": _service_cmd,
    "llm": _llm_cmd,
}


def main(argv: list[str] | None = None) -> int:
    words = sys.argv[1:] if argv is None else argv
    system.log_output("pm-" + (words[0] if words and words[0].isalpha() else "cli"))
    system.utf8_output()
    words = list(words)
    if words and words[0] in ("-h", "--help"):
        words[0] = "help"
    if words and not words[0].startswith("-"):
        words[0] = ALIASES.get(words[0], words[0])
        if words[0] not in COMMANDS:
            print(f"error: {_unknown(words[0])}", file=sys.stderr)
            return 2
    args = _parser().parse_args(words)
    if args.cmd is None:
        args.cmd = "today"
    try:
        conn = connect(default_path())
    except (ValueError, OSError, sqlite3.Error) as e:
        print(f"error: can't open the database {default_path()}: {e}" if not isinstance(e, ValueError) else f"error: {e}", file=sys.stderr)
        return 1
    try:
        return COMMANDS[args.cmd](args, conn, _now()) or 0
    except (LookupError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except sqlite3.OperationalError as e:
        if "locked" not in str(e) and "busy" not in str(e):
            raise
        print("error: the database is busy (another pm is writing), try again", file=sys.stderr)
        return 1
    finally:
        conn.close()
