"""Clock-policy checks with synthetic four-seat traces. No training or game access."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import alpha_clock_policy as clock

try:
    import numpy as np
except ImportError:
    np = None

RULES = clock.base.read(clock.RULES)


def vocabulary():
    chess = ["filler", *RULES["rewardSales"]]
    return {"chess": chess, "items": [*RULES["grantItems"], *RULES["rewardItems"]]}


class Quotes(unittest.TestCase):
    def test_one_based(self):
        self.assertEqual(clock.quotes(vocabulary(), RULES), {
            "sell+award": ([2, 3, 4, 5], 27.),
            "equip+award": ([6, 7, 8, 9, 10], 55.),
            "equip+grant": ([1, 2, 3, 4, 5], 30.)})

    def test_ambiguous_or_absent(self):
        vocab = vocabulary()
        with self.assertRaises(ValueError):
            clock.quotes(vocab, dict(RULES, grantItems=RULES["rewardItems"]))
        with self.assertRaises(ValueError):
            clock.quotes(dict(vocab, chess=vocab["chess"] * 2), RULES)
        with self.assertRaises(ValueError):
            clock.quotes(dict(vocab, items=[]), RULES)
        with self.assertRaises(ValueError):
            clock.quotes(vocab, dict(RULES, grantItems=RULES["grantItems"] * 2))

    @unittest.skipUnless(clock.VOCAB.is_file(), "local AlphaArk training vocabulary required")
    def test_real_indices(self):
        for path, digest in clock.HASHES.items():
            clock.base.coop.verify(path, digest)
        self.assertEqual(clock.quotes(clock.base.read(clock.VOCAB), RULES), {
            "sell+award": ([119, 120, 121, 122], 27.),
            "equip+award": ([65, 87, 88, 91, 96], 55.),
            "equip+grant": ([17, 18, 25, 26, 92], 30.)})


def trace(*steps):
    # First candidate selected. Three other seats carry invalid merge signals.
    ct = [c for step in steps for c in step]
    k, n = len(ct), len(steps)
    games = [dict(start=0, n=n, kstart=0, k=k)] + [
        dict(start=n+i, n=1, kstart=k+2*i, k=2) for i in range(3)]
    cd = np.zeros((k+6, 6), dtype=np.float16)
    cd[k:, 5] = .5
    return SimpleNamespace(games=games, N=n+3, K=k+6, ct=np.array(ct + [1, 2]*3),
        cA=np.array([0]*k + [0, 2]*3), cI=np.zeros(k+6, dtype=int), cd=cd,
        a=np.zeros(n+3, dtype=int), koff=np.cumsum([0, *map(len, steps), 2, 2, 2]),
        round=np.ones(n+3, dtype=int), toff=np.arange(n+3),
        tf=np.zeros((n+3, 17)), steps=np.arange(n+3))


@unittest.skipIf(np is None, "training environment with NumPy required")
class Synthetic(unittest.TestCase):
    def setUp(self):
        self.policy = clock.ClockPolicy(None, clock.quotes(vocabulary(), RULES))

    def test_type_specific_quotes(self):
        run = trace([2, 2, 8, 8, 8, 1, 1, 0])
        run.cA[:8] = [2, 0, 2, 0, 0, 2, 0, 0]
        run.cI[:8] = [0, 2, 6, 1, 0, 6, 0, 0]
        run.cd[6, 5] = 1
        required = self.policy.commitments(run, np.asarray(clock.tempo.COST))
        np.testing.assert_allclose(required[:8], [27, 6.2, 55, 30, 5.8, 12.1, 44.7, 0])
        self.assertEqual(dict(self.policy.stats), dict.fromkeys(
            ("mergeCandidates", "sell+award", "equip+award", "equip+grant"), 1))
        run.cd[6, 5] = .5
        with self.assertRaises(ValueError):
            self.policy.prepare(run)

    def test_budget_and_seat(self):
        run = trace([1, 1, 0], [9, 9], [2, 0], [0, 3])
        run.cd[0, 5] = run.cd[1, 5] = 1
        run.round[3] = 2
        self.policy.prepare(run)
        self.assertEqual(run.steps.tolist(), [3])
        self.assertEqual(self.policy.stats["mergeCandidates"], 2)
        self.assertEqual(self.policy.stats["sell+award"], 0)
        self.assertEqual(self.policy.stats["cutoffs"], 1)

    def test_no_double_debit(self):
        # R1 53.177 left. Actual sale + award cost 12.1, leaving enough
        # for another 27 + 12. Charging the initial quote would reject it.
        run = trace([2, 0], [9, 9], [2, 0])
        run.cA[[0, 4]] = 2
        self.policy.prepare(run)
        self.assertEqual(run.steps.tolist(), [0, 1, 2])
        self.assertEqual(self.policy.stats["cutoffs"], 0)

    def test_overrun_removes_entire_reward_chain(self):
        run = trace([1, 0], [1, 0], [2, 0, 11], [9, 9], [9, 9], [0, 6])
        self.policy.prepare(run)
        self.assertEqual(run.steps.tolist(), [0, 1])
        self.assertEqual(self.policy.stats["rewardOverruns"], 1)
        self.assertEqual(self.policy.stats["removedPrefixes"], 2)
        self.assertEqual(self.policy.stats["rolledBackMasks"], 1)
        self.assertEqual(self.policy.stats["retainedMasks"], 0)
        self.assertFalse(run.urgent.any())

    def test_final_projection_cpu(self):
        try:
            import torch
        except ImportError:
            self.skipTest("CPU PyTorch needed")
        run = trace([6, 0, 1, 8, 8, 2, 11, 2], [0, 1])
        run.cd[2, 5] = 1
        run.cI[[3, 4, 5]] = [6, 1, 1]
        run.cA[7] = 2
        self.policy.prepare(run)
        index = np.array([range(8), [8, 9]+[0]*6])
        batch = {"cmask": torch.tensor([[True]*8, [True]*2+[False]*6]),
                 "ct": torch.tensor(run.ct[index]), "cI": torch.tensor(run.cI[index])}
        mask = self.policy.project(run, run.steps, index, batch)
        self.assertEqual(mask.tolist(), [[True, True, False, False, True, False, False, True],
                                         [True, True]+[False]*6])
        batch["cmask"] = mask
        run.urgent[0] = True
        old = torch.zeros_like(mask, dtype=torch.float32)
        cur = torch.zeros_like(old, requires_grad=True)
        loss = self.policy.penalty(run, run.steps, batch, old, cur)
        loss.backward()
        self.assertTrue(torch.isfinite(loss))
        self.assertTrue((cur.grad[~mask] == 0).all())
        self.assertTrue((cur.grad[1] == 0).all())
        self.assertLess(cur.grad[0, 0], 0)


if __name__ == "__main__":
    unittest.main()
