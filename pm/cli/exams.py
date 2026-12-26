"""The question bank, past papers, mock tests and practice."""
import hashlib
import random
import sys
from datetime import datetime

from pm import bank, drafts, generators, mock, practice, system, templates, variants
from pm.cli.common import _ask_confidence, _full, _marks, _now, _plural, _read_lines, _where
from pm.grade import number as read_number
from pm.llm import ask as llm_ask
from pm.study import find_topic, get_topic
from pm.units import fmt_duration as d


def _mock_line(conn, m) -> str:
    status = m.status
    if status == "marked":
        r = mock.result(conn, m.id)
        status = f"marked {round(r.pct * 100)}%"
        if m.predicted is not None:
            status += f" (predicted {round(m.predicted * 100)}%)"
    n = len(mock.items(conn, m.id))
    return f"#{m.id}  {m.title}  {n} {'question' if n == 1 else 'questions'}  {status}"


def _mock_show(conn, mock_id: int) -> None:
    m = mock.get(conn, mock_id)
    r = mock.result(conn, mock_id)
    print(f"test #{m.id}  {m.title}")
    line = f"score {r.got:g} of {r.total:g} ({round(r.pct * 100)}%)"
    if r.predicted is not None:
        line += f"  predicted {round(r.predicted * 100)}%"
    print(line)
    if r.over_min:
        print(f"time: {d(r.over_min)} over")
    for topic_id, got, total in r.by_topic:
        name = get_topic(conn, topic_id).name if topic_id is not None else "-"
        print(f"  {name}  {got:g} of {total:g}")
    if r.said is not None:
        print(f"said {round(r.said * 100)}% on average, scored {round(r.pct * 100)}%")
    if r.unread:
        print(f"couldn't read your answer to: {', '.join(map(str, r.unread))}")
    if r.missed:
        print(f"missed: {', '.join(map(str, r.missed))} (pm mock retry {m.id})")


def _made(conn, mock_id: int) -> None:
    m = mock.get(conn, mock_id)
    n = len(mock.items(conn, mock_id))
    print(f"test #{m.id}: {n} {'question' if n == 1 else 'questions'}, {d(m.minutes)} (pm mock take {m.id})")


def _take(conn, mock_id: int, now) -> int:
    m = mock.get(conn, mock_id)
    if m.status in ("ready", "running"):
        mock.start(conn, mock_id, now)
        rows = mock.items(conn, mock_id)
        for item in rows:
            if (item.answer is not None and item.confidence is not None) or item.dont_know:  # no bet yet: ask again
                continue
            view = mock.view(conn, mock_id, item.pos)
            print(f"[{item.pos}/{len(rows)}] {view['topic'] or '-'}  {_marks(item.marks)}")
            print(view["prompt"])
            if view["void"]:
                continue
            if view["page"]:
                q = bank.get_question(conn, item.question_id)
                print(f"see page {q.locator[1:]} of {q.path.name}")
            for k, text in enumerate(view.get("options", [])):
                print(f"  {chr(ord('a') + k)}) {text}")
            try:
                answer = input("answer (blank = don't know, q quits): ").strip()
            except EOFError:
                answer = "q"
            if answer.lower() == "q":
                print(f"paused test #{mock_id} (pm mock take {mock_id})")
                return 0
            if not answer:
                mock.save(conn, mock_id, item.pos, dont_know=True)
                continue
            mock.save(conn, mock_id, item.pos, answer=answer)
            confidence = _ask_confidence()
            if confidence is None:
                print(f"paused test #{mock_id} (pm mock take {mock_id})")
                return 0
            mock.save(conn, mock_id, item.pos, confidence=confidence)
        mock.finish(conn, mock_id, now)
    if mock.get(conn, mock_id).status == "to mark":
        for item in mock.items(conn, mock_id):
            if item.score is not None or item.question_id is None:
                continue
            view = mock.view(conn, mock_id, item.pos)
            print(f"[{item.pos}] your answer:")
            print(item.answer or "")
            print("model answer:")
            print(view["key"] or "no model answer; check the paper's key")
            while True:
                try:
                    text = input(f"marks 0-{item.marks:g}: ").strip()
                except EOFError:
                    print(f"paused marking test #{mock_id} (pm mock take {mock_id})")
                    return 0
                try:
                    got = float(text)
                except ValueError:
                    continue
                if 0 <= got <= item.marks:
                    break
            mock.mark(conn, mock_id, item.pos, got, now)
    _mock_show(conn, mock_id)
    return 0


