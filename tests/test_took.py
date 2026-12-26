import unittest
from datetime import datetime, timedelta
from unittest import mock

from pm import api
from pm.db import connect
from pm.tasks import add_task, done, drop_task, finished_ratios, get_task, log_time, took, untimed, worked_min
from tests.helpers import CliCase

NOW = datetime(2026, 11, 9, 10)


class TestTook(unittest.TestCase):
    def setUp(self):
        self.c = connect(":memory:")
        self.addCleanup(self.c.close)

    def finished(self, title="Lab", at=NOW):
        tid = add_task(self.c, title, 120, now=NOW - timedelta(days=9))
        done(self.c, tid, at)
        return tid

    def call(self, tid, body):
        return api.handle(self.c, "POST", f"/api/tasks/{tid}/took", {}, body, NOW)[0]

    def test_saying_it_teaches(self):
        tid = self.finished()
        self.assertEqual(api.state(self.c, NOW)["untimed"], {"id": tid, "title": "Lab", "est_min": 120})
        self.assertEqual(self.call(tid, {"took": "3h"}), 200)
        self.assertEqual(finished_ratios(self.c), [("task", 1.5)])
        self.assertEqual(worked_min(self.c, NOW.date(), NOW), 180)
        self.assertIsNone(api.state(self.c, NOW)["untimed"])

    def test_not_knowing_is_fine(self):
        first, second = self.finished("a", NOW - timedelta(hours=2)), self.finished("b", NOW - timedelta(hours=1))
        self.assertEqual(untimed(self.c, NOW).id, first)
        self.assertEqual(self.call(first, {}), 200)
        self.assertEqual(untimed(self.c, NOW).id, second)
        self.call(second, {})
        self.assertIsNone(untimed(self.c, NOW))
        self.assertEqual(finished_ratios(self.c), [])

    def test_who_is_not_asked_about(self):
        self.finished(at=NOW - timedelta(days=4))
        drop_task(self.c, add_task(self.c, "dropped", 60, now=NOW), NOW)
        timed = add_task(self.c, "timed", 60, now=NOW)
        log_time(self.c, timed, 30, NOW)
        done(self.c, timed, NOW)
        self.assertIsNone(untimed(self.c, NOW))

    def test_only_a_finished_task_without_time(self):
        still = add_task(self.c, "open", 60, now=NOW)
        tid = self.finished()
        took(self.c, tid, 60, NOW)
        for task_id, body, code in ((still, {"took": "1h"}, 400), (tid, {"took": "1h"}, 400), (99, {"took": "1h"}, 404), (tid, {"took": "long"}, 400)):
            with self.subTest(task_id=task_id):
                self.assertEqual(self.call(task_id, body), code)
        self.assertEqual(get_task(self.c, tid, NOW).logged_min, 60)


class TestCommands(CliCase):
    def test_done_says_and_takes_the_time(self):
        self.pm("add", "essay", "--est", "2h")
        self.assertIn("pm done 1 --took 2h", self.pm("done", "1")[1])
        self.assertIn("3h logged, estimated 2h", self.pm("done", "1", "--took", "3h")[1])
        code, out = self.pm("done", "1", "--took", "3h")
        self.assertEqual(code, 1)
        self.assertIn("pm time 1", out)

    def test_done_asks_in_a_terminal(self):
        self.pm("add", "essay", "--est", "2h")
        with mock.patch("pm.cli.tasks.interactive", return_value=True):
            self.assertIn("1h30m logged", self.pm("done", "1", stdin="soon\n90m\n")[1])
            self.pm("add", "essay", "--est", "2h")
            self.assertIn("0m logged", self.pm("done", "2", stdin="\n")[1])

    def test_numbers_can_be_left_out(self):
        self.assertIn("no open task", self.pm("start")[1])
        self.pm("add", "later", "--est", "1h", "--due", "+9")
        self.pm("add", "sooner", "--est", "1h", "--due", "+2")
        self.assertIn("isn't running", self.pm("done")[1])
        self.assertIn("started #2", self.pm("start")[1])
        self.assertIn("runs on #2", self.pm("start")[1])
        self.assertIn("done #2", self.pm("done", now="2026-11-09T10:30:00")[1])

    def test_a_title_needs_no_quotes_and_may_end_with_the_estimate(self):
        self.assertIn("added #1, due Fri 2026-11-13", self.pm("add", "read", "chapter", "1", "90m", "--due", "fri")[1])
        self.assertIn("#1  read chapter 1", self.pm("ls")[1])
        self.pm("add", "walk 2h", "--est", "1h")
        self.pm("add", "nap", "2h", "--est", "1h")
        self.assertIn("walk 2h", self.pm("ls")[1])
        self.assertIn("nap 2h", self.pm("ls")[1])
        self.assertEqual(self.pm("add", "2h")[0], 1)

    def test_a_near_setting_is_suggested(self):
        self.assertIn("did you mean hours_per_day", self.pm("set", "hours_a_day", "5")[1])
        self.assertIn("did you mean week_hours", self.pm("set", "week-hours")[1])
        self.assertNotIn("did you mean", self.pm("set", "zzz", "5")[1])


if __name__ == "__main__":
    unittest.main()
