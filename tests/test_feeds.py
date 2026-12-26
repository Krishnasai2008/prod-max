import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError, URLError

from pm import api, feeds, ics, watch
from pm.db import connect
from pm.tasks import add_task, edit_task, get_task
from tests.helpers import CliCase

NOW = datetime(2026, 11, 9, 10)
URL = "https://uni.example/feed.ics?token=secret"


def calendar(*events):
    lines = ["BEGIN:VCALENDAR", "X-WR-CALNAME:Uni"]
    for uid, title, day in events:
        lines += ["BEGIN:VEVENT", f"UID:{uid}", f"SUMMARY:{title}", f"DTSTART;VALUE=DATE:{day:%Y%m%d}", "END:VEVENT"]
    return "\r\n".join([*lines, "END:VCALENDAR"])


def day(n):
    return date(2026, 11, n)


class Feed:
    """A calendar on the net, which tests change."""

    def put(self, *events):
        self.text = calendar(*events)

    def serve(self, case):
        self.put()

        def read(source):
            if isinstance(self.text, Exception):
                raise self.text
            return self.text
        patch = mock.patch("pm.ics.read", side_effect=read)
        self.read = patch.start()
        case.addCleanup(patch.stop)


class TestFeeds(unittest.TestCase, Feed):
    def setUp(self):
        self.c = connect(":memory:")
        self.addCleanup(self.c.close)
        self.serve(self)

    def sync(self, now=NOW, force=True):
        return feeds.sync(self.c, now, force)

    def waiting(self):
        return [e.title for e in feeds.waiting(self.c, NOW.date())]

    def call(self, method, path, body=None, now=NOW):
        return api.handle(self.c, method, path, {}, body or {}, now)

    def due(self, task_id=1):
        return get_task(self.c, task_id, NOW).due

    def followed(self, *events):
        """Followed, with the first event already a task."""
        self.put(*events)
        uid, title, when = events[0]
        code, _ = self.call("POST", "/api/calendar", {"follow": URL, "events": [
            {"uid": uid, "title": title, "last": when.isoformat(), "as": "task", "est": "2h"}]})
        self.assertEqual(code, 200)

    def test_only_an_address_can_be_followed(self):
        for source in ("/home/me/cal.ics", "ftp://x/y", ""):
            with self.assertRaises(ValueError):
                feeds.follow(self.c, source, NOW)
        self.assertEqual(feeds.follow(self.c, "webcal://x.example/a", NOW), feeds.follow(self.c, "https://x.example/a", NOW))

    def test_the_address_is_never_shown(self):
        self.followed(("a", "Essay", day(20)))
        self.assertEqual(feeds.feeds(self.c)[0]["site"], "uni.example")
        self.assertNotIn("secret", str(self.call("GET", "/api/calendars")))

    def test_a_moved_deadline_moves_the_task(self):
        self.followed(("a", "Essay", day(20)))
        self.put(("a", "Essay", day(24)))
        said, wrong = self.sync()
        self.assertEqual((self.due(), wrong), (day(24), []))
        self.assertIn("#1 Essay moved to Tue 2026-11-24 (it was Fri 2026-11-20)", said)
        self.assertEqual([n["text"] for n in feeds.notices(self.c)], said)
        self.assertEqual(self.sync(), ([], []))

    def test_a_date_of_your_own_stays(self):
        self.followed(("a", "Essay", day(20)))
        edit_task(self.c, 1, NOW, due=day(18))
        self.put(("a", "Essay", day(24)))
        self.assertEqual(self.sync()[0], [])
        self.assertEqual(self.due(), day(18))

    def test_an_event_that_is_gone_changes_nothing(self):
        self.followed(("a", "Essay", day(20)))
        self.put()
        self.assertEqual(self.sync(), ([], []))
        self.assertEqual(self.due(), day(20))

    def test_a_deleted_task_is_no_problem(self):
        self.followed(("a", "Essay", day(20)))
        self.c.execute("DELETE FROM tasks")
        self.put(("a", "Essay", day(24)))
        self.assertEqual(self.sync(), ([], []))

    def test_new_events_wait_and_are_told_once(self):
        self.followed(("a", "Essay", day(20)))
        self.put(("a", "Essay", day(20)), ("b", "Quiz", day(21)), ("c", "Lab", day(22)))
        self.assertIn("2 new events in Uni", self.sync()[0][0])
        self.assertEqual(self.sync()[0], [])
        self.assertEqual(self.waiting(), ["Quiz", "Lab"])
        self.assertEqual(api.state(self.c, NOW)["calendar_new"], 2)
        self.call("POST", "/api/calendar", {"rest": ["b"], "events": [{"uid": "c", "title": "Lab", "last": "2026-11-22", "as": "task", "est": "1h"}]})
        self.assertEqual(self.waiting(), [])
        self.sync()
        self.assertEqual(self.waiting(), [])
        self.assertEqual(self.due(2), day(22))

    def test_new_events_become_tasks_by_themselves_when_asked(self):
        self.put(("a", "Old lecture", day(20)))
        self.call("POST", "/api/calendar", {"follow": URL, "auto_est": "90m", "rest": ["a"]})
        self.put(("a", "Old lecture", day(20)), ("b", "Quiz", day(21)))
        self.sync()
        task = get_task(self.c, 1, NOW)
        self.assertEqual((task.title, task.est_min, task.due), ("Quiz", 90, day(21)))
        self.sync()
        self.assertEqual(self.c.execute("SELECT count(*) FROM tasks").fetchone()[0], 1)
        self.put(("b", "Quiz", day(25)))
        self.sync()
        self.assertEqual(self.due(), day(25))

    def test_every_three_hours(self):
        self.followed(("a", "Essay", day(20)))
        self.read.reset_mock()
        self.sync(NOW + timedelta(hours=2), force=False)
        self.read.assert_not_called()
        self.sync(NOW + timedelta(hours=3), force=False)
        self.read.assert_called_once()

    def test_a_calendar_that_fails_is_mentioned_once(self):
        self.followed(("a", "Essay", day(20)))
        self.text = ValueError("no route")
        later = [NOW + timedelta(hours=4 * n) for n in range(1, 4)]
        self.assertEqual(self.sync(later[0], force=False), ([], ["Uni: no route"]))
        self.assertEqual(self.sync(later[1], force=False), ([], []))
        self.assertEqual(feeds.feeds(self.c)[0]["error"], "no route")
        self.put(("a", "Essay", day(20)))
        self.sync(later[2], force=False)
        self.assertIsNone(feeds.feeds(self.c)[0]["error"])

    def test_unfollowing_keeps_the_tasks(self):
        self.followed(("a", "Essay", day(20)), ("b", "Quiz", day(21)))
        self.sync()
        self.assertEqual(self.call("POST", "/api/calendars/1/drop")[0], 200)
        self.assertEqual((feeds.feeds(self.c), self.waiting(), self.due()), ([], [], day(20)))
        self.assertEqual(self.call("POST", "/api/calendars/1/drop")[0], 404)

    def test_notices_are_read_up_to_the_one_seen(self):
        for n in range(3):
            feeds.notice(self.c, f"n{n}", NOW)
        self.call("POST", "/api/notices/clear", {"up_to": feeds.notices(self.c)[1]["id"]})
        self.assertEqual([n["text"] for n in feeds.notices(self.c)], ["n2"])

    def test_bad_bodies(self):
        for body in ({}, {"events": [], "rest": [1]}, {"rest": "a"}, {"follow": "/etc/passwd"}, {"follow": URL, "auto_est": "soon"}):
            with self.subTest(body=body):
                self.assertEqual(self.call("POST", "/api/calendar", body)[0], 400)
        self.assertEqual(feeds.feeds(self.c), [])

    def test_the_daemon_looks_and_says_so(self):
        self.followed(("a", "Essay", day(20)))
        for hour, new, told in ((4, 24, True), (16, 25, False)):  # at two in the morning only Today says so
            self.put(("a", "Essay", day(new)))
            with mock.patch("pm.watch.send") as send, mock.patch("pm.watch.copies.daily", return_value=None), \
                    mock.patch("pm.watch.scan", return_value=mock.Mock(added=0, updated=0, removed=0)):
                watch.tick(self.c, NOW + timedelta(hours=hour), None)
            self.assertEqual("Essay moved" in str(send.call_args), told)
            self.assertEqual(self.due(), day(new))
        self.assertEqual(len(feeds.notices(self.c)), 2)