def _practise(conn, now, topic_id: int | None) -> int:
    rng = random.Random(now.isoformat())
    done = right = 0
    while True:
        served = practice.next_problem(conn, now, rng, topic_id)
        problem = served.problem
        print(f"{_where(get_topic(conn, served.topic_id))}  {problem.title}")
        print(problem.text)
        try:
            answer = input("answer (blank = don't know, q quits): ").strip()
        except EOFError:
            print()
            answer = "q"
        if answer.lower() == "q":
            break
        confidence = None
        if answer:
            confidence = _ask_confidence()
            if confidence is None:
                break
        now = _now()
        verdict = practice.submit(conn, topic_id=served.topic_id, gen=problem.gen, seed=problem.seed,
                                  variant=problem.variant, answer=answer, confidence=confidence,
                                  dont_know=not answer, seconds=None, now=now)
        done += 1
        right += verdict.correct
        if not answer:
            print(f"the answer is {verdict.key}")
        elif verdict.correct:
            print("right")
        else:
            if not verdict.readable:
                print("couldn't read your answer" + (" as a number" if problem.kind == "number" else ""))
            print(f"wrong: the answer is {verdict.key}")
        print(verdict.steps)
        print()
    print(f"practised {done}, {right} right" if done else "practised 0")
    return 0


def _q_add_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.topic, args.course)
    if args.tol is not None and args.number is None:
        raise ValueError("--tol goes with --number")
    if args.correct is not None and args.choice is None:
        raise ValueError("--correct goes with --choice")
    kind, expected = "open", None
    if args.number is not None:
        kind = "number"
        try:
            expected = {"value": float(read_number(args.number)),
                        "tol": float(read_number(args.tol)) if args.tol else 0}
        except OverflowError:
            raise ValueError("that number is too large") from None
    elif args.choice is not None:
        try:
            correct = [int(x) for x in (args.correct or "").replace(" ", "").split(",") if x]
        except ValueError:
            raise ValueError("--correct takes option numbers, like 2 or 1,3") from None
        kind = "choice"
        expected = {"options": [o.strip() for o in args.choice.split(";")], "correct": correct}
    ref = hashlib.sha1(args.prompt.encode()).hexdigest()[:12]
    qid = bank.add_question(conn, origin="manual", ref=ref, prompt=args.prompt, now=now,
                            trust="source", topic_id=topic.id, answer=args.answer, kind=kind,
                            expected=expected, marks=args.marks)
    print(f"question #{qid} added to {topic.name}")


def _q_import_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.topic, args.course)
    path = _full(args.file)
    added, skipped = bank.import_note(conn, path, topic.id, now)
    if not added and not skipped:
        print("no sections with an answer in that file")
    else:
        tail = f" ({skipped} already there)" if skipped else ""
        print(f"added {added} {'question' if added == 1 else 'questions'} to {topic.name}{tail}")


def _q_ls_cmd(args, conn, now: datetime) -> int | None:
    found = bank.questions(conn, course=args.course)
    if not found:
        print("no questions")
    for q in found:
        topic = get_topic(conn, q.topic_id) if q.topic_id is not None else None
        where = f"{topic.course or '-'}/{topic.name}" if topic else "-"
        first = q.prompt.strip().splitlines()[0][:60]
        print(f"#{q.id}  {where}  {q.trust}  {q.kind}  {_marks(q.marks)}  {first}")


def _q_retire_cmd(args, conn, now: datetime) -> int | None:
    bank.retire(conn, args.id, " ".join(args.reason))
    print(f"retired #{args.id}")


def _q_restore_cmd(args, conn, now: datetime) -> int | None:
    bank.restore(conn, args.id)
    print(f"restored #{args.id}")


def _q_review_cmd(args, conn, now: datetime) -> int | None:
    found = bank.to_check(conn)
    if not found:
        print("no questions need a look")
        return 0
    for q, s in found:
        tries = "1 try" if s.attempts == 1 else f"{s.attempts} tries"
        print(f"#{q.id}  {', '.join(s.flags)}  {q.trust}  {tries}, mean {round(s.mean * 100)}%"
              f"  {q.prompt.splitlines()[0][:80]}")
    print("retire one with: pm q retire ID reason")


def _q_vary_cmd(args, conn, now: datetime) -> int | None:
    added, dropped = variants.make(conn, args.id, now, lambda prompt: llm_ask(conn, prompt),
                                   min(args.n, 10))
    print(f"{added} {_plural(added, 'variant')} of #{args.id} added, {dropped} dropped")


def _q_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "add": _q_add_cmd,
        "import": _q_import_cmd,
        "ls": _q_ls_cmd,
        "retire": _q_retire_cmd,
        "restore": _q_restore_cmd,
        "review": _q_review_cmd,
        "vary": _q_vary_cmd,
    }
    return commands[args.q_cmd](args, conn, now)


def _paper_add_cmd(args, conn, now: datetime) -> int | None:
    path = _full(args.file) if args.file else None
    pid = bank.add_paper(conn, args.course, args.title, now, path=path, minutes=args.minutes)
    print(f"paper #{pid} {args.title.strip()}")


def _paper_draft_cmd(args, conn, now: datetime) -> int | None:
    sys.stdout.write(drafts.paper_outline(conn, args.id, lambda prompt: llm_ask(conn, prompt)))
    print("review this list before importing it: marks and topics are the model's guesses",
          file=sys.stderr)


