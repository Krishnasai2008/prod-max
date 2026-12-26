"""What people ask for in their first week: other hours on other days, repeating tasks, calendars, cards, backups, the phone."""
import http.client
import io
import json
import os
import sqlite3
import threading
import unittest
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from pm.api import handle
from pm import cards, copies, ics, key, qr, uploads, web
from pm.db import connect, extras, get_setting, put_setting
from pm.links import add_link, links
from pm.repeat import next_due
from pm.risk import forecast
from pm.study import add_topic, topic_items
from pm.tasks import add_task, done, edit_task, get_task, log_time, open_tasks, reopen
from pm.units import parse_due
from pm.watch import tick
from pm.week import Caps, back_on, cap_on, caps, off_days, same, take_off
from tests.helpers import CliCase

NOW = datetime(2026, 11, 9, 10, 0)  # a Monday
TODAY = NOW.date()


class Mem(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        env = mock.patch.dict(os.environ, {"PM_DB": str(self.dir / "pm.db")})
        env.start()
        self.addCleanup(env.stop)
        self.c = connect(self.dir / "pm.db")
        self.addCleanup(self.c.close)


class TestDates(unittest.TestCase):
    def test_the_ways_people_write_a_date(self):
        for text, want in {"yesterday": date(2026, 11, 8), "Tomorrow": date(2026, 11, 10), "31/12": date(2026, 12, 31),
                           "12/31": date(2026, 12, 31), "31.12.2027": date(2027, 12, 31), "31 dec": date(2026, 12, 31),
                           "Dec 31": date(2026, 12, 31), "31st December": date(2026, 12, 31), "3 feb": date(2027, 2, 3),
                           "sept 9": date(2027, 9, 9), "9 nov": TODAY, "29 feb": date(2028, 2, 29), "5/5": date(2027, 5, 5),
                           " 2026-11-20 ": date(2026, 11, 20)}.items():
            with self.subTest(text=text):
                self.assertEqual(parse_due(text, TODAY), want)

    def test_a_date_that_could_be_two_days_is_asked_about(self):
        with self.assertRaisesRegex(ValueError, "3 Apr or 4 Mar"):
            parse_due("3/4", TODAY)

    def test_nonsense_is_refused(self):
        for text in ("31/13", "0/12", "32 dec", "31 feb", "12 xyz", "dec", "13/13/2026", "24", "1/1/0000"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_due(text, TODAY)


class TestWeek(Mem):
    def test_a_free_weekend_moves_the_start(self):
        # 8 hours due on Monday: with every day at 4h that is Sunday and Monday, without the weekend Friday and Monday
        due = TODAY + timedelta(days=7)
        self.assertEqual(same(240, TODAY).start_by(480, due), date(2026, 11, 15))
        put_setting(self.c, "week_hours", "sat 0, sun 0")
        self.assertEqual(caps(self.c, TODAY).start_by(480, due), date(2026, 11, 13))
        self.assertEqual(caps(self.c, TODAY).days_for(6 * 240), 8)

    def test_days_off_raise_the_risk(self):
        add_task(self.c, "essay", 600, now=NOW, due=TODAY + timedelta(days=4))
        before = forecast(self.c, NOW)[2][0]
        take_off(self.c, TODAY + timedelta(days=1), TODAY + timedelta(days=3))
        after = forecast(self.c, NOW)[2][0]
        self.assertGreater(after.p_late, before.p_late + 0.2)
        self.assertLessEqual(after.start_by, before.start_by)

    def test_days_off_join_in_the_list_and_go_again(self):
        take_off(self.c, date(2026, 12, 24), date(2026, 12, 26), note=" home ")
        take_off(self.c, date(2026, 12, 27), hours=2)
        self.assertEqual([(d["from"].day, d["to"].day, d["hours"], d["note"]) for d in off_days(self.c, TODAY)],
                         [(24, 26, 0, "home"), (27, 27, 2, None)])
        self.assertEqual(cap_on(self.c, date(2026, 12, 27)), 120)
        self.assertEqual(back_on(self.c, date(2026, 12, 25)), 1)
        self.assertEqual(len(off_days(self.c, TODAY)), 3)
        for bad in ((TODAY, TODAY - timedelta(days=1), 0), (TODAY, None, 17), (TODAY, TODAY + timedelta(days=900), 0), (TODAY, None, float("nan"))):
            with self.assertRaises(ValueError):
                take_off(self.c, *bad)

    def test_all_days_off_ends_somewhere(self):
        every = {TODAY + timedelta(days=n): 0 for n in range(400)}
        self.assertGreater(Caps(TODAY, [240] * 7, every).days_for(60), 400)
        self.assertEqual(Caps(TODAY, [240] * 7, every).start_by(60, TODAY + timedelta(days=30)), TODAY)

    def test_week_hours_are_checked(self):
        put_setting(self.c, "week_hours", " Sunday 0h, sat=6 ")
        self.assertEqual(get_setting(self.c, "week_hours", ""), "sat 6, sun 0")
        for bad in ("sat", "xyz 3", "sat 17", "sat nan", ", ".join(f"{d} 0" for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun"))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                put_setting(self.c, "week_hours", bad)


class TestRepeat(Mem):
    def test_the_next_date(self):
        for due, repeat, want in ((date(2026, 11, 9), "daily", date(2026, 11, 10)), (date(2026, 11, 13), "weekdays", date(2026, 11, 16)),
                                  (date(2026, 11, 14), "weekdays", date(2026, 11, 16)), (date(2026, 11, 9), "fortnightly", date(2026, 11, 23)),
                                  (date(2027, 1, 31), "monthly", date(2027, 2, 28)), (date(2027, 2, 28), "monthly", date(2027, 3, 31)),
                                  (date(2026, 12, 15), "monthly", date(2027, 1, 15)), (date(2026, 10, 1), "weekly", date(2026, 11, 12))):
            with self.subTest(due=due, repeat=repeat):
                self.assertEqual(next_due(due, repeat, TODAY), want)

    def test_done_adds_the_next_and_undo_takes_it_back(self):
        tid = add_task(self.c, "quiz", 30, now=NOW, due=TODAY, course="os", first_step="open it", repeat="weekly")
        add_link(self.c, tid, "https://example.com/quiz", NOW)
        done(self.c, tid, NOW)
        after, = open_tasks(self.c, NOW)
        self.assertEqual((after.title, after.due, after.course, after.first_step, after.repeat), ("quiz", date(2026, 11, 16), "os", "open it", "weekly"))
        self.assertEqual(len(links(self.c, after.id)), 1)
        reopen(self.c, tid, NOW)
        self.assertEqual([t.id for t in open_tasks(self.c, NOW)], [tid])
        done(self.c, tid, NOW)
        after, = open_tasks(self.c, NOW)
        log_time(self.c, after.id, 10, NOW)
        reopen(self.c, tid, NOW)
        self.assertEqual(len(open_tasks(self.c, NOW)), 2, "work on the next one is never thrown away")

    def test_it_needs_a_date_and_can_end(self):
        with self.assertRaises(ValueError):
            add_task(self.c, "x", 30, now=NOW, repeat="weekly")
        with self.assertRaises(ValueError):
            add_task(self.c, "x", 30, now=NOW, due=TODAY, repeat="hourly")
        tid = add_task(self.c, "x", 30, now=NOW, due=TODAY, repeat="daily")
        with self.assertRaises(ValueError):
            edit_task(self.c, tid, NOW, clear=("due",))
        edit_task(self.c, tid, NOW, clear=("due", "repeat"))
        self.assertIsNone(get_task(self.c, tid, NOW).repeat)
        done(self.c, tid, NOW)
        self.assertEqual(open_tasks(self.c, NOW), [])


CALENDAR = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:a
SUMMARY:Essay\\, part 1
CATEGORIES:HIST101
DTSTART;VALUE=DATE:20261120
DTEND;VALUE=DATE:20261121
END:VEVENT
BEGIN:VEVENT
UID:b
SUMMARY:Reading
  week
DTSTART;VALUE=DATE:20261214
DTEND;VALUE=DATE:20261219
BEGIN:VALARM
SUMMARY:ignore me
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:c
SUMMARY:Quiz due
DTSTART:20261130T000000
END:VEVENT
BEGIN:VEVENT
UID:d
SUMMARY:Long gone
DTSTART:20250101T100000
END:VEVENT
BEGIN:VEVENT
UID:e
SUMMARY:Called off
STATUS:CANCELLED
DTSTART:20261201T100000
END:VEVENT
END:VCALENDAR
""".replace("\n", "\r\n")


class TestCalendar(Mem):
    def test_events_ahead(self):
        found = ics.events(CALENDAR, TODAY)
        self.assertEqual([(e.uid, e.title, e.first.isoformat(), e.last.isoformat(), e.course) for e in found],
                         [("a", "Essay, part 1", "2026-11-20", "2026-11-20", "HIST101"),
                          ("c", "Quiz due", "2026-11-29", "2026-11-29", None),
                          ("b", "Reading week", "2026-12-14", "2026-12-18", None)])

    def test_what_isnt_a_calendar(self):
        (self.dir / "x.ics").write_text("hello")
        for source in (str(self.dir / "x.ics"), str(self.dir / "missing.ics"), "https://"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                ics.read(source)


class TestCards(Mem):
    def test_typed_cards_are_reviewed_like_notes(self):
        topic = add_topic(self.c, "Paging/TLB", course="os")
        self.assertEqual(cards.add_cards(self.c, topic, [("What is a TLB?", "# A cache\nof translations")], NOW), (1, 0))
        self.assertEqual(cards.add_cards(self.c, topic, [("What is a TLB?", "# A cache\nof translations"), ("Two?", "2")], NOW), (1, 1))
        self.assertEqual(len(topic_items(self.c, topic)), 2)
        item = handle(self.c, "GET", "/api/review/next", {}, {}, NOW)[1]["item"]
        self.assertEqual((item["title"], item["question"]), ("", "What is a TLB?"))  # not the name of pm's own file
        for item in topic_items(self.c, topic):
            self.c.execute("DELETE FROM items WHERE id=?", (item.id,))  # as after going back to an older backup
        self.assertEqual(cards.add_cards(self.c, topic, [("Two?", "2"), ("Two?", "2"), ("Three?", "3")], NOW), (2, 1))
        for bad in (("", "a"), ("q", " "), ("q\n**Answer**", "a")):
            with self.assertRaises(ValueError):
                cards.add_cards(self.c, topic, [bad], NOW)

    def deck(self, name, notes):
        db = self.dir / "col.db"
        db.unlink(missing_ok=True)
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE notes(id INTEGER PRIMARY KEY, flds TEXT)")
        conn.executemany("INSERT INTO notes(flds) VALUES(?)", [("\x1f".join(n),) for n in notes])
        conn.commit()
        conn.close()
        with zipfile.ZipFile(self.dir / name, "w") as z:
            z.write(db, "collection.anki2")
        return self.dir / name

    def test_an_anki_deck(self):
        path = self.deck("d.apkg", [("<b>Capital</b> of France?<br>", "Paris&nbsp;[sound:x.mp3]"), ("{{c1::Mitosis::process}} splits a cell", ""), ("only a front", "")])
        self.assertEqual(cards.read_deck(path), [("**Capital** of France?", "Paris"), ("[process] splits a cell", "Mitosis splits a cell")])

    def test_text_decks(self):
        path = self.dir / "d.txt"
        path.write_text("#separator:tab\n#html:true\n#tags column:3\nq&lt;1\ta<br>b\ttag\n")
        self.assertEqual(cards.read_deck(path), [("q<1", "a\nb")])
        path.write_text("a < b?;yes\n")
        self.assertEqual(cards.read_deck(path), [("a < b?", "yes")])

    def test_broken_decks_say_so(self):
        (self.dir / "x.apkg").write_text("no zip")
        (self.dir / "empty.txt").write_text("")
        for name in ("x.apkg", "empty.txt", "missing.txt"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                cards.read_deck(self.dir / name)


class TestCopies(Mem):
    def test_a_copy_a_day_the_last_week_kept(self):
        for n in range(9):
            self.assertIsNotNone(copies.daily(self.c, NOW + timedelta(days=n)))
        self.assertIsNone(copies.daily(self.c, NOW + timedelta(days=8)))
        self.assertEqual([p.name for p in copies.copies(self.c)], [f"2026-11-{n}" for n in range(17, 10, -1)])

    def test_the_daemon_makes_it(self):
        with mock.patch("pm.watch.refresh_files"):
            tick(self.c, NOW, None)
        self.assertEqual([p.name for p in copies.copies(self.c)], ["2026-11-09"])

    def test_going_back_keeps_what_was_there(self):
        topic = add_topic(self.c, "t")
        cards.add_cards(self.c, topic, [("q", "a")], NOW)
        add_task(self.c, "first", 30, now=NOW)
        copies.daily(self.c, NOW)
        add_task(self.c, "second", 30, now=NOW)
        kept = copies.restore(self.c, "2026-11-09", NOW)
        self.assertEqual([t.title for t in open_tasks(self.c, NOW)], ["first"])
        old = connect(kept / "pm.db")
        self.assertEqual(len(open_tasks(old, NOW)), 2)
        old.close()
        for name in ("2026-01-01", "..", "../x"):
            with self.assertRaises(ValueError):
                copies.restore(self.c, name, NOW)


class TestUploads(Mem):
    def save(self, name, data=b"x", **how):
        return uploads.save(self.dir, name, io.BytesIO(data), len(data), **how)

    def test_names_stay_inside(self):
        for name, want in {"../../etc/notes.md": "notes.md", "C:\\Users\\a\\b.pdf": "b.pdf", "a#b?.md": "a b.md", "nul.txt": "nul_.txt"}.items():
            with self.subTest(name=name):
                self.assertEqual(self.save(name).relative_to(self.dir / "files").as_posix(), want)
        for name in ("", "noending", ".md", "..", "a."):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.save(name)

    def test_another_file_with_the_name_is_never_overwritten_unasked(self):
        first = self.save("a.md", b"1")
        self.assertEqual(self.save("a.md", b"1"), first)
        with self.assertRaises(FileExistsError):
            self.save("a.md", b"2")
        self.assertEqual(self.save("a.md", b"2", same="both").name, "a (2).md")
        self.assertEqual(first.read_bytes(), b"1")
        self.assertEqual(self.save("a.md", b"3", same="replace").read_bytes(), b"3")

    def test_cut_short_leaves_nothing(self):
        with self.assertRaises(ValueError):
            uploads.save(self.dir, "a.md", io.BytesIO(b"12"), 5)
        self.assertEqual(list((self.dir / "files").iterdir()), [])


class TestExtras(Mem):
    def test_off_until_chosen_or_used(self):
        self.assertEqual(extras(self.c), [])
        put_setting(self.c, "extras", "bugs practice")
        self.assertEqual(get_setting(self.c, "extras", ""), "practice, bugs")
        put_setting(self.c, "versus_url", "https://example.com")
        self.assertEqual(extras(self.c), ["practice", "bugs", "versus"])
        with self.assertRaises(ValueError):
            put_setting(self.c, "extras", "games")


class TestQr(unittest.TestCase):
    def test_the_shape(self):
        grid = qr.matrix("http://192.168.1.20:8321/?code=abcdefghijklmnopqrstuv")
        self.assertTrue(all(len(row) == len(grid) for row in grid))
        finder = [[True] * 7] + [[True] + [False] * 5 + [True]] + [[True, False, True, True, True, False, True]] * 3
        self.assertEqual([row[:7] for row in grid[:5]], finder)
        self.assertIn("<svg", qr.svg("x"))


class TestPhone(Mem):
    def setUp(self):
        super().setUp()
        self.master = key.load(self.dir / "pm.db")
        self.server = web.make_server(self.dir / "pm.db", 0, lambda: NOW, self.master)
        self.server.phones = web.Phones(self.dir / "pm.db", 0, lambda: NOW, self.master)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.phones.close)
        lan = mock.patch("pm.web.lan_address", return_value="127.0.0.1")
        lan.start()
        self.addCleanup(lan.stop)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_port

    def ask(self, port, method, path, body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(conn.close)
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
            body = body if isinstance(body, bytes) else json.dumps(body)
        conn.request(method, path, body, headers)
        response = conn.getresponse()
        data = response.read()
        return response.status, response, json.loads(data) if data[:1] == b"{" else data

    def turn(self, on):
        return self.ask(self.port, "POST", "/api/phone", {"on": on}, Authorization=f"Bearer {self.master}")

    def connect(self):
        url = self.turn(True)[2]["url"]
        port = int(url.split(":")[2].split("/")[0])
        cookie = self.ask(port, "GET", "/" + url.split("/", 3)[3])[1].getheader("Set-Cookie").split(";")[0]
        return port, cookie

    def test_a_phone_gets_tasks_and_reviews_and_nothing_else(self):
        port, cookie = self.connect()
        self.assertEqual(self.ask(port, "GET", "/api/state")[0], 401)
        self.assertEqual(self.ask(port, "GET", "/api/state", Authorization=f"Bearer {self.master}")[0], 401)
        self.assertIs(self.ask(port, "GET", "/api/state", Cookie=cookie)[2]["phone"], True)
        self.assertEqual(self.ask(port, "POST", "/api/tasks", {"title": "x", "est": "1h"}, Cookie=cookie)[0], 200)
        self.assertEqual(self.ask(port, "POST", "/api/tasks/1/start", {"open": True}, Cookie=cookie)[0], 200)
        for method, path in (("GET", "/api/settings"), ("POST", "/api/settings"), ("POST", "/api/settings/login"), ("GET", "/api/files"),
                             ("GET", "/api/outline?path=/etc/passwd"), ("POST", "/api/items"), ("POST", "/api/tasks/1/links"),
                             ("POST", "/api/tasks/1/links/1/open"), ("POST", "/api/files/1/open"), ("POST", "/api/link"), ("POST", "/api/phone"),
                             ("POST", "/api/calendar/read"), ("POST", "/api/decks/read"), ("POST", "/api/spot/make"), ("POST", "/api/questions/import")):
            with self.subTest(path=path):
                self.assertEqual(self.ask(port, method, path, {} if method == "POST" else None, Cookie=cookie)[0], 403)
        self.assertEqual(self.ask(port, "POST", "/api/upload?name=a.md", b"x", Cookie=cookie, **{"Content-Type": "application/octet-stream"})[0], 403)
        self.assertEqual(self.ask(port, "GET", "/api/state", Cookie=cookie, Host="evil.example")[0], 403)

    def test_off_means_off_and_forgets_the_phones(self):
        port, cookie = self.connect()
        self.assertEqual(self.turn(False)[2], {"on": False})
        with self.assertRaises(OSError):
            self.ask(port, "GET", "/api/ping")
        port, fresh = self.connect()
        value = cookie.split("=")[1]
        self.assertEqual(self.ask(port, "GET", "/api/state", Cookie=f"pm_{port}={value}")[0], 401)
        self.assertEqual(self.ask(port, "GET", "/api/state", Cookie=fresh)[0], 200)

    def test_no_network_is_said(self):
        with mock.patch("pm.web.lan_address", return_value=None):
            status, _, body = self.turn(True)
        self.assertEqual(status, 400)
        self.assertIn("Wi-Fi", body["error"])

    def test_uploads_and_calendars_on_the_computer(self):
        auth = {"Authorization": f"Bearer {self.master}"}
        raw = {**auth, "Content-Type": "application/octet-stream"}
        self.assertEqual(self.ask(self.port, "POST", "/api/upload?name=a.md", b"# A", **raw)[2]["path"], str(self.dir / "files" / "a.md"))
        self.assertEqual(self.ask(self.port, "POST", "/api/upload?name=a.md", b"# B", **raw)[0], 409)
        self.assertEqual(self.ask(self.port, "POST", "/api/upload?name=a.md", b"# B", **auth)[0], 403, "a form on another site can't send it")
        path = self.ask(self.port, "POST", "/api/upload?name=u.ics&for=import", CALENDAR.encode(), **raw)[2]["path"]
        events = self.ask(self.port, "POST", "/api/calendar/read", {"source": path}, **auth)[2]["events"]
        chosen = [{**events[0], "as": "task", "est": "3h"}, {**events[2], "as": "off", "est": ""}]
        self.assertEqual(self.ask(self.port, "POST", "/api/calendar", {"events": [{**chosen[0], "est": ""}]}, **auth)[0], 400)
        self.assertEqual(self.ask(self.port, "POST", "/api/calendar", {"events": chosen}, **auth)[2], {"tasks": 1, "days": 5, "following": False})
        self.assertTrue(self.ask(self.port, "POST", "/api/calendar/read", {"source": path}, **auth)[2]["events"][0]["known"])


class TestCommands(CliCase):
    def test_help_groups_every_command_once(self):
        from pm.cli import COMMANDS, GROUPS
        named = [name for _, names in GROUPS for name in names.split()]
        self.assertEqual(sorted(named), sorted(COMMANDS))
        code, out = self.pm("help")
        self.assertEqual(code, 0)
        self.assertIn("Every day", out)
        self.assertEqual(self.pm("--help")[1], out)

    def test_typos_and_other_words(self):
        code, out = self.pm("strat", "1")
        self.assertEqual(code, 2)
        self.assertIn("did you mean pm start?", out)
        self.pm("add", "x", "--est", "1h")
        self.assertIn("dropped #1", self.pm("delete", "1")[1])
        self.assertIn("reopened #1 x", self.pm("undo")[1])
        self.assertEqual(self.pm("undo")[0], 1)
        self.assertIn("x", self.pm("list")[1])

    def test_an_estimate_is_asked_for(self):
        self.assertIn("Add --est 2h", self.pm("add", "x")[1])

    def test_days_off(self):
        self.assertIn("no days off", self.pm("off")[1])
        self.pm("off", "24 dec", "26 dec", "--note", "home")
        self.assertIn("Thu 2026-12-24 to Sat 2026-12-26  off  home", self.pm("off")[1])
        self.assertIn("3 days back to normal", self.pm("off", "24 dec", "26 dec", "--rm")[1])

    def test_calendar_cards_and_backups(self):
        path = Path(self.d.name) / "u.ics"
        path.write_text(CALENDAR)
        self.assertIn("  1  Fri 2026-11-20  Essay, part 1  [HIST101]", self.pm("calendar", str(path))[1])
        self.assertEqual(self.pm("calendar", str(path), "--tasks", "1")[0], 1)
        self.assertIn("added #1 Essay, part 1, due 2026-11-20", self.pm("calendar", str(path), "--tasks", "1", "--est", "2h", "--off", "3")[1])
        self.assertIn("(added before)", self.pm("calendar", str(path))[1])
        self.pm("topic", "add", "french")
        self.assertEqual(self.pm("card", "french", "chat?", "cat"), (0, "added a card to french\n"))
        deck = Path(self.d.name) / "d.txt"
        deck.write_text("chat?\tcat\nchien?\tdog\n")
        self.assertEqual(self.pm("import", str(deck), "--topic", "french"), (0, "added 1 card to french (1 already there)\n"))
        self.assertIn("no daily copies yet", self.pm("backup", "--list")[1])
        self.assertEqual(self.pm("backup", "--restore", "2026-01-01")[0], 1)
        self.assertIn("start the app first", self.pm("phone", "--port", "65535")[1])


if __name__ == "__main__":
    unittest.main()
