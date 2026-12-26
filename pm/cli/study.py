"""Topics, reviews, cards and spot-the-error."""
from datetime import datetime
from pathlib import Path

from pm import cards, spot, system
from pm.cli.common import _ModelError, _ask_confidence, _ask_grade, _full, _now, _plural
from pm.evidence import misses, short_label
from pm.excerpt import default_pick, excerpt, outline, split_spec
from pm.links import short
from pm.llm import ask as llm_ask
from pm.study import (
    add_item, add_items, add_topic, calibration, calibration_sources, facets, find_topic, gap, get_item, get_topic, has_item,
    held, mastery, new_cap, next_topic, queue, rank, ready_courses, record_review, remove_item, rename_topic, studyable, suspend,
    topic_counts, topic_items, topics, track_file, untrack_file,
)


def _ask_line(count: int) -> int | None:
    while True:
        try:
            answer = input("which line is wrong? (q quits): ").strip()
        except EOFError:
            print()
            return None
        if answer.lower() == "q":
            return None
        try:
            value = int(answer)
        except ValueError:
            continue
        if 1 <= value <= count:
            return value


def _card_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.topic, args.course)
    added, _ = cards.add_cards(conn, topic.id, [(args.question, args.answer)], now)
    print(f"added a card to {topic.name}" if added else f"{topic.name} has that card already")


def _import_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.topic, args.course)
    added, skipped = cards.add_cards(conn, topic.id, cards.read_deck(_full(args.file)), now)
    print(f"added {added} {_plural(added, 'card')} to {topic.name}" + (f" ({skipped} already there)" if skipped else ""))


def _topic_add_cmd(args, conn, now: datetime) -> int | None:
    tid = add_topic(conn, args.name, course=args.course, exam_date=args.exam,
                    weight=args.weight, needs=args.needs)
    print(f"topic #{tid} {args.name}")


def _topic_rename_cmd(args, conn, now: datetime) -> int | None:
    topic = rename_topic(conn, find_topic(conn, args.name, args.course).id, args.new)
    print(f"topic #{topic.id} is now {topic.name}")


def _topic_ls_cmd(args, conn, now: datetime) -> int | None:
    all_topics = topics(conn)
    if not all_topics:
        print("no topics")
    counts = topic_counts(conn, now)
    for topic in all_topics:
        count = counts[topic.id][0]
        line = (f"#{topic.id}  {topic.course or '-'}/{topic.name}"
                f"  exam {topic.exam_date or '-'}  weight {topic.weight:g}"
                f"  mastery {round(mastery(conn, topic.id, now) * 100)}%  items {count}")
        if topic.prereqs:
            names = ", ".join(get_topic(conn, pid).name for pid in topic.prereqs)
            line += f"  needs {names}"
        print(line)


def _topic_file_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.name, args.course)
    try:
        path = Path(args.path).expanduser().resolve()
    except (OSError, RuntimeError) as e:
        raise ValueError(str(e)) from None
    shown = short(str(path))
    if args.rm:
        untrack_file(conn, topic.id, path)
        print(f"stopped tracking {shown} for {topic.name}")
    else:
        if not path.is_file():
            raise ValueError(f"no such file: {shown}")
        n = track_file(conn, topic.id, path)
        print(f"tracking {shown} for {topic.name} "
              + ("(sections unknown)" if n is None else f"({n} {_plural(n, 'section')})"))


def _topic_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "add": _topic_add_cmd,
        "rename": _topic_rename_cmd,
        "ls": _topic_ls_cmd,
        "file": _topic_file_cmd,
    }
    return commands[args.topic_cmd](args, conn, now)


def _study_add_cmd(args, conn, now: datetime) -> int | None:
    path, locator = split_spec(args.spec)
    if args.all:
        if locator is not None:
            raise ValueError("--all takes a file, not file#part")
        if args.prompt is not None:
            raise ValueError("--prompt needs a single item")
        try:
            sections = default_pick(outline(path))
        except (OSError, ValueError) as e:
            raise ValueError(str(e)) from None
        topic = find_topic(conn, args.topic, args.course)
        added, skipped = add_items(
            conn, topic.id, path, [s.locator for s in sections], now=now)
        if not added:
            print("nothing to add")
        else:
            tail = f" ({skipped} already there)" if skipped else ""
            noun = "item" if added == 1 else "items"
            print(f"added {added} {noun} to {topic.name}{tail}")
    else:
        try:
            excerpt(path, locator)
        except (OSError, ValueError) as e:
            raise ValueError(str(e)) from None
        topic = find_topic(conn, args.topic, args.course)
        if has_item(conn, topic.id, path, locator, args.prompt):
            raise ValueError(f"that item is already in {topic.name}")
        item_id = add_item(conn, topic.id, path, locator, now=now, prompt=args.prompt)
        print(f"item #{item_id} added to {topic.name}, due now")