def _paper_import_cmd(args, conn, now: datetime) -> int | None:
    added, skipped, errors = bank.import_paper(conn, args.id, _read_lines(args.file), now)
    tail = f" ({skipped} already there)" if skipped else ""
    print(f"added {added} {'question' if added == 1 else 'questions'}{tail}")
    for line in errors:
        print(line)
    return 1 if errors else 0


def _paper_ls_cmd(args, conn, now: datetime) -> int | None:
    found = bank.papers(conn)
    if not found:
        print("no papers")
    for paper in found:
        n = len(bank.questions(conn, paper_id=paper.id))
        print(f"#{paper.id}  {paper.course}  {paper.title}  {n} {'question' if n == 1 else 'questions'}"
              f"  {d(paper.minutes) if paper.minutes else '-'}")


def _paper_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "add": _paper_add_cmd,
        "draft": _paper_draft_cmd,
        "import": _paper_import_cmd,
        "ls": _paper_ls_cmd,
    }
    return commands[args.paper_cmd](args, conn, now)


def _mock_new_cmd(args, conn, now: datetime) -> int | None:
    if args.paper is None and not args.course:
        raise ValueError("give --course or --paper")
    mid = mock.build(conn, args.course, now, random.Random(now.isoformat()), n=args.n,
                     minutes=args.minutes, paper_id=args.paper)
    _made(conn, mid)


def _mock_take_cmd(args, conn, now: datetime) -> int | None:
    mid = args.id if args.id is not None else mock.in_progress(conn)
    if mid is None:
        raise ValueError("no test in progress (pm mock ls)")
    return _take(conn, mid, now)


def _mock_ls_cmd(args, conn, now: datetime) -> int | None:
    found = mock.mocks(conn)
    if not found:
        print("no tests")
    for m in found:
        print(_mock_line(conn, m))


def _mock_show_cmd(args, conn, now: datetime) -> int | None:
    _mock_show(conn, args.id)


def _mock_retry_cmd(args, conn, now: datetime) -> int | None:
    _made(conn, mock.retry(conn, args.id, now, random.Random(now.isoformat())))


def _mock_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "new": _mock_new_cmd,
        "take": _mock_take_cmd,
        "ls": _mock_ls_cmd,
        "show": _mock_show_cmd,
        "retry": _mock_retry_cmd,
    }
    return commands[args.mock_cmd](args, conn, now)


def _practice_cmd(args, conn, now: datetime) -> int | None:
    words = args.words
    if words and words[0] in ("link", "unlink"):
        if len(words) != 2 or not args.topic:
            raise ValueError(f"usage: pm practice {words[0]} GEN --topic TOPIC [--course C]")
        topic = find_topic(conn, args.topic, args.course)
        if words[0] == "link":
            practice.link(conn, topic.id, words[1])
            print(f"linked {words[1]} to {_where(topic)}")
        else:
            practice.unlink(conn, topic.id, words[1])
            print(f"unlinked {words[1]} from {_where(topic)}")
    elif words == ["gens"]:
        errors = templates.sync(conn)
        pairs = practice.linked(conn)
        for gen_id in generators.ids():
            g = generators.info(gen_id)
            to = [_where(get_topic(conn, t)) for t, g2 in pairs if g2 == gen_id]
            print(f"{gen_id}  {g.TITLE}  {', '.join(g.VARIANTS)}" + (f"  → {', '.join(to)}" if to else ""))
        for line in errors:
            print(line)
    elif len(words) > 1 or args.topic:
        raise ValueError("usage: pm practice [TOPIC] [--course C]")
    else:
        topic_id = find_topic(conn, words[0], args.course).id if words else None
        return _practise(conn, now, topic_id)


def _template_cmd(args, conn, now: datetime) -> int | None:
    match args.template_cmd:
        case "check":
            print(templates.check_file(_full(args.file)))
        case "dir":
            folder = templates.folder_of(conn)
            if folder is None:
                raise ValueError("the database is in memory, so there is no templates folder")
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                raise ValueError(str(e)) from None
            print(folder)
        case "draft":
            templates.sync(conn)
            text = drafts.template(conn, args.question, lambda prompt: llm_ask(conn, prompt))
            path = drafts.save_template(conn, text)
            print(f"drafted t:{path.stem} in {system.short(path)}")
            print(f"read it, then: pm template approve {path.stem}")
        case "approve":
            path = drafts.approve_template(conn, args.name)
            print(f"approved t:{templates.parse(path.read_text(encoding='utf-8')).id}")
        case "ls":
            errors = templates.sync(conn)
            loaded = [g for g in generators.ids() if g.startswith("t:")]
            if not loaded and not errors:
                print(f"no templates in {templates.folder_of(conn)}")
            for gen_id in loaded:
                g = generators.info(gen_id)
                print(f"{gen_id}  {g.TITLE}  v{g.VERSION}")
            for line in errors:
                print(line)
