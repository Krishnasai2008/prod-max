import unittest
from datetime import date, datetime

from pm import weekly
from pm.db import connect
from pm.risk import forecast
from pm.tasks import add_task, done, log_time
from pm.week import take_off
from tests.helpers import CliCase

NOW = datetime(2026, 11, 9, 10)  # a Monday


class TestWeekly(unittest.TestCase):
    def setUp(self):
        self.c = connect(":memory:")
        self.addCleanup(self.c.close)

    def review(self, now=NOW, back=None):
        return weekly.review(self.c, now, forecast(self.c, now), back)

    def test_which_week(self):
        for day, first, ahead in ((9, "2026-11-02", "2026-11-15"), (12, "2026-11-02", "2026-11-15"),
                                  (13, "2026-11-09", "2026-11-22"), (15, "2026-11-09", "2026-11-22")):
            with self.subTest(day=day):
                w = self.review(datetime(2026, 11, day, 10))
                self.assertEqual((w["from"], w["ahead"]["to"]), (first, ahead))
        self.assertEqual(self.review(back=0)["from"], "2026-11-09")
        for back in (-1, 53):
            with self.assertRaises(ValueError):
                self.review(back=back)

    def test_looking_back(self):
        begun = datetime(2026, 11, 3, 9)
        slow = add_task(self.c, "slow", 60, now=begun, due=date(2026, 11, 4))
        log_time(self.c, slow, 120, datetime(2026, 11, 5, 12))
        done(self.c, slow, datetime(2026, 11, 5, 12))
        still = add_task(self.c, "still open", 60, now=begun, due=date(2026, 11, 6))
        add_task(self.c, "due today", 60, now=begun, due=date(2026, 11, 9))
        take_off(self.c, date(2026, 11, 9), date(2026, 11, 9))
        w = self.review()
        self.assertEqual((w["worked_min"], [d["min"] for d in w["days"]]), (120, [0, 0, 0, 120, 0, 0, 0]))
        self.assertEqual([(t["title"], t["late"]) for t in w["finished"]], [("slow", True)])
        self.assertEqual([t["ratio"] for t in w["over"]], [2.0])
        self.assertEqual([(t["id"], t["done"]) for t in w["slipped"]], [(slow, "2026-11-05"), (still, None)])
        this = self.review(back=0)
        self.assertEqual((this["days"][0]["off"], this["planned_min"], this["slipped"]), (True, 0, []))

    def test_looking_ahead(self):
        add_task(self.c, "now", 60, now=NOW, due=date(2026, 11, 12))
        add_task(self.c, "later", 600, now=NOW, due=date(2026, 11, 16))
        add_task(self.c, "no date", 600, now=NOW)
        take_off(self.c, date(2026, 11, 14), date(2026, 11, 20), note="trip")
        ahead = self.review()["ahead"]
        self.assertEqual([t["title"] for t in ahead["due"]], ["now"])
        self.assertEqual(ahead["room_min"], 5 * 240)
        self.assertEqual(ahead["need_min"], 90)
        self.assertEqual(ahead["off"], [{"from": "2026-11-14", "to": "2026-11-15", "hours": 0, "note": "trip"}])


class TestCommand(CliCase):
    def test_week(self):
        self.pm("add", "huge", "--est", "60h", "--due", "+3")
        out = self.pm("week")[1]
        self.assertIn("Mon 2026-11-02 to Sun 2026-11-08: 0m worked", out)
        self.assertIn("#1 huge  due 2026-11-12", out)
        self.assertIn("that doesn't fit", out)
        self.assertIn("Mon 2026-11-09", self.pm("week", "--back", "0")[1])
        self.assertEqual(self.pm("week", "--back", "99")[0], 1)


if __name__ == "__main__":
    unittest.main()
