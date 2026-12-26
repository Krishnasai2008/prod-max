import sqlite3
import unittest
from datetime import date, datetime, timedelta

from pm import accuracy, api
from pm.db import connect
from pm.tasks import add_task, done, drop_task, edit_task, log_time
from tests.helpers import CliCase

NOW = datetime(2026, 11, 9, 10)
DUE = date(2026, 11, 12)


class TestAccuracy(unittest.TestCase):
    def setUp(self):
        self.c = connect(":memory:")
        self.addCleanup(self.c.close)

    def task(self, p, after=None, due=DUE, est=60):
        """after: days after the due date it was finished, None when it never was."""
        tid = add_task(self.c, "t", est, now=NOW, due=due)
        accuracy.record(self.c, NOW, [(tid, due, p)])
        if after is not None:
            done(self.c, tid, datetime(due.year, due.month, due.day, 23, 59) + timedelta(days=after))
        return tid

    def measure(self, day=date(2026, 11, 20)):
        return accuracy.measure(self.c, day)

    def test_the_first_forecast_of_a_day_counts(self):
        tid = self.task(0.2)
        accuracy.record(self.c, NOW, [(tid, DUE, 0.9)])
        accuracy.record(self.c, NOW + timedelta(days=1), [(tid, DUE, 0.7)])
        self.assertEqual([tuple(r) for r in self.c.execute("SELECT day, p_late FROM forecasts ORDER BY day")],
                         [("2026-11-09", 0.2), ("2026-11-10", 0.7)])
        self.assertAlmostEqual(self.measure().expected, 0.2)

    def test_a_deadline_that_has_passed_is_no_forecast(self):
        self.task(1.0, due=date(2026, 11, 8))
        self.assertEqual(self.c.execute("SELECT count(*) FROM forecasts").fetchone()[0], 0)

    def test_a_task_that_is_gone_or_a_busy_database_is_no_error(self):
        accuracy.record(self.c, NOW, [(99, DUE, 0.5)])

        class Busy:
            def execute(self, *_):
                raise sqlite3.OperationalError("database is locked")

            def rollback(self):
                pass
        accuracy.record(Busy(), NOW, [(1, DUE, 0.5)])

    def test_what_counts_as_slipped(self):
        self.task(0.1, after=0)  # on the day itself
        self.task(0.6, after=1)
        self.task(0.3)  # never finished
        drop_task(self.c, self.task(0.9), NOW)
        self.assertEqual((self.measure().n, self.measure().slipped), (3, 2))
        self.assertAlmostEqual(self.measure().expected, 1.0)
        self.assertEqual(accuracy.measure(self.c, DUE).n, 2, "an open task is undecided on its last day")

    def test_a_changed_deadline_starts_over(self):
        tid = self.task(0.9)
        edit_task(self.c, tid, NOW, due=date(2026, 11, 15))
        self.assertEqual(self.measure().n, 0)
        accuracy.record(self.c, NOW + timedelta(days=1), [(tid, date(2026, 11, 15), 0.2)])
        self.assertAlmostEqual(self.measure().expected, 0.2)

    def test_verdicts(self):
        for p, late, verdict in ((0.1, 1, "fits"), (0.1, 6, "hopeful"), (0.9, 3, "gloomy"), (0.0, 0, "fits")):
            with self.subTest(p=p, late=late):
                self.c.execute("DELETE FROM tasks")
                for n in range(10):
                    self.task(p, after=1 if n < late else 0)
                self.assertEqual(self.measure().verdict, verdict)
                self.assertEqual(sum(b[2] for b in self.measure().bins), 10)
        drop_task(self.c, self.task(0.0), NOW)
        self.c.execute("DELETE FROM tasks WHERE id = (SELECT min(id) FROM tasks)")
        self.assertEqual(self.measure().verdict, "few")

    def test_a_steady_bias_is_corrected(self):
        self.assertEqual(self.measure().guesses, 0)
        for n in range(12):
            tid = add_task(self.c, f"t{n}", 60, now=NOW)
            log_time(self.c, tid, 90, NOW + timedelta(days=n, hours=3))
            done(self.c, tid, NOW + timedelta(days=n, hours=3))
        a = self.measure()
        self.assertEqual(a.guesses, 9)
        self.assertAlmostEqual(a.yours, 0.5)
        self.assertLess(a.pms, 0.15)


class TestCommands(CliCase):
    def test_risk_keeps_the_forecast_and_accuracy_shows_it(self):
        self.assertIn("no deadline", self.pm("accuracy")[1])
        self.pm("add", "essay", "--est", "2h", "--due", "+2")
        self.pm("risk")
        code, out = self.pm("accuracy", now="2026-11-13T10:00:00")
        self.assertEqual(code, 0)
        self.assertIn("of 1 deadline, pm expected 0.0 to slip and 1 did", out)
        self.assertIn("Too few to judge", out)

    def test_a_what_if_is_not_kept(self):
        conn = connect(":memory:")
        self.addCleanup(conn.close)
        add_task(conn, "essay", 120, now=NOW, due=DUE)
        self.assertEqual(api.handle(conn, "GET", "/api/risk", {"hours": "1", "skip": "2"}, {}, NOW)[0], 200)
        self.assertEqual(conn.execute("SELECT count(*) FROM forecasts").fetchone()[0], 0)
        api.handle(conn, "GET", "/api/state", {}, {}, NOW)
        self.assertEqual(conn.execute("SELECT count(*) FROM forecasts").fetchone()[0], 1)

    def test_report_names_nothing(self):
        self.pm("add", "Secret essay", "--est", "2h", "--due", "+2", "--course", "privatecourse")
        out = self.pm("report")[1]
        self.assertIn("1 added", out)
        self.assertNotIn("ecret", out)
        self.assertNotIn("privatecourse", out)
        self.assertNotIn(self.d.name, out)


if __name__ == "__main__":
    unittest.main()