class TestReading(unittest.TestCase):
    def test_what_goes_wrong_is_said_in_words(self):
        for error, words in ((HTTPError(URL, 404, "x", {}, None), "answers 404; its address may have changed"), (HTTPError(URL, 503, "x", {}, None), "try again later"),
                             (URLError(ConnectionRefusedError(111, "refused")), "uni.example can't be reached"), (TimeoutError(), "can't be reached")):
            with self.subTest(words=words), mock.patch("pm.ics.urlopen", side_effect=error), self.assertRaises(ValueError) as caught:
                ics.read(URL)
            self.assertIn(words, str(caught.exception))
            self.assertNotIn("secret", str(caught.exception))
        with self.assertRaisesRegex(ValueError, "check its address"):
            ics.read("https://")


class TestExport(unittest.TestCase):
    def test_what_is_written_can_be_read_back(self):
        title = "Essay; part 1, with a \\ and an ü " * 5
        text = ics.write([{"id": 4, "title": title.strip(), "due": day(20), "start_by": day(12), "est": "2h"}], NOW)
        event, = ics.events(text, NOW.date())
        self.assertEqual((event.title, event.last, ics.own(event.uid)), (title.strip(), day(20), True))
        self.assertLessEqual(max(len(line.encode()) for line in text.split("\r\n")), 75)

    def test_pms_own_deadlines_are_not_offered(self):
        conn = connect(":memory:")
        self.addCleanup(conn.close)
        add_task(conn, "Essay", 60, now=NOW, due=day(20))
        code, raw = api.handle(conn, "GET", "/api/deadlines.ics", {}, {}, NOW)
        self.assertEqual(code, 200)
        with mock.patch("pm.ics.read", return_value=raw.data.decode()):
            self.assertEqual(api.handle(conn, "POST", "/api/calendar/read", {}, {"source": URL}, NOW)[1]["events"], [])


