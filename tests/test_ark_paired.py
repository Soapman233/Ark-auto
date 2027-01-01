"""Synthetic pairs only. The reference limits use 76-digit incomplete beta calculations."""
from math import comb
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ark_paired import paired


def results(n, gains, losses):
    return paired([True]*losses + [False]*(n-losses),
                  [False]*losses + [True]*gains + [False]*(n-losses-gains))


class PairedTests(unittest.TestCase):
    def test_rejects_missing_unpaired_and_truthy_input(self):
        for left, right in (([], []), ([False], []), ([True], [True, False]),
                            ([0], [True]), ([False], [1]), ([True], [None]),
                            ([False, "False"], [True, True])):
            with self.subTest(left=left, right=right), self.assertRaises(ValueError):
                paired(left, right)

    def test_smallest_cohort_and_reversal(self):
        self.assertEqual(paired((False,), (True,)), dict(
            n=1, original=0, candidate=1, gains=1, losses=0,
            delta=1.0, exactSignP=1.0, lower95=-0.975, upper95=1.0))
        for n, g, l in ((1, 0, 0), (1, 1, 0), (17, 0, 4), (24, 7, 4), (1001, 14, 1)):
            a, b = results(n, g, l), results(n, l, g)
            self.assertEqual(a["exactSignP"], b["exactSignP"])
            self.assertEqual(a["delta"], -b["delta"])
            self.assertEqual(a["lower95"], -b["upper95"])
            self.assertTrue(-1 <= a["lower95"] <= a["delta"] <= a["upper95"] <= 1)

    def test_joint_wins_and_joint_losses_count_only_in_denominator(self):
        old = [True]*8 + [True]*4 + [False]*12
        new = [True]*8 + [False]*4 + [True]*7 + [False]*5
        r = paired(old, new)
        self.assertEqual((r["n"], r["original"], r["candidate"]), (24, 12, 15))
        self.assertEqual((r["gains"], r["losses"], r["delta"]), (7, 4, 3/24))
        self.assertEqual(r["exactSignP"], 0.548828125)
        self.assertAlmostEqual(r["lower95"], -0.2927868942098278, delta=1e-15)
        self.assertAlmostEqual(r["upper95"], 0.5011472111516011, delta=1e-15)
        self.assertEqual(r, paired(old[::-1], new[::-1]))

    def test_exact_two_sided_inclusive_sign_tail(self):
        for d in range(17):
            for g in range(d+1):
                k = min(g, d-g)
                expected = min(1., 2*sum(comb(d, i) for i in range(k+1)) / (1 << d))
                self.assertEqual(results(17, g, d-g)["exactSignP"], expected)

    def test_significance_alone_does_not_clear_the_interval(self):
        for n in (480, 50000):
            ten, eleven = results(n, 10, 0), results(n, 11, 0)
            self.assertEqual(ten["exactSignP"], 2/1024)
            self.assertLess(ten["lower95"], 0)
            self.assertGreater(eleven["lower95"], 0)

    def test_dense_and_sparse_large_cohorts(self):
        for n, g, l, low, high, p in (
            (1001, 499, 502, -0.07471830470315595, 0.06874672928011971, 0.9496003129809597),
            (50000, 0, 0, -8.763669237418226e-5, 8.763669237418226e-5, 1.0),
            (50000, 119, 69, 0.00011725970670987814, 0.001881980309166901, 0.00032713047727165006),
            (50000, 21932, 19939, 0.02995515010289899, 0.04975896195877714, 2.1017987457708516e-22),
            (50000, 24999, 25001, -0.010083551386643793, 0.010003557294591832, 0.996431769608891),
            (50000, 49999, 1, 0.9997447767057275, 0.999999496848775, 0.0),
            (50000, 0, 50000, -1.0, -0.9998247266152517, 0.0),
        ):
            with self.subTest(n=n, g=g, l=l):
                result = results(n, g, l)
                self.assertEqual(result["exactSignP"], p)
                self.assertAlmostEqual(result["lower95"], low, delta=1e-15)
                self.assertAlmostEqual(result["upper95"], high, delta=1e-15)

    def test_sign_tail_rounds_only_at_binary64_boundary(self):
        self.assertEqual(results(50000, 1075, 0)["exactSignP"], 2.0**-1074)
        self.assertEqual(results(50000, 1076, 0)["exactSignP"], 0.0)


if __name__ == "__main__":
    unittest.main()
