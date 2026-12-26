import random
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from pm.calibrate import PRIOR, update
from pm.db import connect
from pm.risk import Day, TaskRisk, day, forecast, simulate
from pm.study import add_item, add_topic, due_count, queue, record_review
from pm.tasks import add_task, log_time
from tests.helpers import EXACT, TODAY, task


class TestRisk(unittest.TestCase):
    def run_sim(self, tasks, cap=240):
        return simulate(tasks, EXACT, cap, TODAY, n=200, rng=random.Random(0))

    def test_queue_start_by(self):
        risks, crunch = self.run_sim([task(2, 240, 3), task(1, 240, 1)])
        self.assertEqual([r.task_id for r in risks], [1, 2])
        self.assertEqual([r.start_by for r in risks], [TODAY + timedelta(days=1), TODAY + timedelta(days=2)])
        self.assertEqual((risks[0].p_late, crunch), (0.0, 0.0))

    def test_overloaded_today(self):
        (r,), crunch = self.run_sim([task(1, 480, 0)])
        self.assertEqual((r.p_late, r.behind, crunch), (1.0, True, 1.0))

    def test_past_due_is_behind(self):
        (r,), _ = self.run_sim([task(1, 60, -2)])
        self.assertEqual((r.p_late, r.behind), (1.0, True))

    def test_logged_time_reduces_work(self):
        (r,), _ = self.run_sim([task(1, 480, 0, logged=300)])
        self.assertEqual(r.p_late, 0.0)

    def test_undated_ignored(self):
        self.assertEqual(self.run_sim([task(1, 60, None)]), ([], 0.0))

    def test_uncertain_prior_gives_partial_risk(self):
        (r,), _ = simulate([task(1, 200, 0)], {"*": PRIOR}, 240, TODAY, n=2000, rng=random.Random(0))
        self.assertTrue(0.2 < r.p_late < 0.9)


class TestFinishDates(unittest.TestCase):
    def test_exact_work_finishes_today_and_is_never_late(self):
        (r,), _ = simulate([task(1, 240, 3)], EXACT, 240, TODAY, n=200, rng=random.Random(0))
        self.assertEqual((r.p_late, r.finish_p50, r.finish_p95, r.late_days),
                         (0.0, TODAY, TODAY, 0.0))

    def test_exact_work_due_tomorrow_finishes_in_two_days_and_is_one_day_late(self):
        (r,), _ = simulate([task(1, 720, 1)], EXACT, 240, TODAY, n=200, rng=random.Random(0))
        self.assertEqual((r.p_late, r.finish_p50), (1.0, TODAY + timedelta(days=2)))
        self.assertEqual(r.late_days, 1.0)

    def test_late_days_averages_only_the_late_runs(self):
        (r,), _ = simulate([task(1, 200, 0)], {"*": PRIOR}, 240, TODAY, n=2000,
                           rng=random.Random(0))
        self.assertAlmostEqual(r.p_late, 0.67, delta=0.04)
        self.assertGreaterEqual(r.late_days, 1.0)

    def test_quantiles_agree_with_start_by_and_are_ordered(self):
        tasks = [task(1, 200, 0), task(2, 300, 2), task(3, 120, 5)]
        risks, _ = simulate(tasks, {"*": PRIOR}, 240, TODAY, n=2000, rng=random.Random(0))
        by_id = {t.id: t for t in tasks}
        for r in risks:
            t = by_id[r.task_id]
            self.assertLessEqual(r.finish_p50, r.finish_p95)
            self.assertEqual(r.start_by, max(TODAY, t.due - (r.finish_p95 - TODAY)))

    def test_new_fields_keep_positional_construction_working(self):
        r = TaskRisk(1, 0.5, TODAY, False)
        self.assertEqual((r.finish_p50, r.finish_p95, r.late_days), (None, None, 0.0))


class TestNoHistory(unittest.TestCase):
    def test_a_new_user_is_told_to_start_today_not_that_they_are_behind(self):
        (r,), _ = simulate([task(1, 240, 1)], {"*": PRIOR}, 240, TODAY, n=2000, rng=random.Random(0))
        self.assertTrue(0.1 < r.p_late < 0.5)
        self.assertEqual((r.start_by, r.behind), (TODAY, False))


class TestTinyRemainder(unittest.TestCase):
    def test_sub_minute_remainder_still_takes_today(self):
        (r,), _ = simulate([task(1, 4, 0, logged=4)], EXACT, 240, TODAY, n=50, rng=random.Random(0))
        self.assertEqual((r.start_by, r.behind), (TODAY, False))


class TestForecast(unittest.TestCase):
    def test_seeded_forecast_is_repeatable(self):
        conn = connect(":memory:")
        now = datetime(2026, 11, 9, 10, 0)
        add_task(conn, "lab", 240, now=now, due=TODAY + timedelta(days=3))
        first = forecast(conn, now, random.Random(0))
        second = forecast(conn, now, random.Random(0))
        self.assertEqual(first[3], second[3])
        self.assertEqual(first[2], second[2])
        conn.close()