def _study_ls_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.name, args.course)
    found = topic_items(conn, topic.id)
    if not found:
        print(f"no items in {topic.name}")
    for item in found:
        where = item.path.name + (f"#{item.locator}" if item.locator else "")
        print(f"#{item.id}  {item.prompt or where}" + ("  (suspended)" if item.suspended else ""))


def _study_rm_cmd(args, conn, now: datetime) -> int | None:
    if remove_item(conn, args.id):
        print(f"removed item #{args.id}")
    else:
        print(f"item #{args.id} has answers on record, so it is suspended instead"
              f" (pm study resume {args.id})")


def _study_suspend_cmd(args, conn, now: datetime) -> int | None:
    suspend(conn, args.id, args.study_cmd == "suspend")
    print(f"item #{args.id} {'suspended' if args.study_cmd == 'suspend' else 'is back in reviews'}")


def _study_next_cmd(args, conn, now: datetime) -> int | None:
    result = next_topic(conn, now)
    if result is None:
        print("no topics with an upcoming exam")
        return 0
    study_topic, unblocks = result
    line = (f"study next: {study_topic.course or '-'}/{study_topic.name}"
            f"  mastery {round(mastery(conn, study_topic.id, now) * 100)}%")
    if unblocks is not None:
        line += f"  (prerequisite of {unblocks.name})"
    print(line)
    if not studyable(conn, study_topic.id):
        print(f"  nothing in it yet: pm study add FILE --topic {system.quote(study_topic.name)}")
    print("ranking:")
    for pick in rank(conn, now)[:5]:
        print(f"  {pick.topic.course or '-'}/{pick.topic.name}  exam {pick.topic.exam_date}"
              f"  mastery {round(pick.mastery * 100)}%  score {pick.score:.2f}")


def _study_calib_cmd(args, conn, now: datetime) -> int | None:
    cal = calibration(conn)
    if cal.n == 0:
        print("no reviews yet")
        return 0
    sources = calibration_sources(conn)
    what = "answers" if len(sources) > 1 else "reviews"
    print(f"{what} {cal.n}  Brier {cal.brier:.3f}  (0 is perfect, 0.25 is always guessing 50%)")
    for lo, hi, count, mean, recall in cal.bins:
        print(f"  said {lo}-{hi}%: recalled {round(recall * 100)}% of {count}")
    difference = gap(cal)
    if difference > 0.1:
        print(f"you overrate yourself by {round(difference * 100)} points")
    elif difference < -0.1:
        print(f"you underrate yourself by {round(-difference * 100)} points")
    else:
        print("well calibrated")
    if len(sources) > 1:
        print("by source:")
        for name, c in sources:
            print(f"  {name}  {c.n}  Brier {c.brier:.3f}")


def _study_why_cmd(args, conn, now: datetime) -> int | None:
    topic = find_topic(conn, args.name, args.course)
    f = facets(conn, topic.id, now)
    print(f"{topic.course or '-'}/{topic.name}  mastery {round(f.mastery * 100)}%")
    if f.total:
        print(f"  coverage {round(f.coverage * 100)}% ({f.covered} of {f.total} sections)")
    else:
        print("  coverage - (no files tracked)")
    for name, part, unit, missing in (
            ("memory", f.memory, "item", "no items yet"),
            ("understanding", f.understanding, "answer", "no checks yet"),
            ("application", f.application, "answer", "no practice yet")):
        if part is None:
            print(f"  {name} - ({missing})")
        else:
            print(f"  {name} {round(part.value * 100)}% ({part.n} {_plural(part.n, unit)})")


def _study_misses_cmd(args, conn, now: datetime) -> int | None:
    found = misses(conn)
    if not found:
        print("no confident mistakes")
        return 0
    for row in found:
        topic = get_topic(conn, row.topic_id) if row.topic_id is not None else None
        where = f"{topic.course or '-'}/{topic.name}" if topic else "-"
        print(f"{row.ts:%Y-%m-%d}  {where}  said {round(row.confidence * 100)}%"
              f"  {row.source}  {short_label(row.label)}")


