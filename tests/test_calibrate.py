import math
import random
import unittest

from pm.calibrate import PRIOR, draw, for_kind, left_min, median_ratio, posteriors, ratio_beyond, update


class TestCalibrate(unittest.TestCase):
    def test_no_data_is_prior(self):
        self.assertEqual(update(PRIOR, []), PRIOR)
        self.assertEqual(posteriors([]), {"*": PRIOR})

    def test_learns_ratio(self):
        p = update(PRIOR, [math.log(2.0)] * 20)
        self.assertAlmostEqual(median_ratio(p), 2.0, delta=0.05)
        self.assertEqual(p.n, 20)

    def test_kind_needs_three(self):
        post = posteriors([("lab", 2.0)] * 2 + [("exam", 1.2)] * 5)
        self.assertIn("exam", post)
        self.assertNotIn("lab", post)
        self.assertIs(for_kind(post, "lab"), post["*"])

    def test_a_draw_centres_on_what_was_learned(self):
        rng = random.Random(1)
        tight = update(PRIOR, [math.log(2.0)] * 200)
        mus = sorted(draw(tight, rng)[0] for _ in range(2000))
        self.assertAlmostEqual(math.exp(mus[1000]), 2.0, delta=0.1)

    def test_a_tiny_gamma_draw_does_not_overflow(self):
        class Rng:
            def gauss(self, mu, sigma): return mu + 5 * sigma
            def gammavariate(self, a, b): return 0.0
        mu, sigma = draw(PRIOR, Rng())
        self.assertTrue(math.isfinite(mu) and math.isfinite(sigma))
        self.assertEqual(ratio_beyond(0, mu, sigma, 0.5), 10.0)


class TestOverrun(unittest.TestCase):
    def test_ratio_beyond_is_past_what_is_logged(self):
        for logged in (0.5, 1.0, 3.0, 9.0):
            for u in (0.0, 0.3, 0.999999):
                self.assertGreaterEqual(ratio_beyond(logged, 0.4, 0.3, u) + 1e-9, logged)

    def test_far_past_the_tail_stays_finite(self):
        self.assertAlmostEqual(ratio_beyond(9.0, 0.0, 1e-3, 0.5), 9.0, places=6)
        self.assertEqual(ratio_beyond(50.0, 0.0, 1e-3, 0.5), 10.0)

    def test_unlogged_median_is_the_learned_one(self):
        self.assertAlmostEqual(left_min(PRIOR, 100, 0), 150)

    def test_left_grows_with_the_overrun_instead_of_flat_ten_percent(self):
        self.assertGreater(left_min(PRIOR, 60, 300), 20)
        self.assertGreater(left_min(PRIOR, 60, 300), left_min(PRIOR, 60, 90))

    def test_past_the_clamp_keeps_the_floor(self):
        self.assertEqual(left_min(PRIOR, 60, 6000), 6)