class TestToday(unittest.TestCase):
    """Only what is left of today counts."""
    def sim(self, tasks, left, post=EXACT):
        return simulate(tasks, post, 240, TODAY, n=400, rng=random.Random(0), today_min=left)

    def test_work_that_fits_the_day_but_not_the_evening_is_late(self):
        (r,), crunch = self.sim([task(1, 150, 0)], 60)
        self.assertEqual((r.p_late, r.behind, crunch), (1.0, True, 1.0))
        (r,), _ = self.sim([task(1, 150, 0)], 150)
        self.assertEqual((r.p_late, r.behind), (0.0, False))

    def test_a_used_up_day_starts_tomorrow(self):
        (r,), _ = self.sim([task(1, 240, 1)], 0)
        self.assertEqual((r.p_late, r.finish_p50, r.behind), (0.0, TODAY + timedelta(days=1), False))

    def test_the_spill_into_later_days_uses_whole_days(self):
        (r,), _ = self.sim([task(1, 60 + 240 + 1, 5)], 60)
        self.assertEqual(r.finish_p50, TODAY + timedelta(days=2))

    def test_slow_in_one_task_is_slow_in_all(self):
        # ten tasks sharing one bias: errors don't cancel out, so the far tail is much fatter than independent draws give
        post = {"*": update(PRIOR, [0.4, 0.8, 0.1])}
        _, crunch = simulate([task(i, 120, 12) for i in range(10)], post, 240, TODAY, n=4000, rng=random.Random(0))
        self.assertGreater(crunch, 0.015)

    def test_an_overrun_raises_the_others_of_its_kind(self):
        post = {"*": PRIOR}
        fine, _ = simulate([task(2, 120, 0)], post, 240, TODAY, n=4000, rng=random.Random(0))
        both, _ = simulate([task(1, 60, None, logged=200), task(2, 120, 0)], post, 240, TODAY, n=4000, rng=random.Random(0))
        self.assertAlmostEqual(both[0].p_late, fine[0].p_late, delta=0.03)  # an undated task is not in the queue
        slow, _ = simulate([task(1, 60, 9, logged=200), task(2, 120, 0)], post, 240, TODAY, n=4000, rng=random.Random(0))
        self.assertGreater(slow[0].p_late, fine[0].p_late + 0.15)

    def test_a_hopeless_overrun_does_not_crash(self):
        (r,), _ = simulate([task(1, 1, 3, logged=100_000)], EXACT, 240, TODAY, n=50, rng=random.Random(0))
        self.assertEqual(r.p_late, 0.0)


class TestDay(unittest.TestCase):
    def setUp(self):
        self.c = connect(":memory:")
        self.addCleanup(self.c.close)

    def test_a_fresh_day_is_whole(self):
        self.assertEqual(day(self.c, datetime(2026, 11, 9, 9, 0)), Day(240, 0, 0, 240))

    def test_midnight_and_worked_time_cut_it(self):
        self.assertEqual(day(self.c, datetime(2026, 11, 9, 23, 0)).left, 60)
        self.assertEqual(day(self.c, datetime(2026, 11, 9, 23, 59, 30)).left, 0)
        now = datetime(2026, 11, 9, 15, 0)
        tid = add_task(self.c, "x", 60, now=now)
        log_time(self.c, tid, 100, now)
        self.assertEqual(day(self.c, now), Day(240, 100, 0, 140))
        log_time(self.c, tid, 300, now)
        self.assertEqual(day(self.c, now).left, 0)

    def test_reviews_take_a_minute_each_done_or_due_up_to_a_quarter(self):
        now = datetime(2026, 11, 9, 9, 0)
        topic = add_topic(self.c, "t")
        items = [add_item(self.c, topic, Path(f"/x{i}.md"), None, now=now) for i in range(8)]
        self.assertEqual(day(self.c, now).reviews, 8)
        self.assertEqual(due_count(self.c, now, 10), len(queue(self.c, now, 10)))
        record_review(self.c, items[0], 4, 0.9, now)
        self.assertEqual(due_count(self.c, now, 5), len(queue(self.c, now, 5)))
        self.assertEqual(day(self.c, now).reviews, 8)  # reviewing doesn't hand the time back to tasks
        self.assertEqual(day(self.c, now, hours=20 / 60).reviews, 5)

    def test_forecast_sees_the_clock(self):
        add_task(self.c, "essay", 100, now=datetime(2026, 11, 9, 8, 0), due=TODAY)
        early = forecast(self.c, datetime(2026, 11, 9, 8, 0), random.Random(0))[3]
        late = forecast(self.c, datetime(2026, 11, 9, 23, 0), random.Random(0))[3]
        self.assertLess(early, 0.5)
        self.assertGreater(late, 0.9)