class TestCommand(CliCase, Feed):
    def setUp(self):
        super().setUp()
        self.serve(self)

    def test_following(self):
        self.assertIn("give a calendar", self.pm("calendar")[1])
        self.assertEqual(self.pm("calendar", "--follow")[0], 1)
        self.put(("a", "Essay", day(20)), ("b", "Quiz", day(21)))
        self.assertIn("added #1 Essay", self.pm("calendar", URL, "--follow", "--tasks", "1", "--est", "2h")[1])
        out = self.pm("calendar")[1]
        self.assertIn("calendar 1: Uni (uni.example)", out)
        self.assertIn("Quiz", out)
        self.assertNotIn("secret", out)
        self.put(("a", "Essay", day(24)), ("b", "Quiz", day(21)))
        self.assertIn("Essay moved", self.pm("calendar", "--sync")[1])
        self.assertIn("left out 1 event", self.pm("calendar", "--clear")[1])
        self.assertNotIn("Quiz", self.pm("calendar")[1])
        self.assertIn("no longer following Uni", self.pm("calendar", "--unfollow", "1")[1])
        self.assertEqual(self.pm("calendar", "--unfollow", "1")[0], 1)

    def test_export(self):
        self.pm("add", "Essay", "--est", "2h", "--due", "+2")
        file = Path(self.d.name) / "out.ics"
        self.assertIn("1 deadline in", self.pm("calendar", "--export", str(file))[1])
        self.assertIn(b"SUMMARY:Essay", file.read_bytes())
        self.assertEqual(self.pm("calendar", "--export", f"{self.d.name}/no/out.ics")[0], 1)


if __name__ == "__main__":
    unittest.main()
