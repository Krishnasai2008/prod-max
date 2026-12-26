"""What a language model or LearnHarness helps with."""
from datetime import datetime

from pm import agent, lh, suggest, system
from pm.cli.common import _plural, _where
from pm.llm import ask as llm_ask
from pm.study import find_topic, get_topic


def _suggest_cmd(args, conn, now: datetime) -> int | None:
    if (args.action is None) != (args.id is None):
        raise ValueError("usage: pm suggest [accept|reject ID]")
    if args.action == "accept":
        print(f"done: {suggest.accept(conn, args.id)}")
    elif args.action == "reject":
        suggest.reject(conn, args.id)
        print(f"rejected #{args.id}")
    else:
        found = suggest.open_suggestions(conn)
        if not found:
            print("no suggestions")
        for s in found:
            print(f"#{s.id}  {s.text}")


def _agent_add_cmd(args, conn, now: datetime) -> int | None:
    print(f"queued {args.kind} #{agent.enqueue(conn, args.kind, args.arg, now)}")


def _agent_ls_cmd(args, conn, now: datetime) -> int | None:
    found = agent.jobs(conn)
    if not found:
        print("no jobs")
    for j in found:
        line = f"#{j.id}  {j.kind}{'  ' + j.arg if j.arg else ''}  {j.status}  {j.calls} {_plural(j.calls, 'call')}"
        print(line + (f"  {j.result}" if j.result and j.status != "queued" else ""))
    print(f"budget: {agent.spent(conn, now)} of {agent.budget(conn)} calls used today")


def _agent_run_cmd(args, conn, now: datetime) -> int | None:
    if not agent.queued(conn):
        print("nothing queued")
    elif agent.budget_left(conn, now) <= 0:
        print("no budget left today (pm set agent_daily_calls N)")
    else:
        for line in agent.run(conn, now, lambda prompt: llm_ask(conn, prompt), args.limit):
            print(line)


def _agent_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "add": _agent_add_cmd,
        "ls": _agent_ls_cmd,
        "run": _agent_run_cmd,
    }
    return commands[args.agent_cmd](args, conn, now)


def _learn_cmd(args, conn, now: datetime) -> int | None:
    text = lh.opening(conn, find_topic(conn, args.topic, args.course).id, now, args.practice)
    print(text)
    if args.copy:
        print("copied" if system.copy(text) else "no clipboard tool found (wl-copy or xclip)")


def _lh_sync_cmd(args, conn, now: datetime) -> int | None:
    out = lh.sync(conn, now)
    if out.changed or not out.skipped:
        print(lh.summary_line(out))
    for line in out.skipped:
        print(line)


def _lh_ls_cmd(args, conn, now: datetime) -> int | None:
    found = lh.sessions(conn)
    if not found:
        print("no LearnHarness sessions (pm lh sync)")
        return 0
    for s in found:
        where = _where(get_topic(conn, s.topic_id)) if s.topic_id is not None else "-"
        when = f"{s.updated:%Y-%m-%d}" if s.updated else "-"
        print(f"{s.chat_id}  {s.kind}  {where}  {s.minutes}m  {when}  {s.error or s.title}")


def _lh_install_cmd(args, conn, now: datetime) -> int | None:
    folder, replaced = lh.install_plugin(conn)
    print(f"{'updated' if replaced else 'installed'} the pm plugin in {system.short(folder)}")
    print("enable it in LearnHarness: Settings → Community plugins → pm planner bridge,"
          " then restart LearnHarness")
    print("it needs pm ui running: pm ui --install")


def _lh_map_cmd(args, conn, now: datetime) -> int | None:
    if args.none == bool(args.topic):
        raise ValueError("usage: pm lh map CHAT TOPIC [--course C] | pm lh map CHAT --none")
    if args.none:
        lh.map_session(conn, args.chat, None)
        print(f"unmapped {args.chat}")
    else:
        topic = find_topic(conn, args.topic, args.course)
        lh.map_session(conn, args.chat, topic.id)
        print(f"mapped {args.chat} to {_where(topic)}")


def _lh_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "sync": _lh_sync_cmd,
        "ls": _lh_ls_cmd,
        "install": _lh_install_cmd,
        "map": _lh_map_cmd,
    }
    return commands[args.lh_cmd](args, conn, now)


def _llm_cmd(args, conn, now: datetime) -> int | None:
    print(llm_ask(conn, " ".join(args.words)))