def _study_ready_cmd(args, conn, now: datetime) -> int | None:
    courses = ready_courses(conn, now)
    if not courses:
        print("no topics with an upcoming exam")
        return 0
    for course, value, exam, n in courses:
        print(f"{course or '-'}  {round(value * 100)}%  next exam {exam}  ({n} {_plural(n, 'topic')})")


def _study_cmd(args, conn, now: datetime) -> int | None:
    commands = {
        "add": _study_add_cmd,
        "ls": _study_ls_cmd,
        "rm": _study_rm_cmd,
        "suspend": _study_suspend_cmd,
        "resume": _study_suspend_cmd,
        "next": _study_next_cmd,
        "calib": _study_calib_cmd,
        "why": _study_why_cmd,
        "misses": _study_misses_cmd,
        "ready": _study_ready_cmd,
    }
    return commands[args.study_cmd](args, conn, now)


def _review_cmd(args, conn, now: datetime) -> int | None:
    cap = new_cap(conn)
    due = queue(conn, now, cap)[:args.limit]
    if not due:
        print("nothing due")
        return 0
    reviewed = 0
    for k, item in enumerate(due, 1):
        topic = get_topic(conn, item.topic_id)
        if item.prompt:
            description = item.prompt
        else:
            description = f"recall: {item.path.name}"
            if item.locator:
                description += f"#{item.locator}"
        print(f"[{k}/{len(due)}] {topic.course or '-'}/{topic.name}: {description}")
        confidence = _ask_confidence()
        if confidence is None:
            break
        try:
            print(excerpt(item.path, item.locator))
        except (OSError, ValueError) as e:
            print(f"can't show excerpt: {e}")
        grade = _ask_grade()
        if grade is None:
            break
        next_due = record_review(conn, item.id, grade, confidence, _now())
        print(f"next review {next_due:%Y-%m-%d %H:%M}")
        reviewed += 1
    print(f"reviewed {reviewed}")
    if not queue(conn, now, cap):
        waiting = held(conn, now, cap)
        if waiting:
            print(f"{waiting} new {'item waits' if waiting == 1 else 'items wait'}"
                  " for another day (pm set new_per_day)")


def _spot_cmd(args, conn, now: datetime) -> int | None:
    if args.make is not None:
        ids = spot.candidates(conn, args.make)
        if not ids:
            print("nothing to make cards from (review some text items first)")
            return 0

        def model(prompt: str) -> str:
            try:
                return llm_ask(conn, prompt)
            except ValueError as e:
                raise _ModelError(str(e)) from None

        made, skipped = 0, []
        for item_id in ids:
            try:
                spot.make(conn, item_id, now, model)
                made += 1
            except _ModelError as e:
                if not made and not skipped:
                    raise ValueError(str(e)) from None
                skipped.append(f"stopped: {e}")
                break
            except (LookupError, ValueError) as e:
                skipped.append(f"skipped #{item_id}: {e}")
        print(f"made {made} {'card' if made == 1 else 'cards'}")
        for line in skipped:
            print(line)
        return 0
    cards = spot.pending(conn)
    if not cards:
        print("no spot cards (pm spot --make 3)")
        return 0
    answered = 0
    for k, card in enumerate(cards, 1):
        item = get_item(conn, card.item_id)
        topic = get_topic(conn, item.topic_id)
        label = item.prompt or (f"{item.path.name}#{item.locator}" if item.locator
                                else item.path.name)
        print(f"[{k}/{len(cards)}] {topic.course or '-'}/{topic.name}: {label}")
        lines = card.mutated.split("\n")
        width = len(str(len(lines)))
        for n, text in enumerate(lines, 1):
            print(f"  {n:>{width}}  {text}")
        confidence = _ask_confidence()
        if confidence is None:
            break
        picked = _ask_line(len(lines))
        if picked is None:
            break
        right = spot.answer(conn, card.id, picked, confidence, now)
        print(f"right: line {card.line}" if right else f"wrong: it was line {card.line}")
        print(f"was:   {card.original.split(chr(10))[card.line - 1]}")
        print(f"shown: {lines[card.line - 1]}")
        answered += 1
    print(f"answered {answered}")
