import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from train_ten import paired, PREFIX
from train_bond_ranker import PEAK_GOAL


def change(**values):
    base = dict(win=True, hiddenCleared=True, total=1400, peak=600, high=1, capped=0,
                outside=500, target=199, courtHigh=False)
    row = dict(seed=1, x=[2], baseline=base, alternative=dict(base, **values))
    return paired(dict(rule=PREFIX+'item', goal=PEAK_GOAL, features=['a'], rows=[row]))[-1][0]


class TenReward(TestCase):
    def test_more_routes(self):
        self.assertGreater(change(target=200), change(target=199))
        self.assertGreater(change(target=400) - change(target=399), .8)
        self.assertGreater(change(target=501, outside=501, high=2)
                           - change(target=500, outside=501, high=2), 3.)
        self.assertGreater(change(target=501, outside=501, high=2), change(target=500))
        self.assertGreater(change(outside=501, high=2), change(high=2))

    def test_hidden_protected(self):
        self.assertLess(change(hiddenCleared=False, target=501, outside=501, high=2), 0)

    def test_target_is_outside(self):
        with self.assertRaises(ValueError):
            change(target=501, outside=500)